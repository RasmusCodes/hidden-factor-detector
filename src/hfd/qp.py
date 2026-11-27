"""Convex quadratic programs by ADMM (the OSQP splitting of Stellato et al. 2020).

    minimise 1/2 x'Px + q'x   subject to   l <= A x <= u

Iteration (sigma > 0 regularises, rho_i > 0 per constraint, alpha = 1.6 over-relaxation):
    (P + sigma I + A' R A) xt = sigma x - q + A'(R z - y),   zt = A xt
    x <- alpha xt + (1 - alpha) x
    z_new = clip(alpha zt + (1 - alpha) z + y / rho, l, u)
    y <- y + R (alpha zt + (1 - alpha) z - z_new)
Equality rows (l = u) get rho x 1e3, as in OSQP. The linear system matrix is factorised once with
the project's Cholesky and refactorised only when rho is adapted. The objective is rescaled to
unit average curvature first (does not change the minimiser), which matters for portfolio problems
whose covariance entries are ~1e-4.
Stops when the primal residual ||Ax - z||_inf and the dual residual ||Px + q + A'y||_inf are below
eps_abs + eps_rel * scale.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import linalg as la

INF = 1e20


@dataclass
class QPResult:
    x: np.ndarray
    y: np.ndarray
    status: str
    iters: int
    prim_res: float
    dual_res: float
    obj: float


def solve_qp(P: np.ndarray, q: np.ndarray, A: np.ndarray, l: np.ndarray, u: np.ndarray,
             x0: np.ndarray | None = None, eps_abs: float = 1e-8, eps_rel: float = 1e-8,
             max_iter: int = 50000, rho: float = 0.1, sigma: float = 1e-6, alpha: float = 1.6,
             adapt_every: int = 50) -> QPResult:
    P = np.asarray(P, dtype=float)
    q = np.asarray(q, dtype=float)
    A = np.asarray(A, dtype=float)
    l = np.maximum(np.asarray(l, dtype=float), -INF)
    u = np.minimum(np.asarray(u, dtype=float), INF)
    n = P.shape[0]
    m = A.shape[0]
    # cost scaling
    c = 1.0 / max(np.mean(np.abs(np.diag(P))), 1e-300) if np.any(np.diag(P)) else 1.0
    Ps, qs = P * c, q * c
    eq = np.abs(u - l) < 1e-12
    rho_vec = np.where(eq, rho * 1e3, rho)
    x = np.zeros(n) if x0 is None else np.asarray(x0, dtype=float).copy()
    z = np.clip(A @ x, l, u)
    y = np.zeros(m)

    def factor(rv):
        K = Ps + sigma * np.eye(n) + (A.T * rv) @ A
        return la.cholesky(0.5 * (K + K.T))

    Lk = factor(rho_vec)
    status = "max_iter"
    it = 0
    rp = rd = np.inf
    for it in range(1, max_iter + 1):
        rhs = sigma * x - qs + A.T @ (rho_vec * z - y)
        xt = la.cho_solve(Lk, rhs)
        zt = A @ xt
        x_new = alpha * xt + (1 - alpha) * x
        zr = alpha * zt + (1 - alpha) * z
        z_new = np.clip(zr + y / rho_vec, l, u)
        y = y + rho_vec * (zr - z_new)
        x, z = x_new, z_new
        if it % 10 == 0 or it == max_iter:
            Ax = A @ x
            Px = Ps @ x
            Aty = A.T @ y
            rp = float(np.max(np.abs(Ax - z))) if m else 0.0
            rd = float(np.max(np.abs(Px + qs + Aty)))
            ep = eps_abs + eps_rel * max(float(np.max(np.abs(Ax))) if m else 0.0, float(np.max(np.abs(z))) if m else 0.0)
            ed = eps_abs + eps_rel * max(float(np.max(np.abs(Px))), float(np.max(np.abs(Aty))), float(np.max(np.abs(qs))))
            if rp <= ep and rd <= ed:
                status = "solved"
                break
            if adapt_every and it % adapt_every == 0:
                # OSQP rule: rho <- rho * sqrt(primal ratio / dual ratio)
                pr = rp / max(float(np.max(np.abs(Ax))), float(np.max(np.abs(z))), 1e-30)
                dr = rd / max(float(np.max(np.abs(Px))), float(np.max(np.abs(Aty))), float(np.max(np.abs(qs))), 1e-30)
                ratio = np.sqrt(pr / max(dr, 1e-30))
                if ratio > 5 or ratio < 0.2:
                    rho_vec = np.clip(rho_vec * ratio, 1e-6, 1e6)
                    Lk = factor(rho_vec)
    obj = float(0.5 * x @ P @ x + q @ x)
    return QPResult(x, y / c, status, it, rp, rd, obj)


class _LowRankSolver:
    """Solves (diag(D) + U U') x = b by the Woodbury identity; U is n x r with small r."""

    def __init__(self, D: np.ndarray, U: np.ndarray):
        self.Dinv = 1.0 / D
        self.U = U
        self.DU = U * self.Dinv[:, None]
        M = np.eye(U.shape[1]) + U.T @ self.DU
        self.Lm = la.cholesky(0.5 * (M + M.T))

    def solve(self, b: np.ndarray) -> np.ndarray:
        Db = self.Dinv * b
        return Db - self.DU @ la.cho_solve(self.Lm, self.U.T @ Db)


def solve_qp_lowrank(p_diag: np.ndarray, W: np.ndarray, q: np.ndarray, A: np.ndarray, l: np.ndarray,
                     u: np.ndarray, lb: np.ndarray, ub: np.ndarray, x0: np.ndarray | None = None,
                     eps_abs: float = 1e-9, eps_rel: float = 1e-9, max_iter: int = 50000, rho: float = 0.1,
                     sigma: float = 1e-6, alpha: float = 1.6, adapt_every: int = 50) -> QPResult:
    """Same ADMM as solve_qp for P = diag(p_diag) + W W' (e.g. 2 x a factor covariance), a few
    dense constraint rows l <= A x <= u and box constraints lb <= x <= ub. The linear system is
    diagonal + rank (r + m), solved in O(n (r + m)^2) by Woodbury instead of a dense Cholesky."""
    p_diag = np.asarray(p_diag, dtype=float)
    W = np.asarray(W, dtype=float).reshape(len(p_diag), -1)
    A = np.asarray(A, dtype=float).reshape(-1, len(p_diag))
    n, m = len(p_diag), A.shape[0]
    c = 1.0 / max(float(np.mean(p_diag + np.sum(W * W, axis=1))), 1e-300)
    pd_, Ws, qs = p_diag * c, W * np.sqrt(c), np.asarray(q, dtype=float) * c
    l = np.maximum(np.asarray(l, dtype=float), -INF)
    u = np.minimum(np.asarray(u, dtype=float), INF)
    lb = np.broadcast_to(np.asarray(lb, dtype=float), n).copy()
    ub = np.broadcast_to(np.asarray(ub, dtype=float), n).copy()
    eq = np.abs(u - l) < 1e-12
    rA = np.where(eq, rho * 1e3, rho)
    rB = np.where(np.abs(ub - lb) < 1e-12, rho * 1e3, rho)

    def Pmul(x):
        return pd_ * x + Ws @ (Ws.T @ x)

    def make(rA_, rB_):
        U = np.hstack([Ws, A.T * np.sqrt(rA_)]) if m else Ws
        return _LowRankSolver(pd_ + sigma + rB_, U)

    S = make(rA, rB)
    x = np.full(n, 1.0 / n) if x0 is None else np.asarray(x0, dtype=float).copy()
    zA = np.clip(A @ x, l, u) if m else np.zeros(0)
    zB = np.clip(x, lb, ub)
    yA = np.zeros(m)
    yB = np.zeros(n)
    status, it, rp, rd = "max_iter", 0, np.inf, np.inf
    for it in range(1, max_iter + 1):
        rhs = sigma * x - qs + (A.T @ (rA * zA - yA) if m else 0.0) + (rB * zB - yB)
        xt = S.solve(rhs)
        ztA = A @ xt if m else zA
        x_new = alpha * xt + (1 - alpha) * x
        zrA = alpha * ztA + (1 - alpha) * zA
        zrB = alpha * xt + (1 - alpha) * zB
        zA_new = np.clip(zrA + yA / rA, l, u) if m else zA
        zB_new = np.clip(zrB + yB / rB, lb, ub)
        if m:
            yA = yA + rA * (zrA - zA_new)
        yB = yB + rB * (zrB - zB_new)
        x, zA, zB = x_new, zA_new, zB_new
        if it % 10 == 0 or it == max_iter:
            Ax = A @ x if m else np.zeros(0)
            Px = Pmul(x)
            Aty = (A.T @ yA if m else 0.0) + yB
            rp = max(float(np.max(np.abs(Ax - zA))) if m else 0.0, float(np.max(np.abs(x - zB))))
            rd = float(np.max(np.abs(Px + qs + Aty)))
            scale_p = max(float(np.max(np.abs(Ax))) if m else 0.0, float(np.max(np.abs(x))),
                          float(np.max(np.abs(zA))) if m else 0.0, float(np.max(np.abs(zB))))
            scale_d = max(float(np.max(np.abs(Px))), float(np.max(np.abs(Aty))), float(np.max(np.abs(qs))))
            if rp <= eps_abs + eps_rel * scale_p and rd <= eps_abs + eps_rel * scale_d:
                status = "solved"
                break
            if adapt_every and it % adapt_every == 0:
                ratio = np.sqrt((rp / max(scale_p, 1e-30)) / max(rd / max(scale_d, 1e-30), 1e-30))
                if ratio > 5 or ratio < 0.2:
                    rA = np.clip(rA * ratio, 1e-6, 1e6)
                    rB = np.clip(rB * ratio, 1e-6, 1e6)
                    S = make(rA, rB)
    obj = float(0.5 * x @ (p_diag * x + W @ (W.T @ x)) + np.asarray(q) @ x)
    return QPResult(x, np.concatenate([yA, yB]) / c, status, it, rp, rd, obj)


def dense_portfolio_rows(n: int, groups: np.ndarray | None = None, group_cap: float | None = None,
                         exposures: np.ndarray | None = None, exp_lo: np.ndarray | None = None,
                         exp_hi: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Dense rows only (budget, group caps, exposure bounds), for solve_qp_lowrank."""
    rows, lo, hi = [np.ones((1, n))], [np.array([1.0])], [np.array([1.0])]
    if groups is not None and group_cap is not None:
        labels = [g for g in np.unique(groups) if not (isinstance(g, float) and np.isnan(g))]
        G = np.array([(groups == g).astype(float) for g in labels])
        if len(G):
            rows.append(G)
            lo.append(np.full(len(G), -INF))
            hi.append(np.full(len(G), group_cap))
    if exposures is not None:
        rows.append(np.asarray(exposures, dtype=float).T)
        lo.append(np.asarray(exp_lo, dtype=float))
        hi.append(np.asarray(exp_hi, dtype=float))
    return np.vstack(rows), np.concatenate(lo), np.concatenate(hi)


def portfolio_constraints(n: int, lb: float | np.ndarray = 0.0, ub: float | np.ndarray = 1.0,
                          groups: np.ndarray | None = None, group_cap: float | None = None,
                          exposures: np.ndarray | None = None, exp_lo: np.ndarray | None = None,
                          exp_hi: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rows (A, l, u) for: budget 1'w = 1; lb <= w <= ub; group sums <= group_cap;
    exp_lo <= E'w <= exp_hi for exposure columns E (n x m)."""
    rows, lo, hi = [np.ones((1, n))], [np.array([1.0])], [np.array([1.0])]
    rows.append(np.eye(n))
    lo.append(np.broadcast_to(lb, n).astype(float))
    hi.append(np.broadcast_to(ub, n).astype(float))
    if groups is not None and group_cap is not None:
        labels = [g for g in np.unique(groups) if not (isinstance(g, float) and np.isnan(g))]
        G = np.array([(groups == g).astype(float) for g in labels])
        if len(G):
            rows.append(G)
            lo.append(np.full(len(G), -INF))
            hi.append(np.full(len(G), group_cap))
    if exposures is not None:
        rows.append(np.asarray(exposures, dtype=float).T)
        lo.append(np.asarray(exp_lo, dtype=float))
        hi.append(np.asarray(exp_hi, dtype=float))
    return np.vstack(rows), np.concatenate(lo), np.concatenate(hi)
