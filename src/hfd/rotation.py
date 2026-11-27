"""Factor rotation: orthomax family (varimax, quartimax) and promax (oblique).

A k-factor loading matrix L (N x k) is identified only up to an invertible k x k transform:
L F = (L T)(T^-1 F). Rotations choose T to make the loadings easier to read ("simple structure":
each asset loads on few factors, each factor on few assets) without changing the fit.

Orthomax (Kaiser 1958; varimax gamma = 1, quartimax gamma = 0) maximises
    sum_j [ sum_i l_ij^4 - (gamma / N) (sum_i l_ij^2)^2 ]
over orthogonal T. The classic algorithm iterates T <- U V' where U S V' is the SVD of
L' (Lam^3 - (gamma/N) Lam diag(Lam'Lam)), Lam = L T. With Kaiser normalisation every row of L is
scaled to unit length first (so assets with large communalities do not dominate), and the scale is
restored afterwards.

Promax (Hendrickson-White 1964) starts from varimax, raises the loadings to a power to build a
sharper target, and fits an oblique transform to it by least squares; factors become correlated
(correlation matrix Phi = (T'T)^-1) but loadings are simpler still.
"""
from __future__ import annotations

import numpy as np

from . import linalg as la


def orthomax(L: np.ndarray, gamma: float = 1.0, normalize: bool = True, tol: float = 1e-6,
             max_iter: int = 500) -> tuple[np.ndarray, np.ndarray]:
    """Orthogonal rotation. Returns (rotated loadings, rotation matrix T) with rotated = L T."""
    L = np.asarray(L, dtype=float)
    N, k = L.shape
    if k < 2:
        return L.copy(), np.eye(k)
    if normalize:
        h = np.sqrt(np.sum(L * L, axis=1))
        h[h == 0] = 1.0
        A = L / h[:, None]
    else:
        A = L
    T = np.eye(k)
    crit = 0.0
    for _ in range(max_iter):
        Lam = A @ T
        tmp = Lam * (gamma / N) * np.sum(Lam ** 2, axis=0)
        U, s, Vt = la.svd(A.T @ (Lam ** 3 - tmp))
        T = U @ Vt
        new = float(np.sum(s))
        if crit != 0 and new < crit * (1 + tol):
            break
        crit = new
    rotated = A @ T
    if normalize:
        rotated = rotated * h[:, None]
    return rotated, T


def varimax(L: np.ndarray, normalize: bool = True, tol: float = 1e-6, max_iter: int = 500):
    return orthomax(L, 1.0, normalize, tol, max_iter)


def quartimax(L: np.ndarray, normalize: bool = True, tol: float = 1e-6, max_iter: int = 500):
    return orthomax(L, 0.0, normalize, tol, max_iter)


def promax(L: np.ndarray, power: int = 4, normalize: bool = True) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Oblique promax rotation (same steps as R's stats::promax).

    Returns (pattern loadings L T, transform T from the ORIGINAL loadings, factor correlations Phi).
    Invariant: (L T) Phi (L T)' = L L' (the common covariance is unchanged).
    """
    L = np.asarray(L, dtype=float)
    k = L.shape[1]
    if k < 2:
        return L.copy(), np.eye(k), np.eye(k)
    Lv, Tv = varimax(L, normalize=normalize)
    target = Lv * np.abs(Lv) ** (power - 1)
    U = la.lstsq(Lv, target)                        # k x k least-squares fit Lv U ~ target
    d = np.diag(la.inv_spd(U.T @ U))
    U = U * np.sqrt(d)[None, :]
    pattern = Lv @ U
    T = Tv @ U
    Phi = la.inv_spd(T.T @ T)
    return pattern, T, Phi


def simplicity(L: np.ndarray) -> float:
    """Varimax criterion value (higher = simpler structure) on row-normalised loadings."""
    h = np.sqrt(np.sum(L * L, axis=1))
    h[h == 0] = 1.0
    A = L / h[:, None]
    N = A.shape[0]
    return float(np.sum(np.sum(A ** 4, axis=0) - np.sum(A ** 2, axis=0) ** 2 / N))
