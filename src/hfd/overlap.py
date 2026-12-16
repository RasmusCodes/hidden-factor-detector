"""The Alpaca overlap test of docs/alpaca_overlap_rule.md (rule alpaca-overlap-v1), as pure functions on
return frames. scripts/alpaca_overlap_test.py downloads the data and calls evaluate() and back_history().
The constants below are the rule's thresholds; they are not changed after the numbers are seen.

Return frames are wide (dates x tickers) on NYSE days. Yahoo frames are in the frozen definitions
(stocks: simple returns; SPY, IWF, IWD: log returns). Alpaca frames are simple close-to-close returns
from the raw, split-adjusted and all-adjusted downloads; evaluate() converts the ETFs' all-adjusted
returns to log returns before comparing.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import sources as S

RULE_ID = "alpaca-overlap-v1"
WINDOW = (pd.Timestamp("2026-01-02"), pd.Timestamp("2026-11-12"))
DOWNLOAD_FROM = pd.Timestamp("2025-12-01")
ASOF = "2026-11-12"
ETFS = ("SPY", "IWF", "IWD")
ACTION_TOL = 1e-4                  # 1 bp: an adjustment larger than this marks a corporate-action day
LARGE = 0.05                       # a distribution above 5% is large (excluded from the tests)
NAMED_LARGE = (("FDX", "2026-06-01"), ("HON", "2026-06-29"), ("CTVA", "2026-10-01"))
MIN_DAYS = 100                     # compared ordinary days for a name to be tested
S1_MEDIAN, S2_TOL, S2_SHARE, S3_CORR, S4_TOL, S5_SUM = 1e-4, 10e-4, 0.98, 0.999, 10e-4, 50e-4
P1_COVER, P2_SHARE = 0.99, 0.98
P4_MEDIAN, P4_TOL, P4_SHARE = 0.5e-4, 10e-4, 0.99
P5_MEDIAN, P5_TOL, P5_SHARE = 5e-4, 25e-4, 0.95
B1_SPAN = (pd.Timestamp("2016-01-04"), pd.Timestamp("2025-12-31"))
B1_FROM = pd.Timestamp("2015-12-31")
B1_MAX = 0.0025                    # 0.25 percentage points a year
B1_MIN_DAYS = 250                  # compared days for a stock to enter B1 (implementation detail, fixed with the code)
# a day that is both a split day and a distribution day: large wins, then split, then small
PRECEDENCE = ("large", "split", "small", "ordinary")


def classify(raw: pd.DataFrame, split: pd.DataFrame, all_: pd.DataFrame,
             named_large=NAMED_LARGE) -> pd.DataFrame:
    """Day classes from Alpaca's three downloads (same index and columns): 'split', 'large', 'small',
    'ordinary', or NaN where one of the three returns is missing."""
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


def evaluate(yahoo: pd.DataFrame, raw: pd.DataFrame, split: pd.DataFrame, all_: pd.DataFrame, universe) -> dict:
    """The per-name tests S1-S5 and the switch conditions P1-P5. Returns a JSON-ready dict."""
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
        rec = {"ordinary_days": len(o), "split_days": len(s_), "small_days": len(sm), "has_alpaca": bool(has_alpaca[c])}
        if not rec["has_alpaca"]:
            rec["tested"] = False
        elif len(o) < MIN_DAYS:
            rec["tested"] = False
            short.append(c)
        else:
            m = (k == "ordinary") & dc.notna()
            corr = float(np.corrcoef(A.loc[m, c], Y.loc[m, c])[0, 1]) if m.sum() > 2 else float("nan")
            s1, s2 = float(o.abs().median()), float((o.abs() <= S2_TOL).mean())
            s4 = float(s_.abs().max()) if len(s_) else 0.0
            s5 = float(abs(o.sum() + sm.sum()))
            tests = {"S1": s1 <= S1_MEDIAN, "S2": s2 >= S2_SHARE, "S3": bool(np.isfinite(corr) and corr >= S3_CORR),
                     "S4": s4 <= S4_TOL, "S5": s5 <= S5_SUM}
            rec.update(tested=True, s1_median_bp=_bp(s1), s2_share_within_10bp=round(s2, 5),
                       s3_corr=round(corr, 6) if np.isfinite(corr) else None, s4_max_split_bp=_bp(s4),
                       s5_abs_sum_bp=_bp(s5), passed=all(tests.values()), failed=[t for t, v in tests.items() if not v])
            if not rec["passed"]:
                failures.append({"name": c, "failed": rec["failed"], "s1_median_bp": rec["s1_median_bp"],
                                 "s2_share_within_10bp": rec["s2_share_within_10bp"], "s3_corr": rec["s3_corr"],
                                 "s4_max_split_bp": rec["s4_max_split_bp"], "s5_abs_sum_bp": rec["s5_abs_sum_bp"]})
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
    p4_share = float((pooled_o <= P4_TOL).mean()) if len(pooled_o) else 0.0
    p5_med = float(pooled_s.median()) if len(pooled_s) else 0.0
    p5_share = float((pooled_s <= P5_TOL).mean()) if len(pooled_s) else 1.0
    etf_ok = {c: bool(names.get(c, {}).get("tested") and names[c]["passed"]) for c in ETFS}
    cond = {
        "P1": {"value": round(cover, 5), "threshold": f">= {P1_COVER}", "pass": cover >= P1_COVER,
               "missing": [c for c in universe if not names[c]["has_alpaca"]]},
        "P2": {"value": round(p2, 5), "threshold": f">= {P2_SHARE}", "pass": bool(tested) and p2 >= P2_SHARE,
               "tested": len(tested), "passed": len(passed)},
        "P3": {"value": etf_ok, "threshold": "each of SPY, IWF, IWD tested and passing", "pass": all(etf_ok.values())},
        "P4": {"value": {"median_bp": _bp(p4_med), "share_within_10bp": round(p4_share, 5), "days": int(len(pooled_o))},
               "threshold": "median <= 0.5 bp and >= 99% within 10 bp",
               "pass": bool(len(pooled_o)) and p4_med <= P4_MEDIAN and p4_share >= P4_SHARE},
        "P5": {"value": {"median_bp": _bp(p5_med), "share_within_25bp": round(p5_share, 5), "days": int(len(pooled_s))},
               "threshold": "median <= 5 bp and >= 95% within 25 bp", "pass": p5_med <= P5_MEDIAN and p5_share >= P5_SHARE},
    }
    return {"rule_id": RULE_ID, "window": [str(lo.date()), str(hi.date())], "universe": len(universe),
            "passed": all(v["pass"] for v in cond.values()), "conditions": cond, "failures": failures,
            "too_short": short, "large_distributions": large, "names": names,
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


__all__ = ["classify", "compared", "evaluate", "back_history", "RULE_ID", "WINDOW", "DOWNLOAD_FROM", "ASOF", "ETFS",
           "B1_FROM", "B1_SPAN"]
