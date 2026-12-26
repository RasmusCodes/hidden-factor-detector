"""Alpaca adjustment check: rule alpaca-adjustment-check-v1 (docs/alpaca_adjustment_check.md).

The returns spliced after 2026-11-12 come from Alpaca's adjustment=all bars (hfd.alpaca), which carry
each dividend and spin-off as a step in the price history. The 2016-2026 comparison with the frozen
Yahoo panel (docs/spinoff_days.md) found days where that step is wrong: the same dividend counted twice
(FRT, XEL, TDG), another security's dividends applied after a ticker changed hands (DOC), an adjustment
far larger than the listed dividend (WTW), and a listed spin-off left out (PFE). This module checks
every stored Alpaca day after 2026-11-12 against what Alpaca itself lists:

    D = (1 + r_all) / (1 + r_split) - 1    the distribution in Alpaca's adjustment that day
    E = C / (P - C)                         C: cash per share of the day's listed dividends,
                                            P: the raw close of the previous day (Alpaca's factor)

C sums the day's cash dividends after clean_dividends() has dropped duplicate records and other
securities' records. A day is flagged when |D - E| >= TOL, or when a listed spin-off shows no
adjustment (|D| < SPIN_MIN). In the build (apply), a flagged dividend day takes the value of Alpaca's
own split-adjusted bars and cleaned records, (1 + r_split) (1 + E) - 1; a listed spin-off that was not
applied, or a flagged dividend day with a listed split, is set missing. Alpaca days after the last day
the check covered stay out of the build until a later check covers them. The store itself is never
changed: the build applies the latest check's flags.

Addendum 1 (2026-12-26) widens the scope to the joiners' history before 2026-11-13 (names without Yahoo
data, whose history the splice takes from Alpaca): run() checks it as a second span, after the listing
cut of hfd.alpaca.listing_cut, and apply() uses a joiner's history only when the latest successful check
covered it from its first day.

Addendum 2 (2026-12-26) checks the size of an applied spin-off (|D| >= SPIN_MIN) against its listed
terms. The listed-terms return is h = r_split + V / P: V is the value distributed per share, each new
company's raw close on the ex-date times its share ratio (new_rate / source_rate) plus the day's cleaned
cash dividends, and P the previous raw close. On a day without a split, h is the holding return of
hfd.spinoffs.holding_return. A day with |r_all - h| >= SPIN_TOL is flagged and takes h. A day whose
listed-terms return cannot be computed (spin_value: no share ratio, no close of a new company on the
ex-date, different terms listed for one new company; or no usable previous raw close, or a listed split
that day) is flagged and set missing, as an unapplied spin-off is. A spin-off listed twice with the
same terms counts once. check_span downloads the new companies' raw closes (new_closes), one request per
ex-date with asof = that day.

Only the free plan's endpoints are used (bars with adjustment=split and raw, corporate actions), with
the same keys as the download (hfd.alpaca); the keys never reach the log or the flags file. The flags
file (data/raw/local/alpaca/adjustment_flags_<feed>.parquet) holds Alpaca values and stays local; the
log and the manifest name flagged days by date, ticker and kind only.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import alpaca as AL
from . import sources as S
from .overlap import check_feed

RULE_ID = "alpaca-adjustment-check-v1"
ADDENDUM = ("Addenda 1 and 2 (2026-12-26): the joiners' history before 2026-11-13, from their first trading "
            "days; the size of applied spin-offs, against their listed terms")
TOL = 0.0025                # |D - E| of at least 0.25 percentage points
SPIN_MIN = 0.001            # a listed spin-off with |D| under 0.1% was not applied
SPIN_TOL = 0.01             # Addendum 2: |r_all - h| of at least 1 percentage point (spinoff-days-v1's gap)
REGULAR_DAYS = 400          # an ordinary dividend within this many days before marks a regular payer
AHEAD_DAYS = 120            # the actions endpoint filters on the process date (up to 68 days after the
                            # ex-date in 2020-2026): records are asked for up to 120 days past the last day
HISTORY_DAYS = 430          # and from 430 days before the first day (renames, the regular-payer test)
LEAD_DAYS = 10              # bars from 10 calendar days before the first day (its previous close)
CHECK_FROM = AL.SPLICE_START
LOG_KEY = "alpaca_adjustment_check"

LARGER = "adjustment larger than the listed dividends"
UNLISTED = "adjustment with no dividend listed"
SMALLER = "adjustment smaller than the listed dividends"
SPIN_UNAPPLIED = "listed spin-off not applied"
SPIN_OFF_TERMS = "spin-off adjustment off its listed terms"
SPIN_NO_VALUE = "applied spin-off that cannot be valued"
REPLACED, SET_MISSING = "replaced", "set missing"
NC_SPLIT = "listed split and dividend on the same day"
NC_PREV = "no previous raw close"
NC_BAR = "no split-adjusted return"
WHY_CUSIP = "same dividend listed under two CUSIPs"
WHY_TWICE = "same dividend listed twice"
WHY_SPECIAL = "special dividend listed again as ordinary"
WHY_OTHER = "another security's dividend (listed under {t} before {o} became {t})"
WHY_SPIN_TWICE = "same spin-off listed twice"
NV_NEW = "no new company listed"
NV_RATE = "no share ratio listed for {n}"
NV_TERMS = "different terms listed for {n}"
NV_CLOSE = "no close of {n} on the ex-date"
NV_PREV = "no usable previous raw close"
NV_SPLIT = "listed split the same day"
NOT_RUN = ("Alpaca days after 2026-11-12 are held back until the adjustment check has covered them, and so is "
           "the joiners' history before 2026-11-13 (docs/alpaca_adjustment_check.md)")
NOTHING = "nothing to check: no Alpaca returns stored after 2026-11-12 and no joiner's history"
FLAG_COLS = ["date", "ticker", "kind", "reason", "D", "E", "r_all", "r_split", "value", "handling"]
SPLIT_KINDS = ("forward_splits", "reverse_splits", "unit_splits", "stock_dividends")


def flags_file(feed: str) -> str:
    return f"adjustment_flags_{check_feed(feed)}.parquet"


# ---------------------------------------------------------------------------------------------
# records
# ---------------------------------------------------------------------------------------------

def _sym(s) -> str | None:
    return AL.from_alpaca(s) if isinstance(s, str) and s else None


def _day(s) -> pd.Timestamp:
    return pd.to_datetime(s, errors="coerce") if s else pd.NaT


def records_frames(records) -> dict[str, pd.DataFrame]:
    """Typed frames from corporate-action records (dicts with 'kind', the response's list name), with
    symbols in the panel's form: dividends (id, symbol, cusip, ex_date, rate, special, process_date),
    renames (old, new, old_cusip, new_cusip, date), spinoffs (symbol, new_symbol, ex_date, rate: new
    shares, source_rate: parent shares) and splits (symbol, ex_date, kind). A record listed twice (same
    id) counts once."""
    div, ren, spin, spl, seen = [], [], [], [], set()
    for r in records:
        k, rid = r.get("kind"), r.get("id")
        if rid is not None:
            if (k, rid) in seen:
                continue
            seen.add((k, rid))
        if k == "cash_dividends":
            div.append({"id": rid, "symbol": _sym(r.get("symbol")), "cusip": r.get("cusip") or "",
                        "ex_date": _day(r.get("ex_date")), "rate": round(float(r.get("rate") or 0.0), 8),
                        "special": bool(r.get("special")), "process_date": _day(r.get("process_date"))})
        elif k == "name_changes":
            ren.append({"old": _sym(r.get("old_symbol")), "new": _sym(r.get("new_symbol")),
                        "old_cusip": r.get("old_cusip") or "", "new_cusip": r.get("new_cusip") or "",
                        "date": _day(r.get("process_date"))})
        elif k == "spin_offs":
            spin.append({"symbol": _sym(r.get("source_symbol")), "new_symbol": _sym(r.get("new_symbol")),
                         "ex_date": _day(r.get("ex_date")), "rate": r.get("new_rate"),
                         "source_rate": r.get("source_rate")})
        elif k in SPLIT_KINDS:
            spl.append({"symbol": _sym(r.get("symbol") or r.get("old_symbol")),
                        "ex_date": _day(r.get("ex_date") or r.get("effective_date")), "kind": k})

    def frame(rows, cols, dates):
        df = pd.DataFrame(rows, columns=cols)
        for c in dates:
            df[c] = pd.to_datetime(df[c], errors="coerce")
        return df

    d = frame(div, ["id", "symbol", "cusip", "ex_date", "rate", "special", "process_date"], ["ex_date", "process_date"])
    d["rate"], d["special"] = d["rate"].astype(float), d["special"].astype(bool)
    return {"dividends": d.dropna(subset=["symbol", "ex_date"]).reset_index(drop=True),
            "renames": frame(ren, ["old", "new", "old_cusip", "new_cusip", "date"], ["date"]).dropna(subset=["old", "new", "date"]),
            "spinoffs": frame(spin, ["symbol", "new_symbol", "ex_date", "rate", "source_rate"],
                              ["ex_date"]).dropna(subset=["symbol", "ex_date"]),
            "splits": frame(spl, ["symbol", "ex_date", "kind"], ["ex_date"]).dropna(subset=["symbol", "ex_date"])}


def clean_dividends(div: pd.DataFrame, renames: pd.DataFrame, ticker: str, regular_days: int = REGULAR_DAYS
                    ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The dividend records that count for `ticker`, and the ones dropped with the reason (column why).

    1. Records listed under the ticker count, and so do those listed under the old symbol of a rename
       into the ticker (from another symbol) with an ex-date before the rename: the ticker's price
       history continues the old symbol's.
    2. Records listed under the ticker with an ex-date before such a rename belong to another security
       when their CUSIP is none of the renamed security's: the rename's two CUSIPs, the CUSIPs of the
       old symbol's records before the rename and of the ticker's records after it, and the CUSIPs of
       a same-ticker CUSIP change whose old CUSIP was that of the ticker's latest record before it
       (old DOC's dividends before PEAK became DOC; BNY, COR).
    3. Records of the same ex-date and rate count once when their CUSIPs differ (the same dividend under
       an old and a new CUSIP: FRT, BG) or when they agree in CUSIP and special flag (XEL). Of a special
       and an ordinary record with the same ex-date, rate and CUSIP, only the special one counts unless
       the ticker had another ordinary dividend in the `regular_days` before (TDG's special dividend
       listed twice; F's regular and supplemental dividends of the same size both count)."""
    dropped: list[pd.DataFrame] = []
    own = div[div["symbol"] == ticker]
    into = renames[(renames["new"] == ticker) & (renames["old"] != ticker)].sort_values("date")
    same = renames[(renames["new"] == ticker) & (renames["old"] == ticker)].sort_values("date")
    other = pd.Series(False, index=own.index)
    keep = []
    for r in into.itertuples(index=False):
        olds = div[(div["symbol"] == r.old) & (div["ex_date"] < r.date)]
        cus = {r.old_cusip, r.new_cusip} | set(olds["cusip"]) | set(own.loc[own["ex_date"] >= r.date, "cusip"])
        for s in same.itertuples(index=False):
            before = own[own["ex_date"] < s.date].sort_values("ex_date")
            if len(before) and before["cusip"].iloc[-1] == s.old_cusip:
                cus |= {s.old_cusip, s.new_cusip}
        cus.discard("")
        bad = (own["ex_date"] < r.date) & ~own["cusip"].isin(cus) & ~other
        if bad.any():
            dropped.append(own[bad].assign(why=WHY_OTHER.format(t=ticker, o=r.old)))
            other |= bad
        keep.append(olds)
    k = pd.concat([own[~other]] + keep) if keep else own
    k = k.drop_duplicates(subset=["id"]) if k["id"].notna().all() else k
    k = k.sort_values(["ex_date", "special", "cusip"], kind="stable")
    ordinary = k[~k["special"]]
    out = []
    for (t, _rate), g in k.groupby(["ex_date", "rate"], sort=True):
        if len(g) == 1:
            out.append(g)
            continue
        if g["cusip"].nunique() > 1:
            out.append(g.iloc[[0]])
            dropped.append(g.iloc[1:].assign(why=WHY_CUSIP))
            continue
        sp, od = g[g["special"]], g[~g["special"]]
        if len(sp) and len(od):
            prior = ordinary[(ordinary["ex_date"] < t) & (ordinary["ex_date"] >= t - pd.Timedelta(days=regular_days))]
            if len(prior):
                out.append(pd.concat([sp.iloc[[0]], od.iloc[[0]]]))
                rest = pd.concat([sp.iloc[1:], od.iloc[1:]])
                if len(rest):
                    dropped.append(rest.assign(why=WHY_TWICE))
            else:
                out.append(sp.iloc[[0]])
                dropped.append(pd.concat([od, sp.iloc[1:]]).assign(why=WHY_SPECIAL))
            continue
        out.append(g.iloc[[0]])
        dropped.append(g.iloc[1:].assign(why=WHY_TWICE))
    acc = pd.concat(out) if out else k.iloc[:0]
    drop = pd.concat(dropped) if dropped else k.iloc[:0].assign(why=pd.Series(dtype=object))
    return acc.reset_index(drop=True), drop.reset_index(drop=True)


# ---------------------------------------------------------------------------------------------
# the check
# ---------------------------------------------------------------------------------------------

def previous_close(bars: pd.DataFrame, days: pd.DatetimeIndex) -> pd.DataFrame:
    """The close of the previous NYSE day for each day of `days` but the first, carried over at most
    CARRY_DAYS missing days as in alpaca.close_returns."""
    days = pd.DatetimeIndex(days)
    if bars.empty:
        return pd.DataFrame(index=days[1:], dtype=float)
    px = bars.pivot_table(index="date", columns="symbol", values="close", aggfunc="last").reindex(days)
    out = px.ffill(limit=AL.CARRY_DAYS).shift(1).iloc[1:]
    out.index.name, out.columns.name = None, None
    return out.astype(float)


def _on_day(days: pd.DatetimeIndex, ts) -> pd.Timestamp | None:
    """The first day of `days` on or after `ts` (an ex-date on a closed day counts on the next session),
    or None outside the days."""
    if pd.isna(ts) or ts < days[0] or ts > days[-1]:
        return None
    return days[days.searchsorted(ts)]


def _positive(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, 10) if np.isfinite(v) and v > 0 else None


def spin_value(rows: pd.DataFrame, day: pd.Timestamp, new_close: dict) -> tuple[float, list[str], list[str], int]:
    """Addendum 2: the value one parent share distributes on `day` by its spin-off records `rows`: each
    new company's close on the day (new_close[(symbol, day)]) times new_rate / source_rate (a missing or
    non-positive source_rate counts as 1, as in scripts/find_spinoff_days.py). A new company listed more
    than once with the same terms counts once. Returns the value, the new companies, the reasons the
    value cannot be computed (empty when it can) and the number of records counted once."""
    value, news, why, dups = 0.0, [], [], 0
    for new, g in rows.groupby(rows["new_symbol"].fillna(""), sort=True):
        if not new:
            why.append(NV_NEW)
            continue
        news.append(new)
        terms = {(_positive(r), _positive(s) or 1.0) for r, s in zip(g["rate"], g["source_rate"])}
        if len(terms) > 1:
            why.append(NV_TERMS.format(n=new))
            continue
        dups += len(g) - 1
        rate, src = next(iter(terms))
        close = new_close.get((new, day), np.nan)
        if rate is None:
            why.append(NV_RATE.format(n=new))
        elif not (np.isfinite(close) and close > 0):
            why.append(NV_CLOSE.format(n=new))
        else:
            value += rate / src * float(close)
    return value, news, why, dups


def check(r_all: pd.DataFrame, r_split: pd.DataFrame, prev_raw: pd.DataFrame, frames: dict,
          regular_days: int = REGULAR_DAYS, new_close: dict | None = None) -> tuple[pd.DataFrame, dict]:
    """The flags (FLAG_COLS) for every name and day of r_all, the window checked, and the counts of what
    was checked or not. r_split and prev_raw: Alpaca's split-adjusted returns and raw previous closes,
    on r_all's days and names. new_close: the new companies' raw closes on their ex-dates,
    {(symbol, day): close} (Addendum 2; without it no applied spin-off can be valued)."""
    days = pd.DatetimeIndex(r_all.index)
    div, ren, spin, spl = (frames[k] for k in ("dividends", "renames", "spinoffs", "splits"))
    new_close = new_close or {}
    rows, notc, why_n = [], Counter(), Counter()
    n_days = n_div = n_spin = 0
    for T in r_all.columns:
        a = r_all[T]
        p = r_split[T] if T in r_split.columns else pd.Series(np.nan, index=days)
        pc = prev_raw[T] if T in prev_raw.columns else pd.Series(np.nan, index=days)
        acc, dr = clean_dividends(div, ren, T, regular_days)
        cash: dict = {}
        for t, rate in zip(acc["ex_date"], acc["rate"]):
            d = _on_day(days, t)
            if d is not None:
                cash[d] = cash.get(d, 0.0) + float(rate)
        why: dict = {}
        for t, w in zip(dr["ex_date"], dr["why"]):
            d = _on_day(days, t)
            if d is not None:
                why.setdefault(d, set()).add(w)
                why_n[w.split(" (")[0]] += 1
        mine = spin[spin["symbol"] == T]
        spin_rows: dict = {}
        for i, t in zip(mine.index, mine["ex_date"]):
            d = _on_day(days, t)
            if d is not None:
                spin_rows.setdefault(d, []).append(i)
        split_days = {_on_day(days, t) for t in spl.loc[spl["symbol"] == T, "ex_date"]} - {None}
        for d in days[a.notna().to_numpy()]:
            av, pv = float(a[d]), float(p.get(d, np.nan))
            if not np.isfinite(pv):
                notc[NC_BAR] += 1
                continue
            D = (1.0 + av) / (1.0 + pv) - 1.0
            base = {"date": d, "ticker": T, "D": D, "r_all": av, "r_split": pv}
            if d in spin_rows:
                n_days += 1
                if abs(D) < SPIN_MIN:
                    rows.append({**base, "kind": SPIN_UNAPPLIED, "reason": "", "E": np.nan, "value": np.nan,
                                 "handling": SET_MISSING})
                    continue
                # Addendum 2: an applied spin-off against its listed terms
                value, news, why_not, dups = spin_value(mine.loc[spin_rows[d]], d, new_close)
                if dups:
                    why_n[WHY_SPIN_TWICE] += dups
                if d in split_days:
                    why_not.append(NV_SPLIT)
                V, P = value + cash.get(d, 0.0), float(pc.get(d, np.nan))
                if not why_not and not (np.isfinite(P) and P > V):
                    why_not.append(NV_PREV)
                reason = "; ".join(x for x in (f"spin-off of {', '.join(news)}" if news else "",
                                               WHY_SPIN_TWICE if dups else "", *why_not) if x)
                if why_not:
                    rows.append({**base, "kind": SPIN_NO_VALUE, "reason": reason, "E": np.nan, "value": np.nan,
                                 "handling": SET_MISSING})
                    continue
                n_spin += 1
                h = pv + V / P
                if abs(av - h) >= SPIN_TOL:
                    rows.append({**base, "kind": SPIN_OFF_TERMS, "reason": reason, "E": V / (P - V), "value": h,
                                 "handling": REPLACED})
                continue
            C = cash.get(d, 0.0)
            E = 0.0
            if C > 0:
                if d in split_days:
                    notc[NC_SPLIT] += 1
                    continue
                P = float(pc.get(d, np.nan))
                if not (np.isfinite(P) and P > C):
                    notc[NC_PREV] += 1
                    continue
                E = C / (P - C)
                n_div += 1
            n_days += 1
            if abs(D - E) >= TOL:
                kind = UNLISTED if E == 0.0 else LARGER if D > E else SMALLER
                miss = d in split_days
                rows.append({**base, "kind": kind, "reason": "; ".join(sorted(why.get(d, ()))), "E": E,
                             "value": np.nan if miss else (1.0 + pv) * (1.0 + E) - 1.0,
                             "handling": SET_MISSING if miss else REPLACED})
    flags = pd.DataFrame(rows, columns=FLAG_COLS)
    flags = flags.sort_values(["date", "ticker"]).reset_index(drop=True)
    info = {"names": int(r_all.shape[1]), "name_days": int(n_days), "dividend_days": int(n_div),
            "spinoff_days": int(n_spin), "not_checked": dict(notc), "records_dropped": dict(why_n)}
    return flags, info


def describe(flags: pd.DataFrame) -> list[str]:
    """One line per flagged day: date, ticker, kind, reason, handling (never a value)."""
    out = []
    for r in flags.itertuples(index=False):
        reason = f"; {r.reason}" if isinstance(r.reason, str) and r.reason else ""
        out.append(f"{pd.Timestamp(r.date).date()} {r.ticker}: {r.kind}{reason} ({r.handling})")
    return out


# ---------------------------------------------------------------------------------------------
# the build
# ---------------------------------------------------------------------------------------------

def covered_joiners(alp: pd.DataFrame, last: dict) -> list[str]:
    """The joiners (stored stocks with returns before 2026-11-13) whose history before 2026-11-13 the
    check of `last` covered from its first day to its last (Addendum 1)."""
    cov = (last or {}).get("joiners") or {}
    out = []
    for t in AL.joiners_in(alp):
        s = alp.loc[:AL.FROZEN_END, t].dropna()
        c = cov.get(t)
        if c and pd.Timestamp(c[0]) <= s.index.min() and pd.Timestamp(c[1]) >= s.index.max():
            out.append(t)
    return out


def apply(alp: pd.DataFrame, flags: pd.DataFrame | None, log_entry: dict | None, feed: str | None
          ) -> tuple[pd.DataFrame, dict]:
    """The Alpaca store (after hfd.alpaca.listing_cut) as the build uses it. Days after 2026-11-12 count
    only through the last day the latest successful check of this feed covered (none before a check has
    run). A joiner's history before 2026-11-13 counts only when that check covered it from its first day
    (Addendum 1); otherwise it is held back. On the days used, each flagged day takes its value or is set
    missing. The info lists what was done (dates, tickers, kinds, counts), never a value."""
    info: dict = {"rule_id": RULE_ID, "addendum": ADDENDUM}
    last = (log_entry or {}).get("last_success") or {}
    if alp is None or alp.empty:
        info.update(status="nothing stored")
        return alp, info
    joiners = AL.joiners_in(alp)
    if not (last.get("rule_id") == RULE_ID and last.get("feed") == feed and last.get("checked_through")):
        out = alp.loc[:AL.FROZEN_END].copy()
        n_j = int(out[joiners].notna().sum().sum()) if joiners else 0
        if joiners:
            out.loc[:, joiners] = np.nan
        info.update(status="not run", note=NOT_RUN,
                    held_back_days=int(len(alp.loc[CHECK_FROM:].dropna(how="all"))),
                    joiners_covered=[], joiner_returns_held_back=n_j)
        return out, info
    through = pd.Timestamp(last["checked_through"])
    out = alp.loc[:through].copy()
    covered = covered_joiners(alp, last)
    n_j = 0
    for t in joiners:
        if t not in covered:
            n_j += int(out.loc[:AL.FROZEN_END, t].notna().sum())
            out.loc[:AL.FROZEN_END, t] = np.nan
    done = []
    n_rep = n_miss = 0
    for r in (flags.itertuples(index=False) if flags is not None else ()):
        d = pd.Timestamp(r.date)
        if d > through or d not in out.index or r.ticker not in out.columns:
            continue
        if d < CHECK_FROM and r.ticker not in covered:
            continue
        if r.handling == REPLACED and np.isfinite(r.value):
            out.at[d, r.ticker] = float(r.value)
            n_rep += 1
        else:
            out.at[d, r.ticker] = np.nan
            n_miss += 1
        reason = f"; {r.reason}" if isinstance(r.reason, str) and r.reason else ""
        done.append(f"{d.date()} {r.ticker}: {r.kind}{reason} ({REPLACED if r.handling == REPLACED else SET_MISSING})")
    info.update(status="applied", checked_utc=last.get("run_utc"), check_addendum=last.get("addendum"),
                window=last.get("window"), checked_through=str(through.date()), joiners_window=last.get("joiners_window"),
                joiners_covered=covered, joiner_returns_held_back=n_j, flags=len(done), replaced=n_rep,
                set_missing=n_miss,
                held_back_days=int(len(alp.loc[through + pd.Timedelta(days=1):].dropna(how="all"))), days=done)
    return out, info


# ---------------------------------------------------------------------------------------------
# store, log, refresh step
# ---------------------------------------------------------------------------------------------

def save_flags(folder: Path, feed: str, flags: pd.DataFrame) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / flags_file(feed)
    tmp = p.with_name(p.name + ".part")
    flags.reindex(columns=FLAG_COLS).to_parquet(tmp)
    tmp.replace(p)
    return p


def load_flags(folder: Path, feed: str | None) -> pd.DataFrame | None:
    if feed is None:
        return None
    p = Path(folder) / flags_file(feed)
    if not p.exists():
        return None
    df = pd.read_parquet(p)
    df["date"] = pd.to_datetime(df["date"])
    return df


def read_log(folder: Path) -> dict:
    p = Path(folder) / AL.LOG_FILE
    return json.loads(p.read_text(encoding="utf-8")).get(LOG_KEY, {}) if p.exists() else {}


def write_log(folder: Path, entry: dict) -> None:
    """Merge this run's entry into fetch_log.json under LOG_KEY. A successful check also becomes
    last_success (what the build uses); otherwise the previous last_success is kept."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / AL.LOG_FILE
    old = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    prev = old.get(LOG_KEY, {})
    if entry.get("status") == "checked":
        entry["last_success"] = {k: entry.get(k) for k in ("rule_id", "addendum", "feed", "run_utc", "window",
                                                           "checked_through", "joiners_window", "joiners", "flags")}
    elif prev.get("last_success"):
        entry["last_success"] = prev["last_success"]
    old[LOG_KEY] = entry
    p.write_text(json.dumps(old, indent=1, sort_keys=True), encoding="utf-8")


def new_closes(client: AL.Client, spin: pd.DataFrame, names, days) -> dict:
    """Addendum 2: the raw closes of the new companies of the names' listed spin-offs on their ex-dates
    (the session on or after each, among `days`), {(new symbol, day): close}. One request per ex-date,
    with asof = that day, so a symbol is read as it was listed then."""
    days, names = pd.DatetimeIndex(days), set(names)
    want: dict = {}
    for sym, new, ex in zip(spin["symbol"], spin["new_symbol"], spin["ex_date"]):
        d = _on_day(days, ex) if len(days) else None
        if sym in names and d is not None and isinstance(new, str) and new:
            want.setdefault(d, set()).add(new)
    out: dict = {}
    for d, syms in sorted(want.items()):
        b = client.bars(sorted(syms), d, d, adjustment="raw", asof=d)
        for s, t, c in zip(b["symbol"], b["date"], b["close"]):
            if pd.Timestamp(t) == d and np.isfinite(c):
                out[(s, d)] = float(c)
    return out


def check_span(client: AL.Client, frame: pd.DataFrame, asof: pd.Timestamp) -> tuple[pd.DataFrame, dict, int]:
    """Flags for the returns in `frame` (days x names): split-adjusted and raw bars of its names over its
    days, and their corporate actions with process dates from HISTORY_DAYS before the first day to
    AHEAD_DAYS after the last, plus those of the old symbols of renames into them; then the raw closes
    of the new companies of their listed spin-offs on the ex-dates (Addendum 2)."""
    names = list(frame.columns)
    lo, hi = frame.index.min(), frame.index.max()
    start = lo - pd.Timedelta(days=LEAD_DAYS)
    days = S.nyse_days(start, hi)
    split = client.bars(names, start, hi, adjustment="split", asof=asof)
    raw = client.bars(names, start, hi, adjustment="raw", asof=asof)
    r_split = AL.close_returns(split, days).reindex(index=frame.index, columns=names)
    prev = previous_close(raw, days).reindex(index=frame.index, columns=names)
    a_lo, a_hi = lo - pd.Timedelta(days=HISTORY_DAYS), hi + pd.Timedelta(days=AHEAD_DAYS)
    recs = client.action_records(names, a_lo, a_hi)
    ren = records_frames(recs)["renames"]
    olds = sorted(set(ren.loc[ren["new"].isin(names) & (ren["old"] != ren["new"]), "old"]) - set(names))
    if olds:
        recs = recs + client.action_records(olds, a_lo, a_hi)
    fr = records_frames(recs)
    flags, info = check(frame, r_split, prev, fr, new_close=new_closes(client, fr["spinoffs"], names, frame.index))
    return flags, info, len(recs)


def run(client: AL.Client, folder: Path, now: datetime | None = None, log=print) -> dict:
    """Check every stored day of the client's feed after 2026-11-12, and the joiners' history before
    2026-11-13 after the listing cut (Addendum 1), as two spans: download split-adjusted and raw bars and
    corporate actions, flag, save the flags. Returns the log entry (no keys, no values)."""
    now = now or datetime.now(timezone.utc)
    folder = Path(folder)
    store, listing = AL.listing_cut(AL.load_returns(folder, client.feed))
    after = store.loc[CHECK_FROM:].dropna(how="all").dropna(how="all", axis=1) if len(store) else store
    joiners = AL.joiners_in(store)
    hist = store.loc[:AL.FROZEN_END, joiners].dropna(how="all") if joiners else pd.DataFrame()
    if after.empty and hist.empty:
        return {"status": "skipped", "reason": NOTHING}
    asof = pd.Timestamp(now.astimezone(AL.ET).date())
    parts, infos, n_recs = [], [], 0
    entry: dict = {"status": "checked", "addendum": ADDENDUM, "feed": client.feed, "listing": listing,
                   "window": None, "checked_through": str(AL.FROZEN_END.date()), "joiners_window": None,
                   "joiners": None}
    if not after.empty:
        f, i, n = check_span(client, after, asof)
        parts.append(f)
        infos.append(i)
        n_recs += n
        lo, hi = after.index.min(), after.index.max()
        entry.update(window=[str(lo.date()), str(hi.date())], checked_through=str(hi.date()))
    if not hist.empty:
        f, i, n = check_span(client, hist, asof)
        parts.append(f)
        infos.append(i)
        n_recs += n
        entry["joiners_window"] = [str(hist.index.min().date()), str(hist.index.max().date())]
        entry["joiners"] = {t: [str(hist[t].first_valid_index().date()), str(hist[t].last_valid_index().date())]
                            for t in joiners if hist[t].notna().any()}
    flags = pd.concat(parts, ignore_index=True) if len(parts) else pd.DataFrame(columns=FLAG_COLS)
    flags = flags.sort_values(["date", "ticker"]).reset_index(drop=True)
    nc, dropped = Counter(), Counter()
    for i in infos:
        nc.update(i["not_checked"])
        dropped.update(i["records_dropped"])
    info = {"names": len(set(after.columns) | set(joiners)), "name_days": sum(i["name_days"] for i in infos),
            "dividend_days": sum(i["dividend_days"] for i in infos),
            "spinoff_days": sum(i["spinoff_days"] for i in infos), "not_checked": dict(nc),
            "records_dropped": dict(dropped)}
    save_flags(folder, client.feed, flags)
    lines = describe(flags)
    before = set(read_log(folder).get("flagged_days") or [])
    by_kind = flags["kind"].value_counts().to_dict()
    span = " and ".join(x for x in (
        f"{entry['window'][0]}..{entry['window'][1]}" if entry["window"] else "",
        f"the joiners' history {entry['joiners_window'][0]}..{entry['joiners_window'][1]}" if entry["joiners_window"] else "")
        if x)
    log(f"  adjustment check: {info['name_days']} name-days ({span}), {len(flags)} flagged"
        + (f" ({', '.join(f'{v} {k}' for k, v in by_kind.items())})" if len(flags) else ""))
    entry.update({"calls": client.calls, "records": n_recs, **info, "flags": len(flags), "by_kind": by_kind,
                  "replaced": int((flags["handling"] == REPLACED).sum()),
                  "set_missing": int((flags["handling"] == SET_MISSING).sum()),
                  "flagged_days": lines, "new_since_last": sorted(set(lines) - before),
                  "cleared_since_last": sorted(before - set(lines))})
    return entry


def refresh(folder: Path, env=None, reg=AL.user_env, session=None, now=None, log=print, kf=None) -> dict:
    """The weekly check step: runs only when the feed setting is valid, both keys are set and the
    overlap test passed for that feed (as the download); otherwise records why not. A failure keeps the
    previous check's result for the build."""
    entry = {"rule_id": RULE_ID, "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    try:
        feed, _ = AL.feed_setting(env, reg)
    except ValueError as exc:
        feed, bad = None, str(exc)
    entry["feed"] = feed
    keys = AL.load_keys(env, reg, kf)
    if feed is None:
        entry.update(status="skipped", reason=f"not run: {bad}")
    elif keys is None:
        entry.update(status="skipped", reason=AL.NO_KEYS.replace("not refreshed", "not run"))
    else:
        ok, why = AL.switch_allowed(AL.load_result(folder, feed), feed)
        if not ok:
            entry.update(status="skipped", reason=why.replace("not refreshed", "not run"))
        else:
            try:
                entry.update(run(AL.Client(keys, feed, session=session), folder, now=now, log=log))
            except Exception as exc:
                entry.update(status="failed", error=AL.scrub(f"{type(exc).__name__}: {exc}", keys)[:300])
    write_log(folder, entry)
    if entry["status"] != "checked":
        log(f"  adjustment check: {entry['status']} ({entry.get('reason') or entry.get('error')})")
    return entry


__all__ = ["RULE_ID", "ADDENDUM", "TOL", "SPIN_MIN", "SPIN_TOL", "REGULAR_DAYS", "AHEAD_DAYS", "HISTORY_DAYS",
           "LEAD_DAYS", "CHECK_FROM", "LOG_KEY", "LARGER", "UNLISTED", "SMALLER", "SPIN_UNAPPLIED", "SPIN_OFF_TERMS",
           "SPIN_NO_VALUE", "REPLACED", "SET_MISSING", "FLAG_COLS", "flags_file", "records_frames", "clean_dividends",
           "previous_close", "spin_value", "check", "describe", "covered_joiners", "apply", "save_flags", "load_flags",
           "read_log", "write_log", "new_closes", "check_span", "run", "refresh"]
