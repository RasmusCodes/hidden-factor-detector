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
    # OIL was the Yahoo WTI front-month futures series until 2026-12-16; that series was retired (EIA stopped
    # publishing futures prices after 2024-04-05, Yahoo disallows scripts) and OIL is now the EIA spot price,
    # the same series as OIL_EIA. `tested_as` keeps the series the OIL_EIA proxy test compared against
    # (docs/public_proxies.md). OIL stays marked local: the terminal ships the series under OIL_EIA.
    "OIL": dict(label="Oil (WTI spot, EIA)", kind="macro",
                source="WTI Cushing spot price, daily return (EIA RWTC); until 2026-12-16 Yahoo front-month futures (retired)",
                start="1986-01", units="spot price return", redistributable=False,
                tested_as="WTI front-month futures (Yahoo CL=F via contagion-lab)"),
    # public-domain stand-ins, validated in docs/public_proxies.md (scripts/validate_proxies.py)
    "GROWTH_BM": dict(label="Growth (book-to-market)", kind="style",
                      source="Ken French 6 size x book-to-market portfolios: big low-B/M minus big high-B/M",
                      start="1926-07", units="long large growth (low B/M), short large value (high B/M)",
                      redistributable=True, proxy_for="GROWTH"),
    "INFL_TSY": dict(label="Inflation (Treasury breakeven)", kind="macro",
                     source="7 x daily change in the 10y nominal minus 10y TIPS real par yield (U.S. Treasury)",
                     start="2003-01", units="return of a duration-7 long-TIPS / short-nominal position",
                     redistributable=True, proxy_for="INFLATION"),
    "OIL_EIA": dict(label="Oil (WTI spot, EIA)", kind="macro", source="WTI Cushing spot price, daily return (EIA RWTC)",
                    start="1986-01", units="spot price return", redistributable=True, proxy_for="OIL"),
    "ENERGY_EQ": dict(label="Energy equities", kind="industry", source="FF49 Oil industry minus market",
                      start="1926-07", units="industry minus market total return", redistributable=True),
    "SEMIS_EQ": dict(label="Semis (FF49 Chips)", kind="industry", source="FF49 Chips industry minus market",
                     start="1926-07", units="industry minus market total return", redistributable=True),
    # candidates that failed the proxy test (kept in the local library for reference)
    "HARDW_EQ": dict(label="Computer hardware equities (FF49 Hardw)", kind="industry",
                     source="FF49 Hardw industry minus market", start="1926-07",
                     units="industry minus market total return", redistributable=True),
    "TECHHW_EQ": dict(label="Tech hardware equities (FF49 Chips + Hardw)", kind="industry",
                      source="average of FF49 Chips and Hardw minus market", start="1926-07",
                      units="industries minus market total return", redistributable=True),
    "UTIL_EQ": dict(label="Utility equities (FF49 Util)", kind="industry", source="FF49 Util industry minus market",
                    start="1926-07", units="industry minus market total return", redistributable=True),
    "POWERHW_EQ": dict(label="Utilities + electrical equipment (FF49 Util, ElcEq)", kind="industry",
                       source="average of FF49 Util and ElcEq minus market", start="1926-07",
                       units="industries minus market total return", redistributable=True),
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
# factors shipped in the public web terminal: public-domain series only. Fixed after the pre-stated proxy
# test (docs/public_proxies.md): GROWTH_BM, INFL_TSY and OIL_EIA passed; the semiconductor-demand,
# AI-infrastructure and electricity-demand stand-ins failed and stay out. SEMIS_EQ and ENERGY_EQ are
# industry factors in their own right, not stand-ins. MKT must stay first (the terminal uses it as the market).
WEB_FACTORS = ["MKT", "SMB", "HML", "RMW", "CMA", "MOM", "GROWTH_BM", "RATES", "INFL_TSY", "OIL_EIA",
               "ENERGY_EQ", "SEMIS_EQ"]
# ticked by default in the terminal: GROWTH_BM correlates about -0.9 with HML, so only one of the two
WEB_DEFAULT = [f for f in WEB_FACTORS if f != "GROWTH_BM"]

# exposures of the local library that have no public-domain stand-in (shown in the terminal and the docs)
LOCAL_ONLY = [
    dict(exposure="Semiconductor demand", local="SEMIS", candidate="SEMIS_EQ",
         reason="the French Chips industry minus the market correlates 0.65 with the local basket of S&P 500 "
                "semiconductor stocks, below the 0.71 bar; SEMIS_EQ stays in the terminal as an industry factor only"),
    dict(exposure="AI infrastructure", local="AI_INFRA", candidate="TECHHW_EQ",
         reason="the best public stand-in (French Chips and Hardw minus the market) correlates 0.70 with the named "
                "AI-infrastructure basket, below the 0.71 bar"),
    dict(exposure="Electricity demand (equities)", local="POWER", candidate="POWERHW_EQ",
         reason="French Util and ElcEq minus the market correlate 0.52 with the named power and grid basket; the "
                "terminal carries EIA-861M retail electricity sales growth instead, as a monthly macro proxy"),
    dict(exposure="Credit", local="CREDIT", candidate=None,
         reason="no public-domain series: the Baa yield in FRED's BAA10Y is Moody's copyrighted data"),
]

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


__all__ = ["FACTOR_INFO", "F_LONG", "F_DASHBOARD", "WEB_FACTORS", "WEB_DEFAULT", "LOCAL_ONLY", "load_library",
           "to_monthly", "align", "info_table", "AI_INFRA_NAMES", "POWER_NAMES", "SEMIS_GICS", "np"]
