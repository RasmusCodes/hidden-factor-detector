"""Bayesian factor analysis with the multiplicative gamma process shrinkage prior.

Model (Bhattacharya and Dunson 2011, "Sparse Bayesian infinite factor models"):
    z_t = Lambda eta_t + e_t,  eta_t ~ N(0, I_K),  e_t ~ N(0, diag(sigma_j^2))
    lambda_jh | phi_jh, tau_h ~ N(0, 1 / (phi_jh tau_h))
    phi_jh ~ Gamma(nu/2, nu/2)                  (local, per-loading shrinkage)
    tau_h = prod_{l <= h} delta_l,  delta_1 ~ Gamma(a1, 1),  delta_l ~ Gamma(a2, 1)  (l >= 2)
    sigma_j^-2 ~ Gamma(a_sigma, b_sigma)

With a2 > 1 the precisions tau_h grow stochastically with h, so later columns of Lambda are
shrunk harder and harder towards zero. The number of columns that carry real signal is then
learned from the data instead of being fixed: K is only an upper bound. All full conditionals are
conjugate, so the sampler is a plain Gibbs sampler (five blocks, below). The loadings themselves are
not identified (any rotation fits equally well), but rotation-invariant quantities are: the
covariance Omega = Lambda Lambda' + Sigma, and, thanks to the ordering the prior imposes, the share
of loading variance per column, which defines the effective number of factors.

The data are standardised first, so the defaults of the paper (nu = 3, a1 = 2.1, a2 = 3.1,
a_sigma = 1, b_sigma = 0.3) apply.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import linalg as la


@dataclass
class BFAResult:
    omega_mean: np.ndarray            # posterior mean of Lambda Lambda' + Sigma (standardised units)
    column_share: np.ndarray          # posterior mean share of loading variance per column (K)
    k_eff_draws: np.ndarray           # effective number of factors per stored draw
    k_eff: int                        # posterior median of k_eff_draws
    sigma2_mean: np.ndarray           # posterior mean idiosyncratic variances
    n_draws: int
    threshold: float


def bayesian_factor_analysis(X: np.ndarray, kmax: int = 25, n_iter: int = 3000, burn: int = 1000,
                             thin: int = 5, seed: int = 0, nu: float = 3.0, a1: float = 2.1, a2: float = 3.1,
                             a_sigma: float = 1.0, b_sigma: float = 0.3,
                             share_threshold: float = 0.01) -> BFAResult:
    X = np.asarray(X, dtype=float)
    T, N = X.shape
    Xc, _ = la.center(X)
    Z = Xc / np.sqrt(np.sum(Xc * Xc, axis=0) / (T - 1))
    K = kmax
    rng = np.random.default_rng(seed)

    # start from PCA (columns ordered by variance, as the MGP prior expects); starting from zero
    # loadings lets factors settle in arbitrary columns and the chain then mixes very slowly
    S = Z.T @ Z / (T - 1)
    lam0, V0 = la.eigh(S)
    kk = min(K, N)
    noise0 = max(float(np.mean(lam0[kk:])) if kk < N else 0.0, 1e-3)
    Lam = np.zeros((N, K))
    Lam[:, :kk] = V0[:, :kk] * np.sqrt(np.clip(lam0[:kk] - noise0, 0.0, None))
    prec = 1.0 / np.clip(1.0 - np.sum(Lam * Lam, axis=1), 0.05, None)  # sigma_j^-2
    phi = rng.gamma(nu / 2, 2 / nu, size=(N, K))
    delta = np.concatenate([[rng.gamma(a1, 1.0)], rng.gamma(a2, 1.0, size=K - 1)])
    tau = np.cumprod(delta)
    ZtZ_diag = np.sum(Z * Z, axis=0)

    omega_sum = np.zeros((N, N))
    share_sum = np.zeros(K)
    sig_sum = np.zeros(N)
    keff = []
    n_store = 0
    eyeK = np.eye(K)
    for it in range(n_iter):
        # 1. factors: eta_t | . ~ N(P^-1 Lambda' Sigma^-1 z_t, P^-1), P = I + Lambda' Sigma^-1 Lambda
        LtS = Lam.T * prec                               # K x N
        P = eyeK + LtS @ Lam
        Lp = la.cholesky(0.5 * (P + P.T))
        mean = la.cho_solve(Lp, LtS @ Z.T)               # K x T
        eta = (mean + la.solve_triangular(Lp, rng.standard_normal((K, T)), lower=True, trans=True)).T

        # 2. loadings, row by row (vectorised over rows):
        #    lambda_j | . ~ N(Q_j^-1 sigma_j^-2 eta' z_j, Q_j^-1), Q_j = diag(phi_j tau) + sigma_j^-2 eta'eta
        EtE = eta.T @ eta
        Q = prec[:, None, None] * EtE[None, :, :]
        idx = np.arange(K)
        Q[:, idx, idx] += phi * tau[None, :]
        Lq = la.cholesky_batched(Q)
        rhs = prec[:, None] * (Z.T @ eta)                # N x K
        mean_l = la.cho_solve_batched(Lq, rhs)
        Lam = mean_l + la.solve_lower_t_batched(Lq, rng.standard_normal((N, K)))

        # 3. idiosyncratic precisions
        resid_ss = ZtZ_diag - 2 * np.sum(Lam * (Z.T @ eta), axis=1) + np.sum((Lam @ EtE) * Lam, axis=1)
        resid_ss = np.maximum(resid_ss, 1e-12)
        prec = rng.gamma(a_sigma + 0.5 * T, 1.0 / (b_sigma + 0.5 * resid_ss))

        # 4. local shrinkage
        Lam2 = Lam * Lam
        phi = rng.gamma((nu + 1) / 2, 1.0 / (0.5 * (nu + tau[None, :] * Lam2)))

        # 5. global shrinkage, one delta_h at a time (tau recomputed after each update)
        col = np.sum(phi * Lam2, axis=0)                 # sum_j phi_jh lambda_jh^2
        for h in range(K):
            tau_excl = tau / delta[h]                    # prod_{l<=m, l!=h} delta_l for m >= h
            shape = (a1 if h == 0 else a2) + 0.5 * N * (K - h)
            rate = 1.0 + 0.5 * float(np.sum(tau_excl[h:] * col[h:]))
            delta[h] = rng.gamma(shape, 1.0 / rate)
            tau = np.cumprod(delta)

        if it >= burn and (it - burn) % thin == 0:
            sig2 = 1.0 / prec
            omega_sum += Lam @ Lam.T
            omega_sum[np.diag_indices(N)] += sig2
            v = np.sum(Lam * Lam, axis=0)
            sh = v / v.sum() if v.sum() > 0 else np.zeros(K)
            share_sum += sh
            sig_sum += sig2
            keff.append(int(np.sum(sh > share_threshold)))
            n_store += 1
    keff = np.array(keff)
    return BFAResult(omega_mean=omega_sum / n_store, column_share=share_sum / n_store, k_eff_draws=keff,
                     k_eff=int(np.median(keff)), sigma2_mean=sig_sum / n_store, n_draws=n_store,
                     threshold=share_threshold)
