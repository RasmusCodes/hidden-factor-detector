"""Spin-off days in the frozen Yahoo panel (docs/spinoff_days.md, rule spinoff-days-v1 with Amendments 1
and 2).

statarb's Yahoo panel books a spin-off day by the open-to-close return when Yahoo encoded the spin-off
as an odd-ratio split, and otherwise books the unadjusted price drop as a loss. detect() applies the
v1 screen to return frames: Alpaca's adjustment shows a distribution of at least 1% and Yahoo's return
differs from Alpaca's all-adjusted return by at least 1%. select() applies Amendment 1: of those days,
only the ones with a spin-off or special cash dividend listed by Alpaca's corporate-actions endpoint
that Yahoo booked as the unadjusted price move are replaced. DAYS lists the replaced days (date,
ticker, reason) as found by scripts/find_spinoff_days.py, which stores Alpaca's all-adjusted return on
each (load_alpaca).

Amendment 2 (2026-12-26): check_days() puts each listed day through the Alpaca adjustment check
(hfd.adjcheck.check_span, rule alpaca-adjustment-check-v1 with Addendum 2) as an Alpaca day holding
that return. A day flagged as a spin-off off its listed terms takes the listed-terms return, a day
within the tolerance keeps Alpaca's value, and any other outcome sets the day missing.
scripts/value_spinoff_days.py stores the result (save_checked); load_values() reads it, and apply()
puts each value on its day, or sets the day missing when there is none. Alpaca's values and the
checked values are never committed.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import adjcheck as AC
from .overlap import check_feed

RULE_ID = "spinoff-days-v1"
AMENDMENT = ("Amendments 1 and 2 (2026-12-24, 2026-12-26): only listed spin-offs and special dividends that Yahoo "
             "left unadjusted; each replaced day checked against its listed terms (alpaca-adjustment-check-v1, "
             "Addendum 2)")
WINDOW = (pd.Timestamp("2016-01-04"), pd.Timestamp("2026-11-12"))
DOWNLOAD_FROM = pd.Timestamp("2015-12-31")
ASOF = "2026-11-12"
MIN_DIST = 0.01            # a distribution of at least 1% of the previous close (Alpaca's adjustment)
MIN_GAP = 0.01             # Yahoo's return at least 1% away from Alpaca's all-adjusted return
BOOKING_TOL = 0.005        # how Yahoo booked the day: unadjusted / open-to-close within 0.5%
REASON_DAYS = 3            # a corporate action within 3 calendar days of the date names the reason

# Amendment 2: what the adjustment check makes of a listed day, besides its own spin-off kinds
WITHIN = "spin-off within 1 point of its listed terms"
NOT_SPIN = "not checked as a listed spin-off"
NO_ALPACA = "no Alpaca value stored"
KEPT = "Alpaca's value kept"
CHECK_COLS = ["date", "ticker", "alpaca", "value", "kind", "reason", "handling"]

# (date, ticker, reason): the days spinoff-days-v1 with Amendment 1 replaces, from
# scripts/find_spinoff_days.py (run 2026-12-24, IEX feed; Alpaca's history starts in July 2020 for
# most names, see docs/spinoff_days.md for what is not covered)
DAYS: tuple[tuple[str, str, str], ...] = (
    ("2026-04-01", "APTV", "spin-off of VGNT; Yahoo booked the unadjusted price drop"),
    ("2026-10-14", "SKYD", "spin-off of SKYD-WS; Yahoo booked the unadjusted price drop"),
)


def values_file(feed: str) -> str:
    return f"spinoff_returns_{check_feed(feed)}.parquet"


def checked_file(feed: str) -> str:
    return f"spinoff_checked_{check_feed(feed)}.parquet"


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


def _by_day(df: pd.DataFrame, col: str) -> pd.Series:
    return pd.Series(df[col].to_numpy(dtype=float),
                     index=pd.MultiIndex.from_arrays([pd.DatetimeIndex(df["date"]), df["ticker"].astype(str)]))


def load_alpaca(folder: Path, feed: str | None) -> pd.Series | None:
    """Alpaca's all-adjusted returns on the listed days (written by scripts/find_spinoff_days.py),
    indexed by (date, ticker); None without a file (or without a valid feed)."""
    if feed is None:
        return None
    p = Path(folder) / values_file(feed)
    if not p.exists():
        return None
    return _by_day(pd.read_parquet(p), "alpaca")


def save_values(folder: Path, feed: str, cand: pd.DataFrame) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / values_file(feed)
    tmp = p.with_name(p.name + ".part")
    cand[["date", "ticker", "alpaca"]].reset_index(drop=True).to_parquet(tmp)
    tmp.replace(p)
    return p


def check_days(client, alpaca: pd.Series | None, days=DAYS, asof: str = ASOF) -> tuple[pd.DataFrame, dict]:
    """Amendment 2: each listed day through the Alpaca adjustment check (hfd.adjcheck.check_span, with
    Addendum 2) as an Alpaca day holding Alpaca's all-adjusted return from `alpaca`; the parent's bars are
    read as of `asof`. A day flagged as a spin-off off its listed terms takes the listed-terms return; a
    spin-off valued within the tolerance keeps Alpaca's value; a day that cannot be valued, a spin-off not
    applied, a day the check does not value as a listed spin-off and a day without an Alpaca value are set
    missing. Returns one row per day (CHECK_COLS: Alpaca values, local only) and the info (dates,
    tickers, kinds, handling and counts, never a value)."""
    rows, calls = [], client.calls
    for d, t, _ in days:
        ts = pd.Timestamp(d)
        a = alpaca.get((ts, t)) if alpaca is not None else None
        a = float(a) if a is not None and np.isfinite(a) else np.nan
        row = {"date": ts, "ticker": t, "alpaca": a, "value": np.nan, "kind": NO_ALPACA, "reason": "",
               "handling": AC.SET_MISSING}
        if np.isfinite(a):
            frame = pd.DataFrame({t: [a]}, index=pd.DatetimeIndex([ts]))
            flags, info, _ = AC.check_span(client, frame, pd.Timestamp(asof))
            f = flags[(pd.to_datetime(flags["date"]) == ts).to_numpy() & (flags["ticker"] == t).to_numpy()]
            if len(f) and f["kind"].iloc[0] == AC.SPIN_OFF_TERMS and np.isfinite(f["value"].iloc[0]):
                row.update(value=float(f["value"].iloc[0]), kind=AC.SPIN_OFF_TERMS, reason=f["reason"].iloc[0],
                           handling=AC.REPLACED)
            elif len(f) and f["kind"].iloc[0] in (AC.SPIN_NO_VALUE, AC.SPIN_UNAPPLIED):
                row.update(kind=f["kind"].iloc[0], reason=f["reason"].iloc[0])
            elif len(f):                     # flagged as a dividend day: the spin-off is not listed that day
                row.update(kind=NOT_SPIN, reason=f["kind"].iloc[0])
            elif info.get("spinoff_days") == 1:
                row.update(value=a, kind=WITHIN, handling=KEPT)
            else:
                row.update(kind=NOT_SPIN, reason="; ".join(sorted(info.get("not_checked") or {})))
        rows.append(row)
    out = pd.DataFrame(rows, columns=CHECK_COLS)
    lines = [f"{r.date.date()} {r.ticker}: {r.kind}{f'; {r.reason}' if r.reason else ''} ({r.handling})"
             for r in out.itertuples(index=False)]
    info = {"rule_id": RULE_ID, "amendment": AMENDMENT, "check_rule": AC.RULE_ID, "check_addendum": AC.ADDENDUM,
            "asof": str(asof), "feed": getattr(client, "feed", None), "listed": len(out),
            "replaced": int((out["handling"] == AC.REPLACED).sum()), "kept": int((out["handling"] == KEPT).sum()),
            "set_missing": int((out["handling"] == AC.SET_MISSING).sum()), "calls": client.calls - calls,
            "days": lines}
    return out, info


def save_checked(folder: Path, feed: str, checked: pd.DataFrame) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / checked_file(feed)
    tmp = p.with_name(p.name + ".part")
    checked.reindex(columns=CHECK_COLS).reset_index(drop=True).to_parquet(tmp)
    tmp.replace(p)
    return p


def load_values(folder: Path, feed: str | None) -> pd.Series | None:
    """The values the build puts on the listed days (Amendment 2): each day's checked value, indexed by
    (date, ticker), NaN where the check sets the day missing. A day checked with another Alpaca value
    than the one stored now (load_alpaca) is left out, so the build sets it missing until it is checked
    again. None without the checked file or Alpaca's values (or without a valid feed)."""
    if feed is None:
        return None
    p = Path(folder) / checked_file(feed)
    alp = load_alpaca(folder, feed)
    if alp is None or not p.exists():
        return None
    df = pd.read_parquet(p)
    checked, value = _by_day(df, "alpaca"), _by_day(df, "value")
    now = alp[~alp.index.duplicated(keep="last")].reindex(checked.index)
    same = np.isclose(checked.to_numpy(), now.to_numpy(), rtol=0.0, atol=1e-12)
    return value[same]


def apply(tr: pd.DataFrame, values: pd.Series | None, days=DAYS) -> tuple[pd.DataFrame, dict]:
    """The panel with each listed day replaced by its value from `values` (load_values: the checked
    values of Amendment 2), or set missing when there is none (the unadjusted Yahoo value is never kept).
    Days or tickers the panel does not hold are skipped. The info lists what was done, never a value."""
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
           "WITHIN", "NOT_SPIN", "NO_ALPACA", "KEPT", "CHECK_COLS", "values_file", "checked_file", "one_day_returns",
           "open_to_close", "detect", "reasons", "listed", "select", "holding_return", "load_alpaca", "save_values",
           "check_days", "save_checked", "load_values", "apply", "days_frame"]
