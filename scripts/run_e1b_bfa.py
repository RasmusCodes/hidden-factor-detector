"""E1 secondary - Bayesian factor analysis (multiplicative gamma process prior), descriptive.

49 industries in every 2-year window [Y, Y+1], Y = 1962..2022, and a fixed-seed random subset of
100 CRSP stocks in the windows Y = 1972, 1990, 2006, 2018. kmax 25, 3,000 Gibbs iterations, burn-in
1,000, thinning 5; effective number of factors = columns with posterior loading-variance share
above 1% (median over draws).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hfd import nfactors as nf                     # noqa: E402
from hfd.bayes_fa import bayesian_factor_analysis  # noqa: E402
from hfd.paths import PROCESSED                    # noqa: E402
from hfd.research import Checkpoint, results_dir, window_universe, year_rows  # noqa: E402


def run_one(X, label, Y, ck, extra=None):
    key = f"{label}_{Y}"
    if ck.has(key):
        return
    t0 = time.time()
    res = bayesian_factor_analysis(X, kmax=25, n_iter=3000, burn=1000, thin=5, seed=Y)
    T, N = X.shape
    eigs = nf.corr_eigenvalues(X)
    row = {"key": key, "universe": label, "Y": Y, "N": N, "T": T, "k_eff": res.k_eff,
           "k_eff_mean": float(res.k_eff_draws.mean()), "k_eff_q05": float(np.quantile(res.k_eff_draws, 0.05)),
           "k_eff_q95": float(np.quantile(res.k_eff_draws, 0.95)), "MP": nf.mp_count(eigs, N, T),
           **{f"share{j + 1}": float(res.column_share[j]) for j in range(10)}, "seconds": round(time.time() - t0, 1)}
    if extra:
        row.update(extra)
    ck.add(row)
    print(f"{label} {Y}: N={N} k_eff={res.k_eff} MP={row['MP']} ({row['seconds']}s)", flush=True)


def main():
    out = results_dir("e1")
    ck = Checkpoint(out / "bfa.csv", "key")
    ind = pd.read_parquet(PROCESSED / "industries49_daily.parquet")
    ind.index = pd.DatetimeIndex(ind.index)
    yr = year_rows(ind.index)
    for Y in range(1962, 2023):
        rows = np.concatenate([yr[Y], yr[Y + 1]])
        blk = ind.values[rows]
        X = blk[:, ~np.isnan(blk).any(axis=0)]
        run_one(X, "industries49", Y, ck)
    from hfd.research import load_crsp_daily
    tr, mem = load_crsp_daily()
    yrs = year_rows(tr.index)
    for Y in (1972, 1990, 2006, 2018):
        rows = np.concatenate([yrs[Y], yrs[Y + 1]])
        cols, X = window_universe(tr, mem, rows)
        pick = np.sort(np.random.default_rng(Y).choice(X.shape[1], size=100, replace=False))
        run_one(X[:, pick], "stocks100", Y, ck, {"N_universe": X.shape[1]})


if __name__ == "__main__":
    main()
