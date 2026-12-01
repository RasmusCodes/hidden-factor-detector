"""E3 - Can latent factors predict portfolio drawdowns? (pre-registration section Q3)

Stages:
  --stage ar_ind   absorption ratio of the FF49 industries, every trading day (500- and 250-day windows)
  --stage ar_crsp  absorption ratio of CRSP S&P 500 members, every 5th trading day (500-day window)
  --stage eval     month-end predictors, expanding-window out-of-sample forecasts of next-month
                   maximum drawdown, Clark-West tests, drawdown-event AUCs -> results/e3/
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hfd import linalg as la                       # noqa: E402
from hfd import stats as st                        # noqa: E402
from hfd.dynamics import absorption_ratio, standardized_shift  # noqa: E402
from hfd.paths import PROCESSED, SRC               # noqa: E402
from hfd.research import ERAS, load_crsp_daily, results_dir  # noqa: E402

OUT = results_dir("e3")


def stage_ar_ind() -> None:
    ind = pd.read_parquet(PROCESSED / "industries49_daily.parquet")
    for w in (500, 250):
        t0 = time.time()
        ar = absorption_ratio(ind, window=w, halflife=250, frac=0.2, step=1, min_assets=10)
        ar.to_parquet(OUT / f"ar_ind_w{w}.parquet")
        print(f"industries window {w}: {len(ar)} days, {time.time() - t0:.0f}s", flush=True)


def stage_ar_crsp(step: int = 5, window: int = 500) -> None:
    tr, mem = load_crsp_daily()
    vals = tr.values
    rows = []
    t0 = time.time()
    for end in range(window, len(tr) + 1, step):
        r = np.arange(end - window, end)
        blk = vals[r]
        ok = ~np.isnan(blk).any(axis=0) & mem.values[r[0]]
        X = blk[:, ok].astype(np.float64)
        S = la.ewma_cov(X, halflife=250)
        lam = np.clip(la.eigvalsh(S), 0, None)
        n = max(1, int(round(0.2 * X.shape[1])))
        rows.append({"date": tr.index[end - 1], "N": X.shape[1], "n_eig": n,
                     "AR": float(lam[:n].sum() / lam.sum()), "PC1": float(lam[0] / lam.sum())})
        if len(rows) % 200 == 0:
            print(f"{tr.index[end - 1].date()} N={X.shape[1]} {time.time() - t0:.0f}s", flush=True)
            pd.DataFrame(rows).set_index("date").to_parquet(OUT / f"ar_crsp_w{window}.parquet")
    pd.DataFrame(rows).set_index("date").to_parquet(OUT / f"ar_crsp_w{window}.parquet")


# ---------------------------------------------------------------------------------------------

def month_pairs(target: pd.Series, ar: pd.DataFrame, short: int, long: int) -> pd.DataFrame:
    """Rows indexed by target month m: y = loss (-max drawdown) in month m measured from the close
    of month m-1; predictors observed at the close of month m-1."""
    target = target.dropna()
    dar = standardized_shift(ar["AR"], short, long)
    mon = target.index.to_period("M")
    month_end = target.groupby(mon).apply(lambda s: s.index.max())
    loss = target.groupby(mon).apply(lambda s: -st.max_drawdown(s.to_numpy()))
    rv = target.rolling(21, min_periods=21).std(ddof=1) * math.sqrt(252)
    rows = []
    months = list(month_end.index)
    for i in range(1, len(months)):
        m, prev = months[i], months[i - 1]
        d = month_end[prev]
        a = ar.loc[:d].iloc[-1] if len(ar.loc[:d]) else None
        stale = a is None or (d - ar.loc[:d].index[-1]).days > 10
        rows.append({"month": m, "y": float(loss[m]), "RV": float(rv.loc[d]) if d in rv.index else np.nan,
                     "dAR": np.nan if stale else float(dar.loc[:d].iloc[-1]),
                     "AR": np.nan if stale else float(a["AR"]), "PC1": np.nan if stale else float(a["PC1"])})
    return pd.DataFrame(rows).set_index("month")


def ols_fit_predict(Xtr: np.ndarray, ytr: np.ndarray, xnew: np.ndarray) -> float:
    A = np.column_stack([np.ones(len(Xtr)), Xtr])
    b = la.lstsq(A, ytr)
    return float(np.concatenate([[1.0], xnew]) @ b)


def oos_forecasts(df: pd.DataFrame, base: list[str], aug: list[str], first: str) -> pd.DataFrame:
    cols = sorted(set(base) | set(aug))
    d = df.dropna(subset=["y"] + cols)
    first_p = pd.Period(first, "M")
    out = []
    for m in d.index[d.index >= first_p]:
        tr_ = d.loc[d.index < m]
        if len(tr_) < 60:
            continue
        x = d.loc[m]
        fb = ols_fit_predict(tr_[base].to_numpy(), tr_["y"].to_numpy(), x[base].to_numpy(dtype=float)) if base else float(tr_["y"].mean())
        fa = ols_fit_predict(tr_[aug].to_numpy(), tr_["y"].to_numpy(), x[aug].to_numpy(dtype=float))
        thr = float(np.quantile(tr_["y"], 0.9))
        ev_tr = (tr_["y"] > thr).astype(float).to_numpy()
        pb = st.logit_predict(st.logit_fit(tr_[base].to_numpy(), ev_tr), x[base].to_numpy(dtype=float)[None, :])[0] if base else float(ev_tr.mean())
        pa = st.logit_predict(st.logit_fit(tr_[aug].to_numpy(), ev_tr), x[aug].to_numpy(dtype=float)[None, :])[0]
        out.append({"month": m, "y": float(x["y"]), "f_base": fb, "f_aug": fa, "event": float(x["y"] > thr),
                    "p_base": float(pb), "p_aug": float(pa), "n_train": len(tr_)})
    return pd.DataFrame(out).set_index("month")


def evaluate(fc: pd.DataFrame, label: str, boot_reps: int = 2000) -> dict:
    cw = st.clark_west(fc["y"], fc["f_base"], fc["f_aug"], lags=3)
    res = {"label": label, "n": len(fc), "start": str(fc.index.min()), "end": str(fc.index.max()), **cw}
    ev = fc["event"].to_numpy().astype(bool)
    if ev.any() and (~ev).any():
        ab, aa = st.auc(ev, fc["p_base"].to_numpy()), st.auc(ev, fc["p_aug"].to_numpy())
        y_, pb_, pa_ = ev.astype(float), fc["p_base"].to_numpy(), fc["p_aug"].to_numpy()

        def dauc(e, b, a):
            e = e.astype(bool)
            if e.all() or (~e).all():
                return np.nan
            return st.auc(e, a) - st.auc(e, b)
        boot = st.block_bootstrap(dauc, [y_, pb_, pa_], block=12, reps=boot_reps, seed=3)
        boot = boot[~np.isnan(boot)]
        res.update({"auc_base": ab, "auc_aug": aa, "dauc": aa - ab,
                    "dauc_ci_lo": float(np.quantile(boot, 0.025)), "dauc_ci_hi": float(np.quantile(boot, 0.975)),
                    "n_events": int(ev.sum())})
    by_era = {}
    years = np.array([p.year for p in fc.index])
    for era, (a, b) in ERAS.items():
        sel = (years >= a) & (years <= b)
        if sel.sum() >= 24:
            e = st.clark_west(fc["y"][sel], fc["f_base"][sel], fc["f_aug"][sel], lags=3)
            by_era[era] = {"n": int(sel.sum()), "cw_t": e["cw_t"], "p": e["p"], "oos_r2_vs_base": e["oos_r2_vs_base"]}
    res["by_era"] = by_era
    return res


def stage_eval() -> None:
    mkt = pd.read_parquet(PROCESSED / "market_daily.parquet")["MKT_TOTAL"].dropna()
    ind = pd.read_parquet(PROCESSED / "industries49_daily.parquet")
    ew_ind = ind.mean(axis=1, skipna=True)
    bench = pd.read_parquet(SRC["crsp_dir"] / "benchmarks_daily.parquet")["SP500_VW_CRSP"].dropna()
    bench.index = pd.DatetimeIndex(bench.index)
    ar500 = pd.read_parquet(OUT / "ar_ind_w500.parquet")
    ar250 = pd.read_parquet(OUT / "ar_ind_w250.parquet")
    results = {}
    specs = [
        ("H3_primary_ind_dAR", mkt, ar500, 15, 252, ["RV"], ["RV", "dAR"], "1950-01"),
        ("H3s2_ind_AR_level", mkt, ar500, 15, 252, ["RV"], ["RV", "AR"], "1950-01"),
        ("H3s3_ind_PC1", mkt, ar500, 15, 252, ["RV"], ["RV", "PC1"], "1950-01"),
        ("H3s5_ind_dAR_alone", mkt, ar500, 15, 252, [], ["dAR"], "1950-01"),
        ("desc_EWind_target_dAR", ew_ind, ar500, 15, 252, ["RV"], ["RV", "dAR"], "1950-01"),
        ("E5_ind_window250_dAR", mkt, ar250, 15, 252, ["RV"], ["RV", "dAR"], "1950-01"),
    ]
    crsp_path = OUT / "ar_crsp_w500.parquet"
    if crsp_path.exists():
        arc = pd.read_parquet(crsp_path)
        specs += [("H3s1_crsp_dAR", bench, arc, 3, 50, ["RV"], ["RV", "dAR"], "1980-01"),
                  ("H3s1_crsp_AR_level", bench, arc, 3, 50, ["RV"], ["RV", "AR"], "1980-01"),
                  ("H3s1_crsp_PC1", bench, arc, 3, 50, ["RV"], ["RV", "PC1"], "1980-01"),
                  ("H3s1_crsp_dAR_alone", bench, arc, 3, 50, [], ["dAR"], "1980-01")]
    for label, target, ar, s, l, base, aug, first in specs:
        t0 = time.time()
        pairs = month_pairs(target, ar, s, l)
        fc = oos_forecasts(pairs, base, aug, first)
        fc.to_csv(OUT / f"forecasts_{label}.csv")
        pairs.to_csv(OUT / f"pairs_{label}.csv")
        res = evaluate(fc, label)
        # Kritzman-style event view (descriptive, full sample of pairs)
        p = pairs.dropna(subset=["dAR", "y"])
        res["mean_loss_after_dAR_gt1"] = float(p.loc[p["dAR"] > 1, "y"].mean())
        res["mean_loss_after_dAR_lt_m1"] = float(p.loc[p["dAR"] < -1, "y"].mean())
        res["mean_loss_all"] = float(p["y"].mean())
        res["n_dAR_gt1"] = int((p["dAR"] > 1).sum())
        res["corr_dAR_RV"] = float(p[["dAR", "RV"]].dropna().corr().iloc[0, 1])
        results[label] = res
        print(f"{label}: n={res['n']} CW t={res['cw_t']:.2f} p={res['p']:.3f} R2oos={res['oos_r2_vs_base']:.4f} "
              f"dAUC={res.get('dauc', np.nan):.3f} ({time.time() - t0:.0f}s)", flush=True)
    (OUT / "summary.json").write_text(json.dumps(results, indent=2, default=float))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=["ar_ind", "ar_crsp", "eval"])
    a = ap.parse_args()
    {"ar_ind": stage_ar_ind, "ar_crsp": stage_ar_crsp, "eval": stage_eval}[a.stage]()
