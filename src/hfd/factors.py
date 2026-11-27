"""The economically identified factor library (as opposed to statistical components).

Every factor is a daily return series (macro series are converted to return units through a
duration, see `units`), so that betas are comparable and factor moves can be compounded in the
shock simulator. Built by scripts/build_data.py into data/processed/factors_daily.parquet.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

FACTOR_INFO: dict[str, dict] = {
    "MKT": dict(label="Market", kind="style", source="Ken French Mkt-RF", start="1926-07",
                units="excess return of the US value-weighted market", redistributable=True),
    "SMB": dict(label="Size", kind="style", source="Ken French SMB (5-factor 2x3)", start="1963-07",
                units="long small, short big", redistributable=True),
    "HML": dict(label="Value", kind="style", source="Ken French HML", start="1926-07",
                units="long high book/market, short low", redistributable=True),
    "RMW": dict(label="Profitability", kind="style", source="Ken French RMW", start="1963-07",
                units="long robust, short weak profitability", redistributable=True),
    "CMA": dict(label="Investment", kind="style", source="Ken French CMA", start="1963-07",
                units="long conservative, short aggressive asset growth", redistributable=True),
    "MOM": dict(label="Momentum", kind="style", source="Ken French UMD", start="1926-11",
                units="long past 12-1 month winners, short losers", redistributable=True),
    "MKT_SPY": dict(label="Market (SPY)", kind="style", source="SPY total return minus French RF (Yahoo)",
                    start="1999-01", units="excess return", redistributable=False),
    "GROWTH": dict(label="Growth", kind="style", source="IWF minus IWD (Russell 1000 Growth - Value, Yahoo)",
                   start="2000-05", units="long large-cap growth, short large-cap value", redistributable=False),
    "RATES": dict(label="Interest rates", kind="macro",
                  source="10y zero-coupon Treasury excess return from the Gurkaynak-Sack-Wright curve (Fed)",
                  start="1961-06", units="return of a 10y zero; a +100bp yield move is about -10%",
                  redistributable=True),
    "INFLATION": dict(label="Inflation", kind="macro", source="7 x daily change in the 10y breakeven (FRED T10YIE)",
                      start="2003-01", units="return of a duration-7 long-TIPS / short-nominal position",
                      redistributable=False),
    "CREDIT": dict(label="Credit", kind="macro", source="-7 x daily change in Baa - 10y spread (FRED BAA10Y)",
                   start="1986-01", units="return of a duration-7 spread position (positive = spreads tighten)",
                   redistributable=False),
    "OIL": dict(label="Oil", kind="macro", source="WTI front-month futures (Yahoo CL=F via contagion-lab)",
                start="2000-08", units="futures return", redistributable=False),
    "ENERGY_EQ": dict(label="Energy equities", kind="industry", source="FF49 Oil industry minus market",
                      start="1926-07", units="industry minus market total return", redistributable=True),
    "SEMIS_EQ": dict(label="Semis (FF49 Chips)", kind="industry", source="FF49 Chips industry minus market",
                     start="1926-07", units="industry minus market total return", redistributable=True),
    "SEMIS": dict(label="Semiconductor demand", kind="theme",
                  source="GICS Semiconductors + Semi Equipment, current S&P 500 members, equal weight, minus SPY",
                  start="1995-01", units="basket minus SPY", redistributable=False),
    "AI_INFRA": dict(label="AI infrastructure", kind="theme",
                     source="named data-centre hardware / network / storage / facility basket, minus SPY",
                     start="1995-01", units="basket minus SPY", redistributable=False),
    "POWER": dict(label="Electricity demand", kind="theme",
                  source="named merchant-power and grid-equipment basket, minus SPY",
                  start="1995-01", units="basket minus SPY", redistributable=False),
}

# identification set used in the pre-registered experiments (long history)
F_LONG = ["MKT", "SMB", "HML", "RMW", "CMA", "MOM", "RATES", "ENERGY_EQ", "SEMIS_EQ"]
# default set for present-day portfolio analysis
F_DASHBOARD = ["MKT_SPY", "SMB", "HML", "MOM", "GROWTH", "RATES", "INFLATION", "CREDIT", "OIL",
               "SEMIS", "AI_INFRA", "POWER"]

# frozen theme baskets (pre-registration, 2026-11-27)
AI_INFRA_NAMES = ["ANET", "CIEN", "LITE", "COHR", "APH", "GLW", "DELL", "SMCI", "HPE", "NTAP", "STX", "WDC",
                  "JBL", "VRT", "EQIX", "DLR"]
POWER_NAMES = ["VST", "CEG", "NRG", "AES", "GEV", "ETN", "PWR", "HUBB", "EME", "FIX"]
SEMIS_GICS = ["Semiconductors", "Semiconductor Materials & Equipment"]


def load_library(processed: str | Path, freq: str = "daily") -> pd.DataFrame:
    p = Path(processed) / f"factors_{freq}.parquet"
    df = pd.read_parquet(p)
    df.index = pd.DatetimeIndex(df.index)
    return df


def to_monthly(daily: pd.DataFrame, min_days: int = 15) -> pd.DataFrame:
    """Compound daily returns into calendar-month returns (NaN if fewer than min_days values)."""
    g = (1.0 + daily).groupby(daily.index.to_period("M"))
    out = g.prod(min_count=1) - 1.0
    cnt = daily.notna().groupby(daily.index.to_period("M")).sum()
    out = out.where(cnt >= min_days)
    out.index = out.index.to_timestamp("M")
    return out


def compound(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Compound returns to another frequency label ('W', 'M')."""
    if rule.upper().startswith("M"):
        return to_monthly(df, min_days=1)
    g = (1.0 + df).groupby(df.index.to_period(rule))
    out = g.prod(min_count=1) - 1.0
    out.index = out.index.to_timestamp(how="end").normalize()
    return out


def align(asset_returns: pd.DataFrame, factors: pd.DataFrame, names: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Common dates on which every selected factor exists; factors converted to the frequency of
    the asset returns if those are monthly or weekly."""
    from .io import infer_frequency
    freq = infer_frequency(asset_returns.index)
    F = factors[[n for n in names if n in factors.columns]]
    if freq == "monthly":
        F = to_monthly(F)
        F.index = F.index.to_period("M")
        A = asset_returns.copy()
        A.index = A.index.to_period("M")
    elif freq == "weekly":
        F = compound(F, "W-FRI")
        F.index = F.index.to_period("W-FRI")
        A = asset_returns.copy()
        A.index = A.index.to_period("W-FRI")
    else:
        A = asset_returns
    F = F.dropna(how="any")
    common = A.index.intersection(F.index)
    A, F = A.loc[common], F.loc[common]
    if freq in ("monthly", "weekly"):
        A.index = A.index.to_timestamp(how="end").normalize()
        F.index = A.index
    return A, F


def sigma_moves(F: pd.DataFrame) -> pd.Series:
    """Standard deviation of each factor (for 1-sigma shocks)."""
    return F.std(ddof=1)


def info_table(names: list[str] | None = None) -> pd.DataFrame:
    names = list(FACTOR_INFO) if names is None else names
    return pd.DataFrame({n: FACTOR_INFO[n] for n in names if n in FACTOR_INFO}).T


__all__ = ["FACTOR_INFO", "F_LONG", "F_DASHBOARD", "load_library", "to_monthly", "align", "info_table",
           "AI_INFRA_NAMES", "POWER_NAMES", "SEMIS_GICS", "np"]
