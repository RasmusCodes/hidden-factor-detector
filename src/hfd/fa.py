"""Maximum-likelihood factor analysis by the EM algorithm (Rubin and Thayer 1982).

Model: x_t = mu + L f_t + e_t, f_t ~ N(0, I_k), e_t ~ N(0, Psi) with Psi diagonal, so
Sigma = L L' + Psi. Unlike PCA, factor analysis gives every variable its own noise variance
psi_i, so a variable with a lot of idiosyncratic noise does not pull a factor towards itself.

EM treats the factors as missing data. With beta = L' Sigma^-1 = (I + L'Psi^-1 L)^-1 L'Psi^-1:
  E-step:  E[f|x] = beta (x - mu),   E[f f'|x] summed over t / T = I - beta L + beta S beta'
  M-step:  L_new   = S beta' (I - beta L + beta S beta')^-1
           Psi_new = diag(S - L_new beta S)
The likelihood never decreases. Everything uses the Woodbury identity, so each step costs
O(N k^2 + N^2 k) and no N x N inverse is formed.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import linalg as la


@dataclass
class FAResult:
    loadings: np.ndarray        # N x k
    psi: np.ndarray             # N noise variances
    mean: np.ndarray
    loglik: float               # total log-likelihood at the optimum
    n_iter: int
    converged: bool
    history: list = field(default_factory=list)

    def covariance(self) -> np.ndarray:
        return la.factor_cov(self.loadings, np.ones(self.loadings.shape[1]), self.psi)

    def scores(self, X: np.ndarray) -> np.ndarray:
        """Posterior means of the factors (Bartlett-type regression scores E[f|x])."""
        L, psi = self.loadings, self.psi
        k = L.shape[1]
        Lp = L / psi[:, None]
        M = np.eye(k) + L.T @ Lp
        return la.cho_solve(la.cholesky(M), Lp.T @ (np.asarray(X) - self.mean).T).T


def gaussian_loglik(S: np.ndarray, Sigma: np.ndarray, T: int) -> float:
    """Total Gaussian log-likelihood of T observations with sample covariance S (ML, ddof=0)."""
    N = S.shape[0]
    Lc = la.cholesky(Sigma)
    logdet = 2.0 * float(np.sum(np.log(np.diag(Lc))))
    tr = float(np.trace(la.cho_solve(Lc, S)))
    return -0.5 * T * (N * math.log(2 * math.pi) + logdet + tr)


def factor_analysis(X: np.ndarray, k: int, method: str = "profile", tol: float = 1e-14,
                    max_iter: int = 20000, min_psi: float = 1e-6) -> FAResult:
    """ML factor analysis of a complete T x N data matrix with k factors.

    method="profile" (default): for fixed Psi the ML loadings are known in closed form,
        Psi^-1/2 S Psi^-1/2 = U diag(theta) U',  L = Psi^1/2 U_k diag(sqrt(max(theta_k - 1, 0))),
    then Psi <- diag(S - L L'). Every step keeps diag(L L' + Psi) = diag(S), and the iteration
    converges much faster than EM (the same scheme as scikit-learn's FactorAnalysis).
    method="em": the Rubin-Thayer EM algorithm described in the module docstring.
    Stopping rule: relative log-likelihood change below `tol`.
    """
    X = np.asarray(X, dtype=float)
    T, N = X.shape
    Xc, mu = la.center(X)
    S = Xc.T @ Xc / T                                   # ML covariance (ddof = 0)
    var = np.diag(S).copy()
    if method == "profile":
        return _fa_profile(S, var, mu, T, k, tol, max_iter, min_psi)
    if method != "em":
        raise ValueError(method)
    # initialise from PCA: loadings of the top k eigenvectors, noise = remaining variance
    lam, V = la.eigh(S)
    noise = max(float(np.mean(lam[k:])) if k < N else 0.0, 0.0)
    L = V[:, :k] * np.sqrt(np.clip(lam[:k] - noise, 1e-12, None))
    psi = np.clip(var - np.sum(L * L, axis=1), min_psi * var, None)
    prev = -np.inf
    history = []
    converged = False
    it = 0
    for it in range(1, max_iter + 1):
        Lp = L / psi[:, None]                            # Psi^-1 L
        M = np.eye(k) + L.T @ Lp
        Lm = la.cholesky(M)
        beta = la.cho_solve(Lm, Lp.T)                    # k x N, = L' Sigma^-1
        SB = S @ beta.T                                  # N x k
        Ezz = np.eye(k) - beta @ L + beta @ SB
        L = la.cho_solve(la.cholesky(0.5 * (Ezz + Ezz.T)), SB.T).T
        psi = np.clip(var - np.sum(L * SB, axis=1), min_psi * var, None)
        ll = gaussian_loglik(S, la.factor_cov(L, np.ones(k), psi), T)
        history.append(ll)
        if abs(ll - prev) <= tol * (1.0 + abs(ll)):
            converged = True
            break
        prev = ll
    return FAResult(L, psi, mu, history[-1], it, converged, history)


def _fa_profile(S, var, mu, T, k, tol, max_iter, min_psi) -> FAResult:
    N = S.shape[0]
    psi = 0.5 * var                                      # common starting point
    prev = -np.inf
    history = []
    converged = False
    L = np.zeros((N, k))
    it = 0
    for it in range(1, max_iter + 1):
        sp = np.sqrt(psi)
        Ss = S / np.outer(sp, sp)
        theta, U = la.eigh(Ss)
        L = (U[:, :k] * np.sqrt(np.clip(theta[:k] - 1.0, 0.0, None))) * sp[:, None]
        # log-likelihood at (L, psi) from theta: Psi^-1/2 Sigma Psi^-1/2 has eigenvalues
        # max(theta_j, 1) (j <= k) and 1 (j > k) on the same eigenvectors as Psi^-1/2 S Psi^-1/2, so
        # log det Sigma = sum log psi + sum_{j<=k} log max(theta_j, 1) and
        # tr(Sigma^-1 S) = sum_{j<=k} min(theta_j, 1) + sum_{j>k} theta_j
        ll = -0.5 * T * (N * math.log(2 * math.pi) + float(np.sum(np.log(psi)))
                         + float(np.sum(np.log(np.maximum(theta[:k], 1.0))))
                         + float(np.sum(np.minimum(theta[:k], 1.0))) + float(np.sum(theta[k:])))
        history.append(ll)
        if abs(ll - prev) <= tol * (1.0 + abs(ll)):
            converged = True
            break
        prev = ll
        psi = np.clip(var - np.sum(L * L, axis=1), min_psi * var, None)
    # report the exact likelihood of the final parameters
    ll = gaussian_loglik(S, la.factor_cov(L, np.ones(k), psi), T)
    return FAResult(L, psi, mu, ll, it, converged, history)
