"""Spin-off days in the frozen Yahoo panel (docs/spinoff_days.md, rule spinoff-days-v1 with Amendment 1).

statarb's Yahoo panel books a spin-off day by the open-to-close return when Yahoo encoded the spin-off
as an odd-ratio split, and otherwise books the unadjusted price drop as a loss. detect() applies the
v1 screen to return frames: Alpaca's adjustment shows a distribution of at least 1% and Yahoo's return
differs from Alpaca's all-adjusted return by at least 1%. select() applies Amendment 1: of those days,
only the ones with a spin-off or special cash dividend listed by Alpaca's corporate-actions endpoint
that Yahoo booked as the unadjusted price move are replaced. DAYS lists the replaced days (date,
ticker, reason) as found by scripts/find_spinoff_days.py; apply() puts Alpaca's all-adjusted return on
each of them, from the local values file, or sets the day missing when that file has no value. Alpaca's
values are never committed.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .overlap import check_feed

RULE_ID = "spinoff-days-v1"
AMENDMENT = "Amendment 1 (2026-12-24): only listed spin-offs and special dividends that Yahoo left unadjusted"
WINDOW = (pd.Timestamp("2016-01-04"), pd.Timestamp("2026-11-12"))
DOWNLOAD_FROM = pd.Timestamp("2015-12-31")
ASOF = "2026-11-12"
MIN_DIST = 0.01            # a distribution of at least 1% of the previous close (Alpaca's adjustment)
MIN_GAP = 0.01             # Yahoo's return at least 1% away from Alpaca's all-adjusted return
BOOKING_TOL = 0.005        # how Yahoo booked the day: unadjusted / open-to-close within 0.5%
REASON_DAYS = 3            # a corporate action within 3 calendar days of the date names the reason

# (date, ticker, reason): the days spinoff-days-v1 with Amendment 1 replaces, from
# scripts/find_spinoff_days.py (run 2026-12-24, IEX feed; Alpaca's history starts in July 2020 for
# most names, see docs/spinoff_days.md for what is not covered)
DAYS: tuple[tuple[str, str, str], ...] = (
    ("2026-04-01", "APTV", "spin-off of VGNT; Yahoo booked the unadjusted price drop"),
    ("2026-10-14", "SKYD", "spin-off of SKYD-WS; Yahoo booked the unadjusted price drop"),
)


def values_file(feed: str) -> str:
    return f"spinoff_returns_{check_feed(feed)}.parquet"


def one_day_returns(bars: pd.DataFrame, days: pd.DatetimeIndex, field: str = "close") -> pd.DataFrame:
    """Close-to-close returns on NYSE `days` from a long frame of bars, only where the day and the
    previous NYSE day both have a bar (no close is carried over a gap, unlike alpaca.close_returns)."""
    days = pd.DatetimeIndex(days)
    if bars.empty:
        return pd.DataFrame(index=days[1:], dtype=float)
    px = bars.pivot_table(index="date", columns="symbol", values=field, aggfunc="last").reindex(days)
    r = (px / px.shift(1) - 1.0).iloc[1:]
    r.index.name, r.columns.name = None, None
    return r.astype(float)


def open_to_close(bars: pd.DataFrame, days: pd.DatetimeIndex) -> pd.DataFrame:
    """The session's close / open - 1 (needs bars with an open column)."""
    days = pd.DatetimeIndex(days)
    c = bars.pivot_table(index="date", columns="symbol", values="close", aggfunc="last").reindex(days)
    o = bars.pivot_table(index="date", columns="symbol", values="open", aggfunc="last").reindex(days)
    r = (c / o - 1.0).iloc[1:]
    r.index.name, r.columns.name = None, None
    return r.astype(float)


def detect(yahoo: pd.DataFrame, split: pd.DataFrame, all_: pd.DataFrame, oc: pd.DataFrame | None = None,
           window=WINDOW) -> pd.DataFrame:
    """Every day inside `window` with a gap |r_Yahoo - r_all| >= MIN_GAP or a distribution
    D = (1 + r_all) / (1 + r_split) - 1 >= MIN_DIST, where all three returns exist. Columns: date,
    ticker, yahoo, alpaca (r_all), split, oc, distribution, gap, booking (unadjusted / open-to-close /
    other / adjusted), replace (D >= MIN_DIST and |gap| >= MIN_GAP: the rule's replaced day)."""
    lo, hi = pd.Timestamp(window[0]), pd.Timestamp(window[1])
    idx = all_.index[(all_.index >= lo) & (all_.index <= hi)]
    cols = [c for c in all_.columns if c in yahoo.columns and c in split.columns]
    Y, P, A = (f.reindex(index=idx, columns=cols) for f in (yahoo, split, all_))
    O = oc.reindex(index=idx, columns=cols) if oc is not None else pd.DataFrame(np.nan, index=idx, columns=cols)
    have = Y.notna() & P.notna() & A.notna()
    dist = (1.0 + A) / (1.0 + P) - 1.0
    gap = Y - A
    flag = have & ((gap.abs() >= MIN_GAP) | (dist >= MIN_DIST))
    out = []
    for c in cols:
        for d in idx[flag[c].to_numpy()]:
            y, p, a, o, D, g = Y.at[d, c], P.at[d, c], A.at[d, c], O.at[d, c], dist.at[d, c], gap.at[d, c]
            if abs(g) < MIN_GAP:
                booking = "adjusted"
            elif abs(y - p) <= BOOKING_TOL:
                booking = "unadjusted"
            elif np.isfinite(o) and abs(y - o) <= BOOKING_TOL:
                booking = "open-to-close"
            else:
                booking = "other"
            out.append({"date": d, "ticker": c, "yahoo": float(y), "alpaca": float(a), "split": float(p),
                        "oc": float(o) if np.isfinite(o) else np.nan, "distribution": float(D), "gap": float(g),
                        "booking": booking, "replace": bool(D >= MIN_DIST and abs(g) >= MIN_GAP)})
    cols_out = ["date", "ticker", "yahoo", "alpaca", "split", "oc", "distribution", "gap", "booking", "replace"]
    return pd.DataFrame(out, columns=cols_out).sort_values(["date", "ticker"]).reset_index(drop=True)


def reasons(cand: pd.DataFrame, actions: pd.DataFrame | None) -> list[str]:
    """The reason of each candidate row: the spin-off or special dividend that Alpaca's corporate-actions
    endpoint lists for the ticker within REASON_DAYS of the date, else a distribution in Alpaca's
    adjustment; plus how Yahoo booked the day."""
    booked = {"unadjusted": "Yahoo booked the unadjusted price drop",
              "open-to-close": "Yahoo booked the open-to-close return",
              "other": "Yahoo's return matches neither the adjusted nor the unadjusted move"}
    out = []
    for _, r in cand.iterrows():
        what = "distribution in Alpaca's adjustment (no spin-off or special dividend listed)"
        if actions is not None and len(actions):
            near = actions[(actions["symbol"] == r["ticker"])
                           & ((actions["ex_date"] - pd.Timestamp(r["date"])).abs() <= pd.Timedelta(days=REASON_DAYS))]
            spin = near[near["type"].str.startswith("spin")]
            special = near[near["type"].str.startswith("cash") & (near["special"] == True)]  # noqa: E712
            if len(spin):
                new = sorted(dict.fromkeys(x for x in spin["new_symbol"] if x))
                what = "spin-off" + (f" of {', '.join(new)}" if new else "")
            elif len(special):
                what = "special cash dividend"
        out.append(f"{what}; {booked.get(r['booking'], r['booking'])}")
    return out


def listed(actions: pd.DataFrame | None, ticker: str, date, days: int = REASON_DAYS) -> pd.DataFrame:
    """The spin-offs and special cash dividends that `actions` lists for `ticker` within `days`
    calendar days of `date` (ordinary dividends are not corporate actions in this sense)."""
    if actions is None or not len(actions):
        return pd.DataFrame(columns=["type", "symbol", "ex_date", "new_symbol", "special", "rate"])
    near = actions[(actions["symbol"] == ticker)
                   & ((actions["ex_date"] - pd.Timestamp(date)).abs() <= pd.Timedelta(days=days))]
    keep = near["type"].str.startswith("spin") | (near["type"].str.startswith("cash") & (near["special"] == True))  # noqa: E712
    return near[keep]


def select(cand: pd.DataFrame, actions: pd.DataFrame | None) -> pd.Series:
    """Amendment 1: a v1 day (column replace) is replaced only when Alpaca lists a spin-off or a special
    cash dividend for the ticker within REASON_DAYS of the date and Yahoo booked the unadjusted price
    move. The other v1 days are distributions that exist only in Alpaca's adjustment (duplicated or
    misattributed dividend records) or spin-offs Yahoo already booked another way."""
    if not len(cand):
        return pd.Series(dtype=bool)
    ok = [bool(r["replace"]) and r["booking"] == "unadjusted" and len(listed(actions, r["ticker"], r["date"])) > 0
          for _, r in cand.iterrows()]
    return pd.Series(ok, index=cand.index, dtype=bool)


def holding_return(prev_close: float, close: float, distributed: float) -> float:
    """(close + value distributed per share) / previous close - 1: the panel's definition of a day's
    total return, used to check a corporate action's size from listed terms and closing prices."""
    return (close + distributed) / prev_close - 1.0


def load_values(folder: Path, feed: str | None) -> pd.Series | None:
    """Alpaca's all-adjusted returns on the listed days, indexed by (date, ticker); None without a file
    (or without a valid feed)."""
    if feed is None:
        return None
    p = Path(folder) / values_file(feed)
    if not p.exists():
        return None
    df = pd.read_parquet(p)
    return pd.Series(df["alpaca"].to_numpy(dtype=float),
                     index=pd.MultiIndex.from_arrays([pd.DatetimeIndex(df["date"]), df["ticker"].astype(str)]))


def save_values(folder: Path, feed: str, cand: pd.DataFrame) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / values_file(feed)
    tmp = p.with_name(p.name + ".part")
    cand[["date", "ticker", "alpaca"]].reset_index(drop=True).to_parquet(tmp)
    tmp.replace(p)
    return p


def apply(tr: pd.DataFrame, values: pd.Series | None, days=DAYS) -> tuple[pd.DataFrame, dict]:
    """The panel with each listed day replaced by Alpaca's value from `values`, or set missing when
    there is none (the unadjusted Yahoo value is never kept). Days or tickers the panel does not hold
    are skipped. The info lists what was done, never a value."""
    out = tr.copy()
    info = {"rule_id": RULE_ID, "amendment": AMENDMENT, "listed": len(days), "replaced": 0, "set_missing": [],
            "not_in_panel": []}
    for d, t, _ in days:
        ts = pd.Timestamp(d)
        if t not in out.columns or ts not in out.index:
            info["not_in_panel"].append(f"{t} {d}")
            continue
        v = values.get((ts, t)) if values is not None else None
        if v is None or not np.isfinite(v):
            out.at[ts, t] = np.nan
            info["set_missing"].append(f"{t} {d}")
        else:
            out.at[ts, t] = float(v)
            info["replaced"] += 1
    return out, info


def days_frame(days=DAYS) -> pd.DataFrame:
    return pd.DataFrame(list(days), columns=["date", "ticker", "reason"])


__all__ = ["RULE_ID", "AMENDMENT", "WINDOW", "DOWNLOAD_FROM", "ASOF", "MIN_DIST", "MIN_GAP", "BOOKING_TOL", "DAYS",
           "values_file", "one_day_returns", "open_to_close", "detect", "reasons", "listed", "select", "holding_return",
           "load_values", "save_values", "apply", "days_frame"]
