"""Portfolio construction: equal weight, cap weight, minimum variance, equal risk contribution,
PCA risk budgeting (maximum effective number of bets) and factor-constrained portfolios.

Risk model everywhere: Sigma = V diag(lam) V' + diag(d) (PCA factor model, hfd.pca).

- Risk contribution of asset i: RC_i = w_i (Sigma w)_i, sum_i RC_i = w'Sigma w (Euler).
- Principal-portfolio contributions (Meucci 2009): with exposures f = V'w, the factor model splits
  variance into c_j = lam_j f_j^2 (j = 1..k) plus specific variance c_s = sum_i d_i w_i^2, with no
  cross terms because the principal factors are uncorrelated. The effective number of bets is
  ENB = exp(-sum p log p), p = c / sum(c): 1 if one bucket carries all risk, k+1 if all are equal.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import linalg as la
from .qp import dense_portfolio_rows, solve_qp_lowrank


@dataclass
class RiskModel:
    V: np.ndarray        # N x k eigenvectors
    lam: np.ndarray      # k eigenvalues (variances of the principal portfolios)
    d: np.ndarray        # N specific variances

    @property
    def N(self) -> int:
        return self.V.shape[0]

    def cov(self) -> np.ndarray:
        return la.factor_cov(self.V, self.lam, self.d)

    def cov_times(self, w: np.ndarray) -> np.ndarray:
        return self.V @ (self.lam * (self.V.T @ w)) + self.d * w

    def variance(self, w: np.ndarray) -> float:
        f = self.V.T @ w
        return float(np.sum(self.lam * f * f) + np.sum(self.d * w * w))

    def buckets(self, w: np.ndarray) -> np.ndarray:
        f = self.V.T @ w
        return np.concatenate([self.lam * f * f, [np.sum(self.d * w * w)]])

    def qp_terms(self) -> tuple[np.ndarray, np.ndarray]:
        """P = 2 Sigma = diag(2 d) + W W' with W = V sqrt(2 lam)."""
        return 2.0 * self.d, self.V * np.sqrt(2.0 * self.lam)


def risk_model_from_returns(R: np.ndarray, k: int = 5) -> RiskModel:
    """PCA factor model from a complete T x N matrix of (daily) returns, sample covariance."""
    T, N = R.shape
    Rc, _ = la.center(R)
    X = Rc / np.sqrt(T - 1)
    lam, V = la.top_eigh(X=X, k=k, oversample=10, tol=1e-10, max_iter=2000)
    total = np.sum(X * X, axis=0)
    d = np.clip(total - np.sum(V * V * lam, axis=1), 1e-10 * total.mean(), None)
    # sign convention: principal portfolios with positive weight sum
    s = np.sign(V.sum(axis=0))
    s[s == 0] = 1
    return RiskModel(V * s, lam, d)


def enb(c: np.ndarray) -> float:
    c = np.clip(np.asarray(c, dtype=float), 0, None)
    p = c / c.sum()
    p = p[p > 0]
    return float(np.exp(-np.sum(p * np.log(p))))


def risk_contributions(w: np.ndarray, rm: RiskModel) -> np.ndarray:
    return w * rm.cov_times(w)


# ---------------------------------------------------------------------------------------------
# feasible-set projections (budget, box, group caps)
# ---------------------------------------------------------------------------------------------

def project_capped_simplex(y: np.ndarray, ub: float | np.ndarray, total: float = 1.0) -> np.ndarray:
    """Euclidean projection onto {w : sum w = total, 0 <= w <= ub} by bisection on the shift."""
    ub = np.broadcast_to(ub, y.shape)
    lo, hi = float(np.min(y - ub)) - 1.0, float(np.max(y)) + 1.0
    for _ in range(100):
        tau = 0.5 * (lo + hi)
        s = np.clip(y - tau, 0, ub).sum()
        if s > total:
            lo = tau
        else:
            hi = tau
        if hi - lo < 1e-15:
            break
    return np.clip(y - 0.5 * (lo + hi), 0, ub)


def project_feasible(y: np.ndarray, ub: float, groups: np.ndarray | None = None, group_cap: float | None = None,
                     iters: int = 100) -> np.ndarray:
    """Exact Euclidean projection onto {sum w = 1, 0 <= w <= ub, sum_{i in g} w_i <= cap}.

    KKT: w_i = clip(y_i - tau - mu_g(i), 0, ub) with mu_g >= 0 positive only for groups at their
    cap. For a group at its cap, tau + mu_g equals tau_g*, the threshold at which the group alone
    sums to the cap; so the effective threshold of group g is max(tau, tau_g*). The tau_g* are found
    by one vectorised bisection over all groups, then tau by bisection on the budget."""
    if groups is None or group_cap is None:
        return project_capped_simplex(y, ub)
    y = np.asarray(y, dtype=float)
    _, inv = np.unique(groups, return_inverse=True)
    G = inv.max() + 1
    # tau_g*: sum_{i in g} clip(y_i - tau_g, 0, ub) = cap (or -inf if the group can never exceed it)
    lo = np.full(G, float(np.min(y - ub)) - 1.0)
    hi = np.full(G, float(np.max(y)) + 1.0)
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        s = np.bincount(inv, weights=np.clip(y - mid[inv], 0.0, ub), minlength=G)
        big = s > group_cap
        lo = np.where(big, mid, lo)
        hi = np.where(big, hi, mid)
    tau_g = 0.5 * (lo + hi)
    can_exceed = np.bincount(inv, weights=np.full(len(y), ub), minlength=G) > group_cap
    tau_g = np.where(can_exceed, tau_g, -np.inf)
    tg = tau_g[inv]
    lo_t, hi_t = float(np.min(y - ub)) - 1.0, float(np.max(y)) + 1.0
    for _ in range(iters):
        tau = 0.5 * (lo_t + hi_t)
        if np.clip(y - np.maximum(tau, tg), 0.0, ub).sum() > 1.0:
            lo_t = tau
        else:
            hi_t = tau
        if hi_t - lo_t < 1e-16:
            break
    return np.clip(y - np.maximum(0.5 * (lo_t + hi_t), tg), 0.0, ub)


# ---------------------------------------------------------------------------------------------
# strategies
# ---------------------------------------------------------------------------------------------

def equal_weight(n: int) -> np.ndarray:
    return np.full(n, 1.0 / n)


def cap_weight(mcap: np.ndarray) -> np.ndarray:
    m = np.clip(np.asarray(mcap, dtype=float), 0, None)
    return m / m.sum()


def min_variance(rm: RiskModel, ub: float = 0.05, groups: np.ndarray | None = None,
                 group_cap: float | None = None) -> tuple[np.ndarray, str]:
    n = rm.N
    A, l, u = dense_portfolio_rows(n, groups, group_cap)
    pdg, W = rm.qp_terms()
    res = solve_qp_lowrank(pdg, W, np.zeros(n), A, l, u, 0.0, ub, x0=np.full(n, 1.0 / n))
    w = project_feasible(res.x, ub, groups, group_cap)
    return w, res.status


def erc(rm: RiskModel, budgets: np.ndarray | None = None, tol: float = 1e-10, max_sweeps: int = 2000) -> np.ndarray:
    """Equal (or budgeted) risk contributions, long-only, by cyclical coordinate descent on
    min 1/2 y'Sigma y - sum b_i log y_i (Griveau-Billion, Richard and Roncalli 2013); w = y / sum y.
    Coordinate update: y_i = (-a + sqrt(a^2 + 4 Sigma_ii b_i)) / (2 Sigma_ii), a = sum_{j!=i} Sigma_ij y_j.
    """
    S = rm.cov()
    n = S.shape[0]
    b = np.full(n, 1.0 / n) if budgets is None else np.asarray(budgets, dtype=float) / np.sum(budgets)
    diag = np.diag(S).copy()
    y = 1.0 / np.sqrt(diag)
    y /= np.sqrt(y @ S @ y)
    Sy = S @ y
    for _ in range(max_sweeps):
        y_old = y.copy()
        for i in range(n):
            a = Sy[i] - diag[i] * y[i]
            yi = (-a + np.sqrt(a * a + 4.0 * diag[i] * b[i])) / (2.0 * diag[i])
            Sy += S[:, i] * (yi - y[i])
            y[i] = yi
        if np.max(np.abs(y - y_old)) <= tol * np.max(np.abs(y)):
            break
    return y / y.sum()


def max_enb(rm: RiskModel, ub: float = 0.05, groups: np.ndarray | None = None, group_cap: float | None = None,
            starts: list[np.ndarray] | None = None, max_iter: int = 300, tol: float = 1e-7,
            patience: int = 10) -> tuple[np.ndarray, float]:
    """PCA risk budgeting: maximise the entropy of the k+1 risk buckets (k principal factors + total
    specific risk) over the long-only feasible set, by projected gradient ascent with Armijo
    backtracking from each start; the best end point is returned with its ENB. A start stops when
    the entropy gained over the last `patience` iterations is below `tol` (or after max_iter).

    Gradient: dH/dc_j = -(log p_j + H) / C, dc_j/dw = 2 lam_j f_j v_j (factors), 2 d * w (specific).
    """
    n = rm.N
    if starts is None:
        starts = [np.full(n, 1.0 / n)]

    def entropy(w):
        c = rm.buckets(w)
        C = c.sum()
        p = np.clip(c / C, 1e-300, None)
        return float(-np.sum(p * np.log(p))), c, C, p

    def grad(w, c, C, p, H):
        f = rm.V.T @ w
        g_c = -(np.log(p) + H) / C
        return rm.V @ (g_c[:-1] * 2.0 * rm.lam * f) + g_c[-1] * 2.0 * rm.d * w

    best_w, best_H = None, -np.inf
    for w0 in starts:
        w = project_feasible(np.asarray(w0, dtype=float), ub, groups, group_cap)
        H, c, C, p = entropy(w)
        step = 1.0 / n
        hist = [H]
        for _ in range(max_iter):
            g = grad(w, c, C, p, H)
            accepted = False
            s = step * 2.0
            for _ in range(40):
                w_new = project_feasible(w + s * g, ub, groups, group_cap)
                H_new, c_new, C_new, p_new = entropy(w_new)
                if H_new >= H + 1e-4 * float(g @ (w_new - w)) and H_new > H - 1e-15:
                    accepted = True
                    break
                s *= 0.5
            if not accepted:
                break
            w, H, c, C, p = w_new, H_new, c_new, C_new, p_new
            step = s
            hist.append(H)
            if len(hist) > patience and hist[-1] - hist[-1 - patience] < tol:
                break
        if H > best_H:
            best_w, best_H = w, H
    return best_w, float(np.exp(best_H))


def factor_constrained(rm: RiskModel, w_ref: np.ndarray, neutral: list[int], ub: float = 0.05,
                       groups: np.ndarray | None = None, group_cap: float | None = None,
                       fallback_frac: float = 0.5) -> tuple[np.ndarray, str]:
    """Minimise tracking variance to w_ref subject to zero exposure to the listed principal
    factors (0-based columns of V). If that is infeasible, |v_j'w| <= fallback_frac |v_j'w_ref|."""
    n = rm.N
    E = rm.V[:, neutral]
    pdg, W = rm.qp_terms()
    q = -2.0 * rm.cov_times(w_ref)
    A, l, u = dense_portfolio_rows(n, groups, group_cap, E, np.zeros(len(neutral)), np.zeros(len(neutral)))
    res = solve_qp_lowrank(pdg, W, q, A, l, u, 0.0, ub, x0=w_ref)
    w = res.x
    viol = float(np.max(np.abs(E.T @ w)))
    scale = float(np.max(np.abs(E.T @ w_ref))) or 1.0
    if res.status == "solved" and viol <= 1e-6 * max(scale, 1e-3):
        return project_feasible(w, ub, groups, group_cap), "neutral"
    ref = np.abs(E.T @ w_ref) * fallback_frac
    A, l, u = dense_portfolio_rows(n, groups, group_cap, E, -ref, ref)
    res = solve_qp_lowrank(pdg, W, q, A, l, u, 0.0, ub, x0=w_ref)
    return project_feasible(res.x, ub, groups, group_cap), "fallback:" + res.status


def turnover(w_old: np.ndarray, w_new: np.ndarray) -> float:
    """One-way traded value as a share of the portfolio: sum |w_new - w_old| (both legs counted)."""
    return float(np.sum(np.abs(np.asarray(w_new) - np.asarray(w_old))))
