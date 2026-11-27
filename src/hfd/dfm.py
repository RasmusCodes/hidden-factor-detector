"""Dynamic factor models: Kalman filter, Rauch-Tung-Striebel smoother, EM estimation, and
time-varying (random-walk) regression coefficients.

State-space form (Durbin and Koopman notation):
    y_t     = Z_t a_t + e_t,        e_t ~ N(0, H_t),  H_t diagonal
    a_{t+1} = T a_t + u_t,          u_t ~ N(0, Q)
    a_1     ~ N(a1, P1)

Dynamic factor model: y_t (N returns) = Lambda f_t + e_t, f_{t+1} = A f_t + u_t. The static factor
model (PCA, factor analysis) is the special case A = 0. EM estimation (Shumway and Stoffer 1982;
Watson and Engle 1983) alternates the smoother (E-step) with closed-form updates of Lambda, H, A, Q.

Time-varying exposures: r_t = x_t' b_t + e_t with b_{t+1} = b_t + u_t (random walk) is the same
model with Z_t = x_t' and T = I; the ratio q = Var(u)/Var(e) sets how fast exposures may move and is
chosen by maximum likelihood over a grid (Var(e) concentrated out).

Missing observations (NaN) are skipped in the update step, which is exact for this model.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import linalg as la

LOG2PI = math.log(2 * math.pi)


@dataclass
class FilterResult:
    a_pred: np.ndarray      # n x k   a_t (before seeing y_t)
    P_pred: np.ndarray      # n x k x k
    a_filt: np.ndarray      # n x k   a_{t|t}
    P_filt: np.ndarray      # n x k x k
    loglik: float
    n_obs: int


def kalman_filter(y: np.ndarray, Z: np.ndarray, h: np.ndarray, T: np.ndarray, Q: np.ndarray,
                  a1: np.ndarray, P1: np.ndarray) -> FilterResult:
    """Covariance-form Kalman filter.

    y: n x N (NaN = missing); Z: N x k or n x N x k; h: N or n x N (diagonal of H_t).
    """
    y = np.asarray(y, dtype=float)
    n, N = y.shape
    k = T.shape[0]
    tv_Z = Z.ndim == 3
    tv_h = np.ndim(h) == 2
    a = np.asarray(a1, dtype=float).copy()
    P = np.asarray(P1, dtype=float).copy()
    a_pred = np.empty((n, k))
    P_pred = np.empty((n, k, k))
    a_filt = np.empty((n, k))
    P_filt = np.empty((n, k, k))
    ll = 0.0
    nobs = 0
    for t in range(n):
        a_pred[t] = a
        P_pred[t] = P
        Zt = Z[t] if tv_Z else Z
        ht = h[t] if tv_h else h
        o = ~np.isnan(y[t])
        if o.any():
            Zo = Zt[o]
            v = y[t, o] - Zo @ a
            PZ = P @ Zo.T                                 # k x n_o
            F = Zo @ PZ
            F[np.diag_indices_from(F)] += ht[o]
            Lf = la.cholesky(0.5 * (F + F.T))
            Finv_v = la.cho_solve(Lf, v)
            K = la.cho_solve(Lf, PZ.T).T                  # P Z' F^-1   (k x n_o)
            a = a + PZ @ Finv_v
            P = P - K @ PZ.T
            P = 0.5 * (P + P.T)
            ll += -0.5 * (o.sum() * LOG2PI + 2.0 * float(np.sum(np.log(np.diag(Lf)))) + float(v @ Finv_v))
            nobs += int(o.sum())
        a_filt[t] = a
        P_filt[t] = P
        a = T @ a
        P = T @ P @ T.T + Q
        P = 0.5 * (P + P.T)
    return FilterResult(a_pred, P_pred, a_filt, P_filt, ll, nobs)


@dataclass
class SmootherResult:
    a_smooth: np.ndarray      # n x k
    P_smooth: np.ndarray      # n x k x k
    P_lag: np.ndarray         # n x k x k ; P_lag[t] = Cov(a_t, a_{t-1} | all data), t >= 1


def rts_smoother(f: FilterResult, T: np.ndarray) -> SmootherResult:
    """Rauch-Tung-Striebel fixed-interval smoother (with lag-one covariances for EM)."""
    n, k = f.a_filt.shape
    a_s = f.a_filt.copy()
    P_s = f.P_filt.copy()
    P_lag = np.zeros((n, k, k))
    for t in range(n - 2, -1, -1):
        Pp = f.P_pred[t + 1]
        J = la.cho_solve(la.cholesky(Pp + 1e-14 * np.eye(k) * max(1.0, np.trace(Pp))), (f.P_filt[t] @ T.T).T).T
        a_s[t] = f.a_filt[t] + J @ (a_s[t + 1] - f.a_pred[t + 1])
        P_s[t] = f.P_filt[t] + J @ (P_s[t + 1] - Pp) @ J.T
        P_s[t] = 0.5 * (P_s[t] + P_s[t].T)
        P_lag[t + 1] = P_s[t + 1] @ J.T
    return SmootherResult(a_s, P_s, P_lag)


@dataclass
class DFMResult:
    loadings: np.ndarray      # N x k
    h: np.ndarray             # N idiosyncratic variances
    A: np.ndarray             # k x k factor transition
    Q: np.ndarray             # k x k factor innovation covariance
    factors: np.ndarray       # n x k smoothed factors
    loglik_path: list
    n_iter: int
    converged: bool


def dfm_em(Y: np.ndarray, k: int, max_iter: int = 500, tol: float = 1e-7, standardize: bool = True) -> DFMResult:
    """Estimate y_t = Lambda f_t + e_t, f_{t+1} = A f_t + u_t by EM (complete data, demeaned)."""
    Y = np.asarray(Y, dtype=float)
    n, N = Y.shape
    Yc, _ = la.center(Y)
    if standardize:
        Yc = Yc / np.sqrt(np.sum(Yc * Yc, axis=0) / (n - 1))
    # initialise from PCA (two-step estimator of Doz, Giannone and Reichlin 2011)
    S = Yc.T @ Yc / n
    lam, V = la.eigh(S)
    Lmb = V[:, :k] * np.sqrt(lam[:k])
    F0 = Yc @ V[:, :k] / np.sqrt(lam[:k])
    h = np.clip(np.diag(S) - np.sum(Lmb * Lmb, axis=1), 1e-4, None)
    X0, X1 = F0[:-1], F0[1:]
    A = la.lstsq(X0, X1).T if n > k + 2 else np.zeros((k, k))
    U = X1 - X0 @ A.T
    Qm = U.T @ U / max(n - 1, 1) + 1e-6 * np.eye(k)
    a1 = np.zeros(k)
    P1 = np.eye(k)
    path = []
    prev = -np.inf
    converged = False
    it = 0
    sm = None
    for it in range(1, max_iter + 1):
        f = kalman_filter(Yc, Lmb, h, A, Qm, a1, P1)
        sm = rts_smoother(f, A)
        path.append(f.loglik)
        if abs(f.loglik - prev) <= tol * (1 + abs(f.loglik)):
            converged = True
            break
        prev = f.loglik
        a, P, Pl = sm.a_smooth, sm.P_smooth, sm.P_lag
        Eff = a.T @ a + P.sum(axis=0)                      # sum_t E[f_t f_t']
        Eyf = Yc.T @ a                                     # sum_t y_t E[f_t]'
        Lmb = la.cho_solve(la.cholesky(Eff), Eyf.T).T
        h = np.clip((np.sum(Yc * Yc, axis=0) - np.sum(Lmb * Eyf, axis=1)) / n, 1e-6, None)
        S10 = a[1:].T @ a[:-1] + Pl[1:].sum(axis=0)        # sum E[f_t f_{t-1}']
        S00 = a[:-1].T @ a[:-1] + P[:-1].sum(axis=0)
        S11 = a[1:].T @ a[1:] + P[1:].sum(axis=0)
        A = la.cho_solve(la.cholesky(S00), S10.T).T
        Qm = (S11 - A @ S10.T) / (n - 1)
        Qm = 0.5 * (Qm + Qm.T) + 1e-10 * np.eye(k)
        a1 = a[0]
        P1 = P[0] + 1e-8 * np.eye(k)
    return DFMResult(Lmb, h, A, Qm, sm.a_smooth, path, it, converged)


@dataclass
class TVPResult:
    beta_filt: np.ndarray     # n x K filtered exposures b_{t|t}
    beta_smooth: np.ndarray   # n x K smoothed exposures b_{t|n}
    se_smooth: np.ndarray     # n x K posterior standard deviations
    q: float                  # chosen state-noise ratio Var(u)/Var(e)
    sigma2: float             # observation noise variance
    loglik: float
    grid: np.ndarray
    grid_loglik: np.ndarray


def _tvp_pass(y, X, q, sigma2, P1):
    n, K = X.shape
    Z = X[:, None, :]
    return kalman_filter(y[:, None], Z, np.full((n, 1), sigma2), np.eye(K), q * sigma2 * np.eye(K),
                         np.zeros(K), P1)


def tvp_regression(y: np.ndarray, X: np.ndarray, q_grid: np.ndarray | None = None, add_const: bool = True,
                   diffuse: float = 1e4, burn: int | None = None) -> TVPResult:
    """Random-walk coefficients r_t = x_t' b_t + e_t, b_{t+1} = b_t + u_t, Var(u) = q Var(e) I.

    Var(e) is estimated from a constant-coefficient OLS fit, q by maximising the likelihood over a
    grid (the first `burn` observations, default 2K, are excluded from the likelihood because the
    diffuse prior makes them uninformative).
    """
    y = np.asarray(y, dtype=float)
    X = np.asarray(X, dtype=float)
    if X.ndim == 1:
        X = X[:, None]
    if add_const:
        X = np.column_stack([np.ones(len(y)), X])
    n, K = X.shape
    if q_grid is None:
        q_grid = np.concatenate([[0.0], 10.0 ** np.arange(-7, -1.49, 0.5)])
    b = la.lstsq(X, y)
    sigma2 = float(np.sum((y - X @ b) ** 2) / (n - K))
    burn = 2 * K if burn is None else burn
    # diffuse but scale-free prior: `diffuse` times the covariance of a one-observation OLS estimate
    P1 = diffuse * sigma2 * la.inv_spd(X.T @ X / n)
    lls = []
    for q in q_grid:
        f = _tvp_pass(y, X, q, sigma2, P1)
        # likelihood of t >= burn only: recompute increments
        ll = 0.0
        for t in range(burn, n):
            x = X[t]
            Fv = float(x @ f.P_pred[t] @ x) + sigma2
            v = y[t] - float(x @ f.a_pred[t])
            ll += -0.5 * (LOG2PI + math.log(Fv) + v * v / Fv)
        lls.append(ll)
    lls = np.array(lls)
    q = float(q_grid[int(np.argmax(lls))])
    f = _tvp_pass(y, X, q, sigma2, P1)
    sm = rts_smoother(f, np.eye(K))
    se = np.sqrt(np.clip(np.einsum("tii->ti", sm.P_smooth), 0, None))
    return TVPResult(f.a_filt, sm.a_smooth, se, q, sigma2, float(lls.max()), np.asarray(q_grid), lls)
