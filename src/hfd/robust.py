"""Robust alternatives to plain PCA.

1. Principal component pursuit (Candes, Li, Ma and Wright 2011): split the data matrix
   M = L + S into a low-rank part L (common factors) and a sparse part S (rare large shocks such as
   earnings jumps, takeover announcements, data errors) by solving
       min ||L||_* + lambda ||S||_1   subject to L + S = M,
   with the inexact augmented Lagrange multiplier method (Lin, Chen and Ma 2010). Each iteration
   is a singular-value thresholding step for L and a soft-thresholding step for S.
2. Tyler's M-estimator of scatter: a covariance "shape" that is robust to heavy tails (any
   elliptical distribution), fixed point of Sigma = (N/T) sum_t x_t x_t' / (x_t' Sigma^-1 x_t).
3. Spearman correlation: Pearson correlation of ranks, mapped to the Gaussian scale by
   2 sin(pi rho_s / 6).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import linalg as la


@dataclass
class PCPResult:
    L: np.ndarray
    S: np.ndarray
    rank: int
    n_iter: int
    converged: bool
    sparsity: float          # share of non-zero entries of S


def _svt(A: np.ndarray, thresh: float, k_guess: int) -> tuple[np.ndarray, int]:
    """Singular value thresholding: U max(s - thresh, 0) V'. Computes only as many singular triplets
    as needed (partial SVD through the top eigenpairs of the Gram matrix), growing k if the
    smallest computed singular value is still above the threshold."""
    m, n = A.shape
    small = min(m, n)
    k = min(max(k_guess, 1), small)
    while True:
        if k >= small // 2:
            U, s, Vt = la.svd_gram(A)
            break
        if m >= n:
            lam, V = la.top_eigh(X=A, k=k, oversample=5, tol=1e-9, max_iter=300)
            s = np.sqrt(np.clip(lam, 0, None))
            U = (A @ V) / np.where(s > 0, s, 1.0)
            Vt = V.T
        else:
            lam, Uu = la.top_eigh(X=A.T, k=k, oversample=5, tol=1e-9, max_iter=300)
            s = np.sqrt(np.clip(lam, 0, None))
            U = Uu
            Vt = ((A.T @ Uu) / np.where(s > 0, s, 1.0)).T
        if s[-1] <= thresh:
            break
        k = min(2 * k, small)
    keep = s > thresh
    r = int(keep.sum())
    if r == 0:
        return np.zeros_like(A), 0
    Lr = (U[:, :r] * (s[:r] - thresh)) @ Vt[:r]
    return Lr, r


def pcp(M: np.ndarray, lam: float | None = None, tol: float = 1e-7, max_iter: int = 500) -> PCPResult:
    """Principal component pursuit by inexact ALM. lam defaults to 1/sqrt(max(m, n))."""
    M = np.asarray(M, dtype=float)
    m, n = M.shape
    if lam is None:
        lam = 1.0 / math.sqrt(max(m, n))
    normM = math.sqrt(float(np.sum(M * M)))
    if normM == 0:
        return PCPResult(np.zeros_like(M), np.zeros_like(M), 0, 0, True, 0.0)
    two = float(la.top_eigh(X=M, k=1, oversample=5, tol=1e-10)[0][0]) ** 0.5
    inf = float(np.max(np.abs(M))) / lam
    Y = M / max(two, inf)
    mu = 1.25 / two
    mu_bar = mu * 1e7
    rho = 1.5
    S = np.zeros_like(M)
    L = np.zeros_like(M)
    r = 1
    converged = False
    it = 0
    for it in range(1, max_iter + 1):
        L, r = _svt(M - S + Y / mu, 1.0 / mu, r + 5)
        A = M - L + Y / mu
        S = np.sign(A) * np.maximum(np.abs(A) - lam / mu, 0.0)
        Z = M - L - S
        Y = Y + mu * Z
        mu = min(mu * rho, mu_bar)
        if math.sqrt(float(np.sum(Z * Z))) / normM < tol:
            converged = True
            break
    return PCPResult(L, S, r, it, converged, float(np.mean(S != 0)))


def tyler_scatter(X: np.ndarray, center: np.ndarray | None = None, tol: float = 1e-9,
                  max_iter: int = 1000) -> np.ndarray:
    """Tyler's M-estimator of scatter, normalised to trace N. Needs T > N."""
    X = np.asarray(X, dtype=float)
    T, N = X.shape
    if T <= N:
        raise ValueError("Tyler's estimator needs more observations than variables")
    mu = np.median(X, axis=0) if center is None else center
    Xc = X - mu
    S = np.eye(N)
    for _ in range(max_iter):
        Lc = la.cholesky(S)
        W = la.solve_triangular(Lc, Xc.T, lower=True)           # Lc^-1 x_t
        d = np.sum(W * W, axis=0)                               # x_t' S^-1 x_t
        d = np.maximum(d, 1e-300)
        S_new = (N / T) * (Xc / d[:, None]).T @ Xc
        S_new *= N / np.trace(S_new)
        S_new = 0.5 * (S_new + S_new.T)
        if np.sqrt(np.sum((S_new - S) ** 2)) <= tol * np.sqrt(np.sum(S * S)):
            return S_new
        S = S_new
    return S


def _ranks(x: np.ndarray) -> np.ndarray:
    """Average ranks (ties share the mean rank), column-wise."""
    x = np.asarray(x, dtype=float)
    out = np.empty_like(x)
    for j in range(x.shape[1]):
        col = x[:, j]
        order = np.argsort(col, kind="mergesort")
        r = np.empty(len(col))
        r[order] = np.arange(1, len(col) + 1)
        vals, inv, counts = np.unique(col, return_inverse=True, return_counts=True)
        if np.any(counts > 1):
            sums = np.zeros(len(vals))
            np.add.at(sums, inv, r)
            r = sums[inv] / counts[inv]
        out[:, j] = r
    return out


def spearman_corr(X: np.ndarray, gaussian_scale: bool = True) -> np.ndarray:
    """Spearman rank correlation matrix (optionally mapped to Pearson scale, 2 sin(pi r / 6))."""
    Rk = _ranks(X)
    C, _ = la.cov_to_corr(la.sample_cov(Rk))
    if gaussian_scale:
        C = 2.0 * np.sin(np.pi * C / 6.0)
        np.fill_diagonal(C, 1.0)
    return C
