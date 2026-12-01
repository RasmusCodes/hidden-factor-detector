"""E2 - How stable are PCA components? (pre-registration section Q2)

Calendar-year windows 1962..2024 (or half-years with --half). For every pair of windows (a, a+g),
g = 1..10 (20 for half-years), PCA of the correlation matrix in each window on the stocks common to
both window universes; subspace similarity of the top 5, component cosines by rank and after
optimal matching, varimax-rotated matching, eigengaps; for g = 1 also a constant-structure
(Gaussian resampling) benchmark and principal component pursuit (robust PCA) similarity.

    python scripts/run_e2_stability.py            # primary (years), incl. noise benchmark + PCP
    python scripts/run_e2_stability.py --half     # sensitivity: half-year windows, no PCP/noise
"""
from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hfd import linalg as la                       # noqa: E402
from hfd.robust import pcp                         # noqa: E402
from hfd.rotation import varimax                   # noqa: E402
from hfd.subspace import component_cosines, match_components, relative_eigengaps  # noqa: E402
from hfd.research import Checkpoint, load_crsp_daily, results_dir  # noqa: E402

K = 10


def corr_pca(Z: np.ndarray, k: int = K + 1) -> tuple[np.ndarray, np.ndarray]:
    T = Z.shape[0]
    lam, V = la.top_eigh(X=Z / math.sqrt(T - 1), k=k, oversample=10, tol=1e-10, max_iter=4000)
    s = np.sign(V.sum(axis=0))
    s[s == 0] = 1
    return lam, V * s


def standardize(X: np.ndarray) -> np.ndarray:
    Xc = X - X.mean(axis=0)
    return Xc / Xc.std(axis=0, ddof=1)


def s5(Va: np.ndarray, Vb: np.ndarray) -> float:
    return la.subspace_similarity(Va[:, :5], Vb[:, :5])


def matched_mean(A: np.ndarray, B: np.ndarray) -> tuple[float, np.ndarray]:
    _, _, cos = match_components(A, B)
    return float(cos.mean()), cos


def vmx_dirs(V: np.ndarray, lam: np.ndarray) -> np.ndarray:
    L = V[:, :5] * np.sqrt(lam[:5])
    R, _ = varimax(L, normalize=True)
    return R / np.sqrt(np.sum(R * R, axis=0))


def robust_dirs(Z: np.ndarray) -> tuple[np.ndarray, int, float]:
    res = pcp(Z, tol=1e-6, max_iter=300)
    L = res.L - res.L.mean(axis=0)
    lam, V = la.top_eigh(X=L, k=5, oversample=10, tol=1e-10, max_iter=4000)
    return V, res.rank, res.sparsity


def main(half: bool, max_gap: int, extras: bool, only: int | None = None, tag_extra: str = "") -> None:
    tag = ("_half" if half else "") + tag_extra
    out = results_dir("e2")
    ck = Checkpoint(out / f"pairs{tag}.csv", "key")
    tr, mem = load_crsp_daily()
    idx = tr.index
    if half:
        lab = idx.year * 2 + (idx.month > 6)
    else:
        lab = idx.year
    labels = np.unique(lab)
    rows_of = {int(l): np.where(lab == l)[0] for l in labels}
    univ = {}
    for l in labels:
        r = rows_of[int(l)]
        blk = tr.values[r]
        ok = ~np.isnan(blk).any(axis=0) & mem.values[r[0]]
        univ[int(l)] = np.where(ok)[0]
    rng = np.random.default_rng(20261127)
    for a in labels:
        a = int(a)
        if only is not None and a != only:
            continue
        for g in range(1, max_gap + 1):
            b = a + g
            if b not in rows_of:
                break
            key = f"{a}_{b}"
            if ck.has(key):
                continue
            t0 = time.time()
            common = np.intersect1d(univ[a], univ[b])
            Za = standardize(tr.values[rows_of[a]][:, common].astype(np.float64))
            Zb = standardize(tr.values[rows_of[b]][:, common].astype(np.float64))
            lam_a, Va = corr_pca(Za)
            lam_b, Vb = corr_pca(Zb)
            c_rank = component_cosines(Va[:, :K], Vb[:, :K])
            _, _, c_match = match_components(Va[:, :K], Vb[:, :K])
            pca5, _ = matched_mean(Va[:, :5], Vb[:, :5])
            vmx5, _ = matched_mean(vmx_dirs(Va, lam_a), vmx_dirs(Vb, lam_b))
            gaps = relative_eigengaps(lam_a, K)
            row = {"key": key, "a": a, "b": b, "gap": g, "n_common": int(common.size),
                   "T_a": Za.shape[0], "T_b": Zb.shape[0], "S5": s5(Va, Vb),
                   "S1": float(c_rank[0] ** 2), "S3": la.subspace_similarity(Va[:, :3], Vb[:, :3]),
                   "S10": la.subspace_similarity(Va[:, :K], Vb[:, :K]),
                   "pca5_matched": pca5, "vmx5_matched": vmx5,
                   **{f"c{j + 1}": float(c_rank[j]) for j in range(K)},
                   **{f"cm{j + 1}": float(c_match[j]) for j in range(K)},
                   **{f"relgap{j + 1}": float(gaps[j]) for j in range(K)},
                   **{f"eig{j + 1}": float(lam_a[j]) for j in range(K + 1)}}
            if g == 1 and extras:
                Ta = Za.shape[0]
                sims = []
                for _ in range(10):
                    X1 = rng.standard_normal((Ta, Ta)) @ Za / math.sqrt(Ta - 1)
                    X2 = rng.standard_normal((Ta, Ta)) @ Za / math.sqrt(Ta - 1)
                    _, V1 = corr_pca(standardize(X1), k=5)
                    _, V2 = corr_pca(standardize(X2), k=5)
                    sims.append(s5(V1, V2))
                row["S5_noise"] = float(np.mean(sims))
                Ra, ra, sa = robust_dirs(Za)
                Rb, rb, sb = robust_dirs(Zb)
                row.update({"S5_robust": s5(Ra, Rb), "pcp_rank_a": ra, "pcp_rank_b": rb,
                            "pcp_sparsity_a": sa, "pcp_sparsity_b": sb})
            else:
                row.update({"S5_noise": np.nan, "S5_robust": np.nan, "pcp_rank_a": np.nan, "pcp_rank_b": np.nan,
                            "pcp_sparsity_a": np.nan, "pcp_sparsity_b": np.nan})
            row["seconds"] = round(time.time() - t0, 1)
            ck.add(row)
        print(f"window {a} done ({time.strftime('%H:%M:%S')})", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--half", action="store_true")
    ap.add_argument("--only", type=int, default=None, help="process one start window (timing trial)")
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    main(a.half, 20 if a.half else 10, extras=not a.half, only=a.only, tag_extra=a.tag)
