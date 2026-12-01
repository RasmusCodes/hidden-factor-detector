"""E1 - How many factors are meaningful? (pre-registration section Q1)

For every estimation window [Y, Y + est_years - 1] (calendar years) and evaluation year
Y + est_years: statistical criteria on the correlation matrix, the out-of-sample usefulness of
k-factor covariance models (k = 0..30) for GMV / long-only minimum variance / predictive density,
and the economic identification of the top 10 correlation PCs.

    python scripts/run_e1_nfactors.py                 # primary: 2-year windows, Y = 1962..2022
    python scripts/run_e1_nfactors.py --est-years 1   # sensitivity (E5), no permutations
    python scripts/run_e1_nfactors.py --est-years 5
"""
from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hfd import linalg as la                       # noqa: E402
from hfd import nfactors as nf                     # noqa: E402
from hfd.construction import RiskModel, min_variance  # noqa: E402
from hfd.factors import F_LONG                     # noqa: E402
from hfd.pca import factor_logdet_and_solve, gmv_weights_factor  # noqa: E402
from hfd.regression import multi_ols               # noqa: E402
from hfd.research import Checkpoint, factor_library, load_crsp_daily, results_dir, window_universe, year_rows  # noqa: E402

KMAX_RISK = 30
LOG2PI = math.log(2 * math.pi)


def run(est_years: int, n_perm: int, first: int, last: int, tag: str) -> None:
    out = results_dir("e1")
    ck_w = Checkpoint(out / f"windows{tag}.csv", "Y")
    ck_k = Checkpoint(out / f"by_k{tag}.csv", "key")
    tr, mem = load_crsp_daily()
    lib = factor_library()
    yr = year_rows(tr.index)
    for Y in range(first, last + 1):
        if ck_w.has(Y):
            continue
        if Y + est_years not in yr:
            break
        t0 = time.time()
        est = np.concatenate([yr[y] for y in range(Y, Y + est_years)])
        ev = yr[Y + est_years]
        cols, X = window_universe(tr, mem, est)
        T, N = X.shape
        # ---- statistical criteria (correlation scale) ------------------------------------------
        crit = nf.all_criteria(X, kmax=20, n_perm=n_perm, seed=Y)
        eigs = crit.pop("eigs")
        # ---- covariance PCA (top 30) ------------------------------------------------------------
        Xc = X - X.mean(axis=0)
        lam, V = la.top_eigh(X=Xc / math.sqrt(T - 1), k=KMAX_RISK, oversample=15, tol=1e-10, max_iter=3000)
        total = np.sum(Xc * Xc, axis=0) / (T - 1)
        # ---- evaluation universe ----------------------------------------------------------------
        Rev_all = tr.values[ev][:, cols].astype(np.float64)
        keep = ~np.isnan(Rev_all).any(axis=0)
        Rev = Rev_all[:, keep]
        mu = X.mean(axis=0)[keep]
        D = (Rev - mu).T                                   # N_e x T_e
        Ne = int(keep.sum())
        k_mp = min(int(crit["MP"]), KMAX_RISK)
        for k in range(0, KMAX_RISK + 1):
            common = np.sum(V[:, :k] ** 2 * lam[:k], axis=1)
            spec = np.clip(total - common, 1e-12 * total.mean(), None)[keep]
            Vk = V[keep, :k]
            w = gmv_weights_factor(Vk, lam[:k], spec)
            m1 = float(np.std(Rev @ w, ddof=1) * math.sqrt(252))
            logdet, sol = factor_logdet_and_solve(Vk, lam[:k], spec, D)
            q = np.sum(D * sol, axis=0)
            m2 = float(np.mean(-0.5 * (Ne * LOG2PI + logdet + q)))
            w3, st = min_variance(RiskModel(Vk, lam[:k], spec), ub=0.05)
            m3 = float(np.std(Rev @ w3, ddof=1) * math.sqrt(252))
            ck_k.add({"key": f"{Y}_{k}", "Y": Y, "k": k, "M1": m1, "M2": m2, "M3": m3, "M3_status": st,
                      "gmv_gross": float(np.abs(w).sum()), "is_mp": int(k == k_mp)})
        # ---- identification of the top 10 correlation PCs ------------------------------------------
        Z = Xc / np.sqrt(total)
        lam_c, Vc = la.top_eigh(X=Z / math.sqrt(T - 1), k=10, oversample=10, tol=1e-10, max_iter=3000)
        scores = Z @ Vc
        dates = tr.index[est]
        F = lib.reindex(dates)[F_LONG]
        avail = [c for c in F_LONG if F[c].notna().all()]
        r2 = multi_ols(scores, F[avail].to_numpy())["r2"]
        row = {"Y": Y, "est_start": str(dates[0].date()), "est_end": str(dates[-1].date()),
               "eval_year": Y + est_years, "N": N, "T": T, "N_eval": Ne, "n_dropped_eval": int(N - Ne),
               **{k: v for k, v in crit.items() if k not in ("N", "T")},
               "k_mp_used": k_mp, "factors_avail": "|".join(avail),
               **{f"r2_pc{j + 1}": float(r2[j]) for j in range(10)},
               **{f"eig{j + 1}": float(eigs[j]) for j in range(40)},
               **{f"lamcov{j + 1}": float(lam[j]) for j in range(KMAX_RISK)},
               "seconds": round(time.time() - t0, 1)}
        ck_w.add(row)
        print(f"Y={Y} N={N} T={T} Ne={Ne} MP={crit['MP']} BN={crit['BN_ICp2']} ER={crit['ER']} "
              f"PA={crit.get('PA')} {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--est-years", type=int, default=2)
    ap.add_argument("--first", type=int, default=1962)
    ap.add_argument("--last", type=int, default=2022)
    ap.add_argument("--perm", type=int, default=None)
    a = ap.parse_args()
    perm = (20 if a.est_years == 2 else 0) if a.perm is None else a.perm
    tag = "" if a.est_years == 2 else f"_est{a.est_years}y"
    last = min(a.last, 2024 - a.est_years)
    run(a.est_years, perm, a.first, last, tag)
