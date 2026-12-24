"""The Alpaca overlap test of docs/alpaca_overlap_rule.md, as pure functions on return frames.
scripts/alpaca_overlap_test.py downloads the data and calls evaluate() and back_history().

The rule has one set of thresholds per data feed (Amendment 1): `sip` (the consolidated tape, a full
Alpaca account) keeps rule alpaca-overlap-v1 unchanged; `iex` (the IEX exchange alone, all a paper-only
account is entitled to) is rule alpaca-overlap-iex-v1. The constants below are the rule's thresholds;
they are not changed after the numbers are seen.

Return frames are wide (dates x tickers) on NYSE days. Yahoo frames are in the frozen definitions
(stocks: simple returns; SPY, IWF, IWD: log returns). Alpaca frames are simple close-to-close returns
from the raw, split-adjusted and all-adjusted downloads; evaluate() converts the ETFs' all-adjusted
returns to log returns before comparing.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import factors as fl
from . import sources as S

FEEDS = ("iex", "sip")
RULE_IDS = {"sip": "alpaca-overlap-v1", "iex": "alpaca-overlap-iex-v1"}
WINDOW = (pd.Timestamp("2026-01-02"), pd.Timestamp("2026-11-12"))
DOWNLOAD_FROM = pd.Timestamp("2025-12-01")
ASOF = "2026-11-12"
ETFS = ("SPY", "IWF", "IWD")
ACTION_TOL = 1e-4                  # 1 bp: an adjustment larger than this marks a corporate-action day
LARGE = 0.05                       # a distribution above 5% is large (excluded from the tests)
NAMED_LARGE = (("FDX", "2026-06-01"), ("HON", "2026-06-29"), ("CTVA", "2026-10-01"))
MIN_FACTOR_NAMES = 3               # a basket or sector needs returns of 3 names on a day (as in the build)
# Thresholds per feed (returns as decimals: 1e-4 = 1 bp). None = the test does not exist under that feed.
THRESHOLDS = {
    "sip": {                       # alpaca-overlap-v1, as committed in 666791f
        "tested_by": "compared ordinary days", "min_days": 100, "min_compared": None,
        "s1_median": 1e-4, "s2_tol": 10e-4, "s2_share": 0.98, "s3_corr": 0.999, "etf_s3_corr": None,
        "s4_tol": 10e-4, "s5_sum": 50e-4, "s6_cover": None,
        "p1_cover": 0.99, "p2_share": 0.98, "spread_corr": None,
        "p4_median": 0.5e-4, "p4_tol": 10e-4, "p4_share": 0.99,
        "p5_median": 5e-4, "p5_tol": 25e-4, "p5_share": 0.95,
        "p6_corr": None,
    },
    "iex": {                       # alpaca-overlap-iex-v1 (Amendment 1)
        "tested_by": "Yahoo returns in the window", "min_days": 100, "min_compared": 20,
        "s1_median": 25e-4, "s2_tol": 50e-4, "s2_share": 0.90, "s3_corr": 0.98, "etf_s3_corr": 0.997,
        "s4_tol": 100e-4, "s5_sum": 100e-4, "s6_cover": 0.98,
        "p1_cover": 0.99, "p2_share": 0.95, "spread_corr": 0.995,
        "p4_median": 8e-4, "p4_tol": 50e-4, "p4_share": 0.95,
        "p5_median": 10e-4, "p5_tol": 50e-4, "p5_share": 0.90,
        "p6_corr": 0.995,
    },
}
B1_SPAN = (pd.Timestamp("2016-01-04"), pd.Timestamp("2025-12-31"))
B1_FROM = pd.Timestamp("2015-12-31")
B1_MAX = 0.0025                    # 0.25 percentage points a year (both feeds)
B1_MIN_DAYS = 250                  # compared days for a stock to enter B1 (implementation detail, fixed with the code)
# a day that is both a split day and a distribution day: large wins, then split, then small
PRECEDENCE = ("large", "split", "small", "ordinary")


def check_feed(feed: str) -> str:
    if feed not in FEEDS:
        raise ValueError(f"unknown Alpaca feed {feed!r}: it must be one of {', '.join(FEEDS)}")
    return feed


def classify(raw: pd.DataFrame, split: pd.DataFrame, all_: pd.DataFrame,
             named_large=NAMED_LARGE) -> pd.DataFrame:
    """Day classes from Alpaca's three downloads (same index and columns): 'split', 'large', 'small',
    'ordinary', or NaN where one of the three returns is missing. The three downloads share the same
    closes of one feed, so the classes do not depend on the feed."""
    have = raw.notna() & split.notna() & all_.notna()
    is_split = (split - raw).abs() > ACTION_TOL
    dist = (all_ - split).abs()
    large = dist > LARGE
    for name, day in named_large:
        d = pd.Timestamp(day)
        if name in large.columns and d in large.index:
            large.loc[d, name] = True
    small = dist > ACTION_TOL
    out = pd.DataFrame("ordinary", index=all_.index, columns=all_.columns, dtype=object)
    out = out.mask(small, "small").mask(is_split, "split").mask(large, "large")
    return out.where(have)


def _days(lo: pd.Timestamp, hi: pd.Timestamp) -> pd.DatetimeIndex:
    return S.nyse_days(lo - pd.Timedelta(days=10), hi)


def compared(y: pd.DataFrame, a: pd.DataFrame, lo: pd.Timestamp, hi: pd.Timestamp) -> pd.DataFrame:
    """True where both sources have a return on the day and on the previous NYSE day, inside [lo, hi]."""
    ok = y.notna() & y.shift(1).notna() & a.notna() & a.shift(1).notna()
    inside = (ok.index >= lo) & (ok.index <= hi)
    return ok & pd.DataFrame(np.repeat(inside[:, None], ok.shape[1], axis=1), index=ok.index, columns=ok.columns)


def _bp(x) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x) * 1e4, 4)


def _corr(a: pd.Series, b: pd.Series) -> float:
    m = a.notna() & b.notna()
    return float(np.corrcoef(a[m], b[m])[0, 1]) if m.sum() > 2 else float("nan")


def factor_groups(sec: pd.DataFrame, names) -> dict[str, list[str]]:
    """P6's factors as the build defines them, from the labels of 2026-11-12: one per GICS sector, plus
    SEMIS (the GICS sub-industries in hfd.factors.SEMIS_GICS), AI_INFRA and POWER; members restricted
    to `names`. `sec` is the frozen securities table (columns sid, gics_sector, gics_sub_industry,
    is_current_member)."""
    have = set(names)
    cur = sec[sec["is_current_member"] == True]                     # noqa: E712
    groups = {f"G:{s_}": [x for x in g["sid"] if x in have]
              for s_, g in cur[cur["gics_sector"].notna()].groupby("gics_sector")}
    groups["SEMIS"] = [x for x in cur.loc[cur["gics_sub_industry"].isin(fl.SEMIS_GICS), "sid"] if x in have]
    groups["AI_INFRA"] = [x for x in fl.AI_INFRA_NAMES if x in have]
    groups["POWER"] = [x for x in fl.POWER_NAMES if x in have]
    return groups


def group_factor(R: pd.DataFrame, members, spy: pd.Series) -> pd.Series:
    """Equal-weighted mean of the members' simple returns (on days with at least MIN_FACTOR_NAMES of
    them) minus SPY's log return: the build's definition of a basket or GICS sector factor when the
    overlap test ran. Kept as run; the build has subtracted SPY's simple return since the correction
    of 2026-12-24 (hfd.build.group_factor), and P6 still holds under that definition
    (docs/alpaca_overlap_result_iex.md)."""
    cols = [m for m in members if m in R.columns]
    b = R[cols].mean(axis=1, skipna=True).where(R[cols].notna().sum(axis=1) >= MIN_FACTOR_NAMES)
    return b - spy


def evaluate(yahoo: pd.DataFrame, raw: pd.DataFrame, split: pd.DataFrame, all_: pd.DataFrame, universe, *,
             feed: str, groups: dict[str, list[str]] | None = None) -> dict:
    """The per-name tests and the switch conditions of `feed`'s rule (sip: S1-S5, P1-P5; iex: S1-S6,
    P1-P6). `groups` (factor name -> member tickers, see factor_groups) is required for iex (P6).
    Returns a JSON-ready dict."""
    th = THRESHOLDS[check_feed(feed)]
    if th["p6_corr"] is not None and not groups:
        raise ValueError("the IEX rule's P6 needs the factor groups (overlap.factor_groups)")
    lo, hi = WINDOW
    universe = list(dict.fromkeys(universe))
    days = _days(lo, hi)
    Y, R, P, A = (f.reindex(index=days, columns=universe) for f in (yahoo, raw, split, all_))
    cls = classify(R, P, A)
    A = A.copy()
    for c in ETFS:
        if c in A.columns:
            A[c] = np.log1p(A[c])
    ok = compared(Y, A, lo, hi)
    d = (A - Y).where(ok)
    win = (days >= lo) & (days <= hi)
    has_alpaca = A.loc[win].notna().any()
    names, failures, short = {}, [], []
    for c in universe:
        k, dc = cls[c], d[c]
        o, s_, sm = dc[(k == "ordinary") & dc.notna()], dc[(k == "split") & dc.notna()], dc[(k == "small") & dc.notna()]
        y_days = Y.loc[win, c].notna()
        rec = {"ordinary_days": len(o), "split_days": len(s_), "small_days": len(sm), "yahoo_days": int(y_days.sum()),
               "has_alpaca": bool(has_alpaca[c])}
        size = rec["yahoo_days"] if th["tested_by"] == "Yahoo returns in the window" else len(o)
        if not rec["has_alpaca"]:
            rec["tested"] = False
        elif size < th["min_days"]:
            rec["tested"] = False
            short.append(c)
        else:
            m = (k == "ordinary") & dc.notna()
            corr = _corr(A.loc[m, c], Y.loc[m, c])
            s1 = float(o.abs().median()) if len(o) else float("nan")
            s2 = float((o.abs() <= th["s2_tol"]).mean()) if len(o) else 0.0
            s4 = float(s_.abs().max()) if len(s_) else 0.0
            s5 = float(abs(o.sum() + sm.sum()))
            s3_min = th["etf_s3_corr"] if (c in ETFS and th["etf_s3_corr"] is not None) else th["s3_corr"]
            enough = th["min_compared"] is None or len(o) >= th["min_compared"]
            tests = {"S1": bool(enough and np.isfinite(s1) and s1 <= th["s1_median"]),
                     "S2": bool(enough and s2 >= th["s2_share"]),
                     "S3": bool(enough and np.isfinite(corr) and corr >= s3_min),
                     "S4": s4 <= th["s4_tol"], "S5": s5 <= th["s5_sum"]}
            rec.update(tested=True, s1_median_bp=_bp(s1), s2_share_within_tol=round(s2, 5),
                       s3_corr=round(corr, 6) if np.isfinite(corr) else None, s4_max_split_bp=_bp(s4),
                       s5_abs_sum_bp=_bp(s5))
            if th["s6_cover"] is not None:
                cover = float(A.loc[win, c][y_days].notna().mean()) if y_days.any() else 0.0
                tests["S6"] = cover >= th["s6_cover"]
                rec["s6_day_cover"] = round(cover, 5)
            rec.update(passed=all(tests.values()), failed=[t for t, v in tests.items() if not v])
            if not rec["passed"]:
                failures.append({"name": c, **{kk: rec.get(kk) for kk in (
                    "failed", "s1_median_bp", "s2_share_within_tol", "s3_corr", "s4_max_split_bp", "s5_abs_sum_bp",
                    "s6_day_cover", "ordinary_days", "yahoo_days") if kk in rec}})
        names[c] = rec
    large = []
    for c in universe:
        for day in cls.index[(cls[c] == "large").to_numpy() & win]:
            yv, av = Y.at[day, c], A.at[day, c]
            large.append({"name": c, "date": str(day.date()), "yahoo": None if pd.isna(yv) else round(float(yv), 6),
                          "alpaca": None if pd.isna(av) else round(float(av), 6)})
    stocks = [c for c in universe if c not in ETFS]
    tested = [c for c in stocks if names[c].get("tested")]
    passed = [c for c in tested if names[c]["passed"]]
    pooled_o = d.where(cls == "ordinary").stack().dropna().abs()     # pandas 3: stack() keeps NaN
    pooled_s = d.where(cls == "small").stack().dropna().abs()
    cover = float(has_alpaca.mean()) if universe else 0.0
    p2 = len(passed) / len(tested) if tested else 0.0
    p4_med = float(pooled_o.median()) if len(pooled_o) else float("nan")
    p4_share = float((pooled_o <= th["p4_tol"]).mean()) if len(pooled_o) else 0.0
    p5_med = float(pooled_s.median()) if len(pooled_s) else 0.0
    p5_share = float((pooled_s <= th["p5_tol"]).mean()) if len(pooled_s) else 1.0
    etf_ok = {c: bool(names.get(c, {}).get("tested") and names[c]["passed"]) for c in ETFS}
    p3 = {"value": etf_ok, "threshold": "each of SPY, IWF, IWD tested and passing", "pass": all(etf_ok.values())}
    if th["spread_corr"] is not None:
        both = ok["IWF"] & ok["IWD"] & (cls["IWF"] == "ordinary") & (cls["IWD"] == "ordinary")
        sp = _corr((A["IWF"] - A["IWD"])[both], (Y["IWF"] - Y["IWD"])[both])
        p3.update(spread_corr=round(sp, 6) if np.isfinite(sp) else None,
                  threshold=f"each of SPY, IWF, IWD tested and passing (S3 >= {th['etf_s3_corr']}), and the IWF - IWD "
                            f"spread correlating >= {th['spread_corr']}",
                  **{"pass": p3["pass"] and bool(np.isfinite(sp) and sp >= th["spread_corr"])})
    cond = {
        "P1": {"value": round(cover, 5), "threshold": f">= {th['p1_cover']}", "pass": cover >= th["p1_cover"],
               "missing": [c for c in universe if not names[c]["has_alpaca"]]},
        "P2": {"value": round(p2, 5), "threshold": f">= {th['p2_share']}", "pass": bool(tested) and p2 >= th["p2_share"],
               "tested": len(tested), "passed": len(passed)},
        "P3": p3,
        "P4": {"value": {"median_bp": _bp(p4_med), "share_within_tol": round(p4_share, 5), "tol_bp": _bp(th["p4_tol"]),
                         "days": int(len(pooled_o))},
               "threshold": f"median <= {_bp(th['p4_median'])} bp and >= {th['p4_share']:.0%} within {_bp(th['p4_tol'])} bp",
               "pass": bool(len(pooled_o)) and p4_med <= th["p4_median"] and p4_share >= th["p4_share"]},
        "P5": {"value": {"median_bp": _bp(p5_med), "share_within_tol": round(p5_share, 5), "tol_bp": _bp(th["p5_tol"]),
                         "days": int(len(pooled_s))},
               "threshold": f"median <= {_bp(th['p5_median'])} bp and >= {th['p5_share']:.0%} within {_bp(th['p5_tol'])} bp",
               "pass": p5_med <= th["p5_median"] and p5_share >= th["p5_share"]},
    }
    if th["p6_corr"] is not None:
        # factors from each source over the window, large-distribution days removed from both
        st = [c for c in stocks if c in A.columns]
        drop = cls[st] == "large"
        Ry, Ra = Y[st].mask(drop).loc[win], A[st].mask(drop).loc[win]
        vals = {g: _corr(group_factor(Ra, m, A.loc[win, "SPY"]), group_factor(Ry, m, Y.loc[win, "SPY"]))
                for g, m in groups.items()}
        cond["P6"] = {"value": {g: round(v, 6) if np.isfinite(v) else None for g, v in vals.items()},
                      "threshold": f"every sector and basket factor correlating >= {th['p6_corr']}",
                      "pass": bool(vals) and all(np.isfinite(v) and v >= th["p6_corr"] for v in vals.values()),
                      "failing": sorted(g for g, v in vals.items() if not (np.isfinite(v) and v >= th["p6_corr"]))}
    return {"rule_id": RULE_IDS[feed], "feed": feed, "thresholds": th, "window": [str(lo.date()), str(hi.date())],
            "universe": len(universe), "passed": all(v["pass"] for v in cond.values()), "conditions": cond,
            "failures": failures, "too_short": short, "large_distributions": large, "names": names,
            "day_classes": {k: int((cls.loc[win] == k).sum().sum()) for k in PRECEDENCE}}


def back_history(yahoo: pd.DataFrame, all_: pd.DataFrame, names) -> dict:
    """B1: median absolute difference of annualised total returns, 2016-01-04 to 2025-12-31, on the days
    both sources have a return (and had one the day before). Stocks only (simple returns)."""
    lo, hi = B1_SPAN
    names = [c for c in dict.fromkeys(names) if c not in ETFS]
    days = _days(lo, hi)
    Y, A = yahoo.reindex(index=days, columns=names), all_.reindex(index=days, columns=names)
    ok = compared(Y, A, lo, hi)
    diffs, used = {}, {}
    for c in names:
        m = ok[c]
        n = int(m.sum())
        if n < B1_MIN_DAYS:
            continue
        gy = np.log1p(Y.loc[m, c].clip(lower=-0.9999)).sum()
        ga = np.log1p(A.loc[m, c].clip(lower=-0.9999)).sum()
        diffs[c] = abs(float(np.expm1(ga * 252.0 / n) - np.expm1(gy * 252.0 / n)))
        used[c] = n
    med = float(np.median(list(diffs.values()))) if diffs else float("nan")
    top = sorted(diffs.items(), key=lambda kv: -kv[1])[:10]
    return {"span": [str(lo.date()), str(hi.date())], "stocks": len(diffs), "median_abs_diff_pp": round(med * 100, 4)
            if np.isfinite(med) else None, "threshold_pp": B1_MAX * 100, "pass": bool(np.isfinite(med) and med <= B1_MAX),
            "largest_pp": {k: round(v * 100, 4) for k, v in top}}


__all__ = ["classify", "compared", "evaluate", "back_history", "factor_groups", "group_factor", "check_feed", "FEEDS",
           "RULE_IDS", "THRESHOLDS", "WINDOW", "DOWNLOAD_FROM", "ASOF", "ETFS", "B1_FROM", "B1_SPAN"]
