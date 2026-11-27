"""Comparing factor structures across windows: matching, alignment, similarity, rolling PCA.

Eigenvectors are only defined up to sign, and when two eigenvalues are close their eigenvectors
can swap order or rotate into each other between samples (Davis-Kahan: the perturbation of an
eigenvector is bounded by ||E|| / eigengap). So comparisons are made three ways:
- component by rank: |cos| between the j-th eigenvectors of the two windows;
- component after optimal one-to-one matching on |cos| (Hungarian algorithm);
- whole subspace: ||V1'V2||_F^2 / k = mean squared cosine of the principal angles, which is
  invariant to rotations inside the subspace.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment

from . import linalg as la
from .pca import fit_pca


def component_cosines(V1: np.ndarray, V2: np.ndarray) -> np.ndarray:
    """|cos| between columns j of V1 and V2 (same rank order)."""
    k = min(V1.shape[1], V2.shape[1])
    num = np.abs(np.sum(V1[:, :k] * V2[:, :k], axis=0))
    den = np.sqrt(np.sum(V1[:, :k] ** 2, axis=0) * np.sum(V2[:, :k] ** 2, axis=0))
    return num / den


def match_components(V_ref: np.ndarray, V: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Optimal one-to-one matching of columns of V to columns of V_ref by |cos|.

    Returns (perm, signs, cos) such that V[:, perm] * signs is aligned with V_ref and cos holds the
    matched |cos| values (one per reference column).
    """
    C = V_ref.T @ V
    C = C / np.outer(np.sqrt(np.sum(V_ref ** 2, axis=0)), np.sqrt(np.sum(V ** 2, axis=0)))
    rows, cols = linear_sum_assignment(-np.abs(C))
    perm = np.empty(V_ref.shape[1], dtype=int)
    perm[rows] = cols
    signs = np.sign(C[rows, cols])
    signs[signs == 0] = 1.0
    sg = np.empty(V_ref.shape[1])
    sg[rows] = signs
    cos = np.abs(C[rows, cols])
    out_cos = np.empty(V_ref.shape[1])
    out_cos[rows] = cos
    return perm, sg, out_cos


def align_signs(V: np.ndarray, V_ref: np.ndarray) -> np.ndarray:
    """Flip columns of V so that each has a non-negative inner product with the same column of V_ref."""
    s = np.sign(np.sum(V * V_ref, axis=0))
    s[s == 0] = 1.0
    return V * s


def procrustes_align(V: np.ndarray, V_ref: np.ndarray) -> np.ndarray:
    """Rotate the basis V (inside its own span) to be as close as possible to V_ref."""
    R = la.orthogonal_procrustes(V, V_ref)
    return V @ R


def relative_eigengaps(eigs: np.ndarray, k: int) -> np.ndarray:
    """min(lambda_{j-1} - lambda_j, lambda_j - lambda_{j+1}) / lambda_j for j = 1..k (lambda_0 = inf)."""
    lam = np.asarray(eigs, dtype=float)
    out = np.empty(k)
    for j in range(k):
        up = np.inf if j == 0 else lam[j - 1] - lam[j]
        down = lam[j] - lam[j + 1] if j + 1 < lam.size else lam[j]
        out[j] = min(up, down) / lam[j]
    return out


def rolling_pca(returns: pd.DataFrame, window: int, step: int, k: int = 5, standardize: bool = True,
                align: str = "sign", min_coverage: float = 1.0) -> list[dict]:
    """PCA in rolling windows of a (dates x assets) frame.

    Each window uses the assets with at least `min_coverage` share of non-missing returns (and fills
    the rest with zero only if min_coverage < 1). With align="sign", eigenvectors are sign-aligned
    to the previous window on the common assets; with align="procrustes" the k-dimensional basis is
    rotated to the previous one (useful for smooth loading time series; the rotated basis is no
    longer the eigenbasis).
    """
    out = []
    prev = None
    vals = returns.to_numpy(dtype=float)
    cols = np.asarray(returns.columns)
    for end in range(window, len(returns) + 1, step):
        block = vals[end - window: end]
        cov = np.mean(~np.isnan(block), axis=0)
        keep = cov >= min_coverage
        if keep.sum() < k + 2:
            continue
        X = block[:, keep]
        if min_coverage < 1.0:
            X = np.where(np.isnan(X), 0.0, X)
        res = fit_pca(X, n_components=k, standardize=standardize)
        V = res.components
        names = cols[keep]
        if prev is not None:
            common = np.intersect1d(names, prev["assets"])
            if common.size > k:
                ia = pd.Index(names).get_indexer(common)
                ib = pd.Index(prev["assets"]).get_indexer(common)
                if align == "procrustes":
                    R = la.orthogonal_procrustes(V[ia], prev["V"][ib])
                    V = V @ R
                else:
                    s = np.sign(np.sum(V[ia] * prev["V"][ib], axis=0))
                    s[s == 0] = 1.0
                    V = V * s
        item = {"end": returns.index[end - 1], "start": returns.index[end - window], "assets": names, "V": V,
                "eigenvalues": res.eigenvalues, "explained": res.eigenvalues[:k] / res.eigenvalues.sum(),
                "N": X.shape[1], "T": X.shape[0]}
        out.append(item)
        prev = item
    return out
