"""Find the spin-off days of the frozen Yahoo panel (docs/spinoff_days.md, rule spinoff-days-v1 with
Amendment 1).

    python -u scripts/find_spinoff_days.py [--reuse]   # needs the Alpaca keys (README, "Alpaca keys")

Downloads Alpaca daily bars of the configured feed (HFD_ALPACA_FEED) for the frozen panel's names that a
local series uses, as of 2026-11-12: adjustment=split (with opens) and adjustment=all, from 2015-12-31 to
2026-11-12. The bars are kept in data/raw/local/alpaca/history_<feed>/ (local only; --reuse reads them
instead of downloading again). Applies the v1 screen (hfd.spinoffs.detect), asks Alpaca's
corporate-actions endpoint for every name's spin-offs and dividends, applies Amendment 1
(hfd.spinoffs.select), and checks every listed spin-off and special dividend against the listed terms:
the parent's and the new company's closes on the ex-date (raw bars) give the day's holding return.

Writes, locally only: Alpaca's all-adjusted returns on the replaced days (spinoff_returns_<feed>.parquet,
read by the build), every flagged day with its numbers (spinoff_candidates_<feed>.csv) and every listed
event with its check (spinoff_events_<feed>.csv). Prints the replaced days as (date, ticker, reason) rows
for hfd.spinoffs.DAYS, the only part that is committed.

Exit code: 0 done, 1 download failed, 3 keys not set, 4 invalid HFD_ALPACA_FEED.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hfd import alpaca as AL                 # noqa: E402
from hfd import factors as fl                # noqa: E402
from hfd import frozen                       # noqa: E402
from hfd import sources as S                 # noqa: E402
from hfd import spinoffs as SP               # noqa: E402
from hfd.build import LOCAL_SAMPLE_NAMES     # noqa: E402
from hfd.paths import ALPACA_DIR, DATA, VINTAGES  # noqa: E402

VINTAGE_GICS = VINTAGES / "research-2026-11-28" / "gics.csv"
CURRENT_GICS = DATA / "processed" / "gics.csv"


def say(msg: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def universe(tr: pd.DataFrame, sec: pd.DataFrame) -> list[str]:
    """The frozen panel's names that a local series uses, with Yahoo returns in the rule's window."""
    names = sec.loc[sec["is_current_member"] == True, "sid"].tolist()       # noqa: E712
    for p in (VINTAGE_GICS, CURRENT_GICS):
        if p.exists():
            names += pd.read_csv(p, index_col=0).index.astype(str).tolist()
    names += fl.AI_INFRA_NAMES + fl.POWER_NAMES + LOCAL_SAMPLE_NAMES
    lo, hi = SP.WINDOW
    win = tr.loc[lo:hi]
    return [c for c in dict.fromkeys(names) if c in win.columns and win[c].notna().any()]


def history(client, stocks, feed: str, reuse: bool) -> tuple[pd.DataFrame, pd.DataFrame]:
    folder = ALPACA_DIR / f"history_{feed}"
    fs, fa = folder / "bars_split.parquet", folder / "bars_all.parquet"
    if reuse and fs.exists() and fa.exists():
        say(f"reusing the bars in {folder}")
        return pd.read_parquet(fs), pd.read_parquet(fa)
    lo, hi = SP.DOWNLOAD_FROM, SP.WINDOW[1]
    split = client.bars(stocks, lo, hi, adjustment="split", asof=SP.ASOF, with_open=True)
    say(f"  split: {len(split)} bars for {split['symbol'].nunique()} of {len(stocks)} names ({client.calls} calls)")
    all_ = client.bars(stocks, lo, hi, adjustment="all", asof=SP.ASOF)
    say(f"  all: {len(all_)} bars for {all_['symbol'].nunique()} of {len(stocks)} names ({client.calls} calls)")
    folder.mkdir(parents=True, exist_ok=True)
    split.to_parquet(fs)
    all_.to_parquet(fa)
    return split, all_


def actions(client, names) -> pd.DataFrame | None:
    """Spin-offs and cash dividends that Alpaca lists for the names over the window; None when the
    endpoint fails (then no day can be confirmed and none is replaced)."""
    lo, hi = SP.WINDOW[0] - pd.Timedelta(days=7), SP.WINDOW[1] + pd.Timedelta(days=7)
    try:
        return client.corporate_actions(names, lo, hi)
    except AL.AlpacaError as exc:
        say(f"  corporate actions unavailable ({exc}); no day is replaced")
        return None


def check_events(client, acts: pd.DataFrame, tr: pd.DataFrame, P: pd.DataFrame, A: pd.DataFrame) -> pd.DataFrame:
    """Every listed spin-off and special cash dividend of a panel name inside the window: Yahoo's,
    Alpaca's split-adjusted and all-adjusted returns, and the holding return from the listed terms
    (raw closes as of the ex-date: the parent's previous and ex-date close, each new company's ex-date
    close times its share ratio, plus the cash paid that day, each distinct amount once)."""
    lo, hi = SP.WINDOW
    ev = acts[(acts["type"].str.startswith("spin") | (acts["type"].str.startswith("cash") & (acts["special"] == True)))  # noqa: E712
              & acts["symbol"].isin(tr.columns) & acts["ex_date"].between(lo, hi)]
    cash_all = acts[acts["type"].str.startswith("cash")]
    rows = []
    for (t, d), g in ev.groupby(["symbol", "ex_date"]):
        spins = g[g["type"].str.startswith("spin")]
        cash = cash_all[(cash_all["symbol"] == t) & (cash_all["ex_date"] == d)].drop_duplicates("rate")
        syms = [t] + [s for s in spins["new_symbol"] if s]
        bars = client.bars(syms, d - pd.Timedelta(days=7), d, adjustment="raw", asof=d.date().isoformat())
        px = bars.pivot_table(index="date", columns="symbol", values="close") if len(bars) else pd.DataFrame()
        prev = px[t].loc[:d - pd.Timedelta(days=1)].dropna() if t in px else pd.Series(dtype=float)
        value, missing = float(pd.to_numeric(cash["rate"], errors="coerce").fillna(0).sum()), []
        for _, s in spins.iterrows():
            src = float(s["source_rate"]) if pd.notna(s["source_rate"]) and float(s["source_rate"]) > 0 else 1.0
            if s["new_symbol"] in px and d in px.index and np.isfinite(px.at[d, s["new_symbol"]]):
                value += float(s["rate"]) / src * px.at[d, s["new_symbol"]]
            else:
                missing.append(str(s["new_symbol"]))
        ok = len(prev) and t in px and d in px.index and np.isfinite(px.at[d, t]) and not missing
        get = lambda f: f.at[d, t] if (t in f.columns and d in f.index) else np.nan    # noqa: E731
        y, p, a = get(tr), get(P), get(A)
        rows.append({"date": d, "ticker": t, "action": ", ".join(f"spin-off of {s}" for s in spins["new_symbol"] if s)
                     or "special cash dividend", "yahoo": y, "split": p, "alpaca": a,
                     "listed_return": SP.holding_return(prev.iloc[-1], px.at[d, t], value) if ok else np.nan,
                     "distributed_share": value / prev.iloc[-1] if ok else np.nan,
                     "unadjusted": bool(np.isfinite(y) and np.isfinite(p) and abs(y - p) <= SP.BOOKING_TOL),
                     "not_priced": ", ".join(missing) or ("" if ok else "parent")})
    cols = ["date", "ticker", "action", "yahoo", "split", "alpaca", "listed_return", "distributed_share", "unadjusted",
            "not_priced"]
    return pd.DataFrame(rows, columns=cols).sort_values(["date", "ticker"]).reset_index(drop=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reuse", action="store_true", help="read the stored bars instead of downloading them again")
    a = ap.parse_args()
    try:
        feed, where = AL.feed_setting()
    except ValueError as exc:
        say(f"{exc}; nothing downloaded")
        return 4
    keys = AL.load_keys()
    if keys is None:
        say(f"Alpaca keys not set: {AL.key_status()} (README, 'Alpaca keys'); nothing downloaded")
        return 3
    say(f"rule {SP.RULE_ID}, {SP.AMENDMENT}; feed {feed} ({where}); keys found: {AL.key_status()}")
    tr, sec, _ = frozen.load()
    stocks = universe(tr, sec)
    say(f"universe: {len(stocks)} stocks; window {SP.WINDOW[0].date()} .. {SP.WINDOW[1].date()}")
    client = AL.Client(keys, feed)
    try:
        split, all_ = history(client, stocks, feed, a.reuse)
        days = S.nyse_days(SP.DOWNLOAD_FROM, SP.WINDOW[1])
        P, A = SP.one_day_returns(split, days), SP.one_day_returns(all_, days)
        cand = SP.detect(tr, P, A, SP.open_to_close(split, days))
        acts = actions(client, stocks)
        events = check_events(client, acts, tr, P, A) if acts is not None else None
    except AL.AlpacaError as exc:
        say(f"Alpaca download failed: {AL.scrub(str(exc), keys)}; nothing written")
        return 1
    cand["reason"] = SP.reasons(cand, acts) if len(cand) else []
    cand["replace_v1"] = cand["replace"]
    cand["replace"] = SP.select(cand, acts) if len(cand) else []
    rep = cand[cand["replace"]]
    SP.save_values(ALPACA_DIR, feed, rep)
    cand.to_csv(ALPACA_DIR / f"spinoff_candidates_{feed}.csv", index=False, lineterminator="\n")
    if events is not None:
        events.to_csv(ALPACA_DIR / f"spinoff_events_{feed}.csv", index=False, lineterminator="\n")

    lo, hi = SP.WINDOW
    Yw = tr.reindex(index=A.index, columns=A.columns).loc[lo:hi]
    both = int((Yw.notna() & A.loc[lo:hi].notna()).sum().sum())
    first = split.groupby("symbol")["date"].min()
    say(f"compared name-days: {both:,}; first Alpaca bar: median {first.median().date()}, earliest {first.min().date()}; "
        f"names without bars: {sorted(set(stocks) - set(first.index)) or 'none'}")
    v1 = cand[cand["replace_v1"]]
    say(f"v1 screen: {len(v1)} days (distribution of {SP.MIN_DIST:.0%} or more in Alpaca's adjustment and a gap of "
        f"{SP.MIN_GAP:.0%} or more); replaced under Amendment 1: {len(rep)}")
    no_action = v1[~v1["reason"].str.startswith(("spin-off", "special"))]
    other_booking = v1[v1["reason"].str.startswith(("spin-off", "special")) & ~v1["replace"]]
    say(f"  v1 days without a listed spin-off or special dividend (distribution only in Alpaca's adjustment): "
        f"{len(no_action)}: " + ", ".join(f"{r.ticker} {r.date.date()}" for r in no_action.itertuples()))
    say(f"  v1 days with a listed action that Yahoo did not leave unadjusted: {len(other_booking)}: "
        + ", ".join(f"{r.ticker} {r.date.date()} ({r.booking})" for r in other_booking.itertuples()))
    gap_only = cand[(cand["gap"].abs() >= SP.MIN_GAP) & (cand["distribution"] < SP.MIN_DIST)]
    say(f"days with a gap of {SP.MIN_GAP:.0%} or more but no such distribution (not replaced): {len(gap_only)}; "
        f"by year: {gap_only['date'].dt.year.value_counts().sort_index().to_dict()}")
    if events is not None:
        covered = events[events["split"].notna()]
        material = covered[covered["unadjusted"] & (covered["distributed_share"] >= SP.MIN_DIST)]
        say(f"listed spin-offs and special dividends in the window: {len(events)}, with Alpaca returns: {len(covered)}; "
            f"booked by Yahoo as the unadjusted move with a distribution of {SP.MIN_DIST:.0%} or more: "
            + ", ".join(f"{r.ticker} {r.date.date()} ({'replaced' if ((rep['ticker'] == r.ticker) & (rep['date'] == r.date)).any() else 'not replaced'})"
                        for r in material.itertuples()))
        say("  without Alpaca returns: " + (", ".join(f"{r.ticker} {r.date.date()}" for r in events[events['split'].isna()].itertuples()) or "none"))
    print("\nDAYS = (")
    for _, r in rep.iterrows():
        print(f'    ("{r["date"].date()}", "{r["ticker"]}", "{r["reason"]}"),')
    print(")")
    return 0


if __name__ == "__main__":
    sys.exit(main())
