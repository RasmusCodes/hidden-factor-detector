"""Another security's dividends in the frozen Yahoo panel: COR (docs/frozen_cor_days.md, rule
frozen-cor-dividends-v1).

COR is Cencora (AmerisourceBergen, ABC, until 2023); before that, COR was CoreSite Realty's ticker. The
frozen panel books a day as (close + dividend) / previous close - 1, with the dividends of Yahoo's
records for the ticker, and Yahoo's COR records carry CoreSite's dividends on DAYS. On those days the
panel takes Cencora's own return under the same definition. Cencora paid no dividend on any of them, so
that is the close-to-close return of Yahoo's closes.

scripts/fix_frozen_cor.py reads the Yahoo cache the panel was built from, checks every listed day
(corrected_values) and writes the values to a local file that is never committed. apply() replaces the
days from that file, or sets them missing when it has no value: the old values are never used again.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

RULE_ID = "frozen-cor-dividends-v1"
TICKER = "COR"
# CoreSite's ex-dates in Yahoo's COR records. The last six are inside Alpaca's IEX history, where the
# adjustment check's calibration found them; the first six show only in Yahoo's records.
DAYS: tuple[str, ...] = ("2019-03-28", "2019-06-27", "2019-09-27", "2019-12-30", "2020-03-30", "2020-06-29",
                         "2020-09-29", "2020-12-30", "2021-03-30", "2021-06-29", "2021-09-29", "2021-12-01")
IN_CALIBRATION = DAYS[6:]
REASON = "CoreSite Realty's dividend in Yahoo's COR records (COR was CoreSite's ticker until 2021)"
OWN_MONTHS = (2, 5, 8, 11)          # Cencora's own quarterly dividends in the span: February, May, August, November
SPAN = ("2019-01-01", "2021-12-31")
VALUES_FILE = "frozen_cor_days.parquet"
PANEL_TOL = 1e-8                    # the panel's value must be (close + dividend) / previous close - 1


def _ny_day(seconds) -> pd.DatetimeIndex:
    t = pd.to_datetime(seconds, unit="s", utc=True).tz_convert("America/New_York")
    return pd.DatetimeIndex(t.tz_localize(None).normalize())


def chart_frame(chart: dict) -> tuple[pd.Series, dict]:
    """(closes by New York date, {ex-date: [amounts]}) from a Yahoo chart response as cached by statarb.
    The closes are Yahoo's split-adjusted closes, without dividend adjustment."""
    res = chart["chart"]["result"][0] if "chart" in chart else chart
    days = _ny_day(res["timestamp"])
    close = pd.Series(res["indicators"]["quote"][0]["close"], index=days, dtype=float)
    close = close[~close.index.duplicated(keep="last")].dropna().sort_index()
    divs: dict = {}
    for v in ((res.get("events") or {}).get("dividends") or {}).values():
        d = _ny_day([v["date"]])[0]
        divs.setdefault(d, []).append(float(v["amount"]))
    return close, divs


def corrected_values(chart: dict, panel: pd.Series, days=DAYS) -> tuple[pd.DataFrame, list[str]]:
    """The corrected return of each listed day, after the checks of docs/frozen_cor_days.md. Returns
    (date, ticker, value) rows and the problems found; with any problem nothing should be written."""
    close, divs = chart_frame(chart)
    listed = [pd.Timestamp(d) for d in days]
    rows, problems = [], []
    for ts in listed:
        if ts not in close.index:
            problems.append(f"{ts.date()}: no close in the cache")
            continue
        i = close.index.get_loc(ts)
        if i == 0:
            problems.append(f"{ts.date()}: no previous close in the cache")
            continue
        prev, cl = float(close.iloc[i - 1]), float(close.iloc[i])
        dv = divs.get(ts, [])
        if len(dv) != 1:
            problems.append(f"{ts.date()}: {len(dv)} dividends in the cache, not one")
            continue
        pv = float(panel.get(ts, np.nan))
        if not (np.isfinite(pv) and abs(pv - ((cl + dv[0]) / prev - 1.0)) <= PANEL_TOL):
            problems.append(f"{ts.date()}: the panel's value is not (close + dividend) / previous close - 1")
            continue
        rows.append({"date": ts, "ticker": TICKER, "value": cl / prev - 1.0})
    # Cencora's own dividends fall on other days: in the span, every listed day is in a quarter's last
    # month and every other dividend in February, May, August or November
    lo, hi = pd.Timestamp(SPAN[0]), pd.Timestamp(SPAN[1])
    for d in sorted(k for k in divs if lo <= k <= hi):
        if d in listed and d.month in OWN_MONTHS:
            problems.append(f"{d.date()}: a listed day in a month of Cencora's own dividends")
        if d not in listed and d.month not in OWN_MONTHS:
            problems.append(f"{d.date()}: a dividend outside Cencora's months that is not listed")
    return pd.DataFrame(rows, columns=["date", "ticker", "value"]), problems


def load_values(folder: Path) -> pd.Series | None:
    """The corrected values by (date, ticker); None without the file."""
    p = Path(folder) / VALUES_FILE
    if not p.exists():
        return None
    df = pd.read_parquet(p)
    return pd.Series(df["value"].to_numpy(dtype=float),
                     index=pd.MultiIndex.from_arrays([pd.DatetimeIndex(df["date"]), df["ticker"].astype(str)]))


def save_values(folder: Path, df: pd.DataFrame) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / VALUES_FILE
    tmp = p.with_name(p.name + ".part")
    df[["date", "ticker", "value"]].reset_index(drop=True).to_parquet(tmp)
    tmp.replace(p)
    return p


def apply(tr: pd.DataFrame, values: pd.Series | None, days=DAYS, ticker: str = TICKER) -> tuple[pd.DataFrame, dict]:
    """The panel with each listed day of `ticker` replaced from `values`, or set missing when there is no
    value. Days the panel does not hold are skipped. The info names days, never a value."""
    out = tr.copy()
    info = {"rule_id": RULE_ID, "ticker": ticker, "listed": len(days), "replaced": 0, "set_missing": [],
            "not_in_panel": []}
    for d in days:
        ts = pd.Timestamp(d)
        if ticker not in out.columns or ts not in out.index:
            info["not_in_panel"].append(f"{ticker} {d}")
            continue
        v = values.get((ts, ticker)) if values is not None else None
        if v is None or not np.isfinite(v):
            out.at[ts, ticker] = np.nan
            info["set_missing"].append(f"{ticker} {d}")
        else:
            out.at[ts, ticker] = float(v)
            info["replaced"] += 1
    return out, info


__all__ = ["RULE_ID", "TICKER", "DAYS", "IN_CALIBRATION", "REASON", "VALUES_FILE", "chart_frame", "corrected_values",
           "load_values", "save_values", "apply"]
