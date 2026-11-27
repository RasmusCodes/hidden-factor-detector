"""Least-squares regression with heteroskedasticity- and autocorrelation-consistent errors.

OLS b = (X'X)^-1 X'y is computed with the project's Householder QR (X = QR, R b = Q'y), and
(X'X)^-1 = R^-1 R^-T. Newey-West (1987) covariance with Bartlett weights w_l = 1 - l/(L+1):
    V = (X'X)^-1 [ sum_l w_l sum_t (x_t u_t)(x_{t-l} u_{t-l})' + transpose(l>0) ] (X'X)^-1
optionally multiplied by n/(n-p) (statsmodels' use_correction=True).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import stats as sps

from . import linalg as la


@dataclass
class OLSResult:
    params: np.ndarray
    bse: np.ndarray
    tvalues: np.ndarray
    pvalues: np.ndarray
    resid: np.ndarray
    rsquared: float
    rsquared_adj: float
    nobs: int
    cov: np.ndarray
    names: list

    def as_dict(self) -> dict:
        return {n: (p, s, t) for n, p, s, t in zip(self.names, self.params, self.bse, self.tvalues)}


def hac_meat(XU: np.ndarray, lags: int) -> np.ndarray:
    """sum_l w_l (Gamma_l + Gamma_l') with Bartlett weights, Gamma_l = sum_t s_t s_{t-l}'."""
    S = XU.T @ XU
    for l in range(1, lags + 1):
        w = 1.0 - l / (lags + 1.0)
        G = XU[l:].T @ XU[:-l]
        S += w * (G + G.T)
    return S


def ols(y: np.ndarray, X: np.ndarray, add_const: bool = True, hac_lags: int | None = None,
        use_correction: bool = True, names: list | None = None) -> OLSResult:
    y = np.asarray(y, dtype=float)
    X = np.asarray(X, dtype=float)
    if X.ndim == 1:
        X = X[:, None]
    if names is None:
        names = [f"x{i}" for i in range(X.shape[1])]
    if add_const:
        X = np.column_stack([np.ones(len(y)), X])
        names = ["const"] + list(names)
    n, p = X.shape
    Q, R = la.householder_qr(X)
    b = la.solve_triangular(R, Q.T @ y, lower=False)
    u = y - X @ b
    Rinv = la.solve_triangular(R, np.eye(p), lower=False)
    XtX_inv = Rinv @ Rinv.T
    if hac_lags is None:
        s2 = float(u @ u) / (n - p)
        cov = s2 * XtX_inv
        dist_df = n - p
    else:
        meat = hac_meat(X * u[:, None], hac_lags)
        cov = XtX_inv @ meat @ XtX_inv
        if use_correction:
            cov *= n / (n - p)
        dist_df = n - p
    bse = np.sqrt(np.clip(np.diag(cov), 0, None))
    tv = b / bse
    pv = 2 * sps.t.sf(np.abs(tv), dist_df)
    yc = y - y.mean()
    tss = float(yc @ yc)
    r2 = 1.0 - float(u @ u) / tss if tss > 0 else 0.0
    k_reg = p - 1 if add_const else p
    r2a = 1.0 - (1 - r2) * (n - 1) / (n - k_reg - 1) if add_const else r2
    return OLSResult(b, bse, tv, pv, u, r2, r2a, n, cov, names)


def multi_ols(Y: np.ndarray, X: np.ndarray, add_const: bool = True) -> dict:
    """Regress every column of Y (T x N) on the same regressors X (T x K) in one QR.

    Returns dict with B (N x K slopes), alpha (N), resid (T x N), resid_var (N, ddof = K+1),
    r2 (N), XtX_inv.
    """
    Y = np.asarray(Y, dtype=float)
    X = np.asarray(X, dtype=float)
    if X.ndim == 1:
        X = X[:, None]
    Xm = np.column_stack([np.ones(len(X)), X]) if add_const else X
    n, p = Xm.shape
    Q, R = la.householder_qr(Xm)
    Bfull = la.solve_triangular(R, Q.T @ Y, lower=False)    # p x N
    U = Y - Xm @ Bfull
    Rinv = la.solve_triangular(R, np.eye(p), lower=False)
    Yc = Y - Y.mean(axis=0)
    tss = np.sum(Yc * Yc, axis=0)
    ssr = np.sum(U * U, axis=0)
    out = {
        "B": (Bfull[1:] if add_const else Bfull).T,
        "alpha": Bfull[0] if add_const else np.zeros(Y.shape[1]),
        "resid": U,
        "resid_var": ssr / (n - p),
        "r2": np.where(tss > 0, 1 - ssr / np.where(tss > 0, tss, 1), 0.0),
        "XtX_inv": Rinv @ Rinv.T,
    }
    return out


def safe_lstsq(X: np.ndarray, y: np.ndarray, rcond: float = 1e-10) -> np.ndarray:
    """QR least squares that returns NaN (instead of dividing by ~0) when X is rank-deficient,
    e.g. a factor that is identically zero inside a window."""
    Q, R = la.householder_qr(X)
    d = np.abs(np.diag(R))
    if d.size == 0 or d.min() <= rcond * max(d.max(), 1e-300):
        return np.full(X.shape[1], np.nan)
    return la.solve_triangular(R, Q.T @ y, lower=False)


def rolling_ols(y: np.ndarray, X: np.ndarray, window: int, step: int = 1, add_const: bool = True,
                min_obs: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Rolling-window OLS slopes. Returns (end indices, params array (n_windows x p)); windows
    with rank-deficient regressors get NaN parameters."""
    y = np.asarray(y, dtype=float)
    X = np.asarray(X, dtype=float)
    if X.ndim == 1:
        X = X[:, None]
    min_obs = window if min_obs is None else min_obs
    ends, params = [], []
    for end in range(window, len(y) + 1, step):
        yy, XX = y[end - window: end], X[end - window: end]
        ok = ~np.isnan(yy) & ~np.isnan(XX).any(axis=1)
        if ok.sum() < max(min_obs, XX.shape[1] + 2):
            continue
        Xm = np.column_stack([np.ones(ok.sum()), XX[ok]]) if add_const else XX[ok]
        params.append(safe_lstsq(Xm, yy[ok]))
        ends.append(end - 1)
    return np.array(ends), np.array(params)
