"""Principal component analysis built on hfd.linalg.

For a T x N return matrix X (rows = dates, columns = assets):

    S = Xc' Xc / (T - 1) = V diag(lambda) V'          (covariance PCA)
    R = D^-1/2 S D^-1/2 = V diag(lambda) V'           (correlation PCA, standardize=True)

- eigenvalues lambda_j = variance of the j-th principal component (descending);
- explained variance ratio = lambda_j / sum(lambda);
- components V[:, j] = weights of the j-th principal portfolio (unit length);
- loadings L = V diag(sqrt(lambda)): for correlation PCA, L[i, j] is the correlation between
  asset i and PC j, so sum_j L[i, j]^2 = 1 over all components ("communality");
- scores F = Z V where Z is the centred (standardised) data: the PC time series, uncorrelated,
  with variances lambda_j.

Sign convention: each component is flipped so that its loadings sum to a positive number (the
first component then reads as "the market goes up"); ties are broken by the largest |loading|.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import linalg as la


def sign_convention(V: np.ndarray) -> np.ndarray:
    """Flip columns of V so that sum(V[:, j]) > 0 (or the largest |entry| > 0 if the sum ~ 0)."""
    V = np.array(V, dtype=float, copy=True)
    for j in range(V.shape[1]):
        s = V[:, j].sum()
        if abs(s) < 1e-12 * max(1.0, np.abs(V[:, j]).sum()):
            s = V[np.argmax(np.abs(V[:, j])), j]
        if s < 0:
            V[:, j] = -V[:, j]
    return V


@dataclass
class PCAResult:
    eigenvalues: np.ndarray          # all eigenvalues of S (or R), descending
    components: np.ndarray           # N x k eigenvectors (columns)
    mean: np.ndarray                 # column means used for centring
    scale: np.ndarray                # column scales (1 for covariance PCA)
    standardize: bool
    n_obs: int
    total_var: np.ndarray            # diagonal of S (or R) in the units of the fit

    @property
    def k(self) -> int:
        return self.components.shape[1]

    @property
    def explained_variance_ratio(self) -> np.ndarray:
        total = self.eigenvalues.sum()
        return self.eigenvalues[: self.k] / total

    @property
    def cumulative_explained(self) -> np.ndarray:
        return np.cumsum(self.explained_variance_ratio)

    @property
    def loadings(self) -> np.ndarray:
        """N x k: V * sqrt(lambda). Correlations between assets and PCs for correlation PCA."""
        return self.components * np.sqrt(np.clip(self.eigenvalues[: self.k], 0, None))

    def transform(self, X: np.ndarray) -> np.ndarray:
        """Scores of new data: ((X - mean) / scale) V."""
        Z = (np.asarray(X, dtype=float) - self.mean) / self.scale
        return Z @ self.components

    def inverse_transform(self, F: np.ndarray) -> np.ndarray:
        return (F @ self.components.T) * self.scale + self.mean

    def reconstruction_error(self, X: np.ndarray) -> float:
        """Mean squared error of the rank-k reconstruction, in the (standardised) units of the fit."""
        Z = (np.asarray(X, dtype=float) - self.mean) / self.scale
        R = Z - (Z @ self.components) @ self.components.T
        return float(np.mean(R * R))

    def residual_variances(self) -> np.ndarray:
        """Diagonal of S - V_k Lambda_k V_k' (specific variances of the k-factor model, >= tiny)."""
        lam = self.eigenvalues[: self.k]
        total = self.total_var
        common = np.sum(self.components ** 2 * lam, axis=1)
        return np.clip(total - common, 1e-12 * max(total.max(), 1e-300), None)

    def factor_covariance(self, scale_back: bool = True) -> np.ndarray:
        """Covariance implied by the k-factor model V L V' + diag(resid), in original units."""
        S = la.factor_cov(self.components, self.eigenvalues[: self.k], self.residual_variances())
        if scale_back and self.standardize:
            S = S * np.outer(self.scale, self.scale)
        return S


def fit_pca(X: np.ndarray, n_components: int | None = None, standardize: bool = False,
            method: str = "auto", ddof: int = 1) -> PCAResult:
    """Fit PCA to a complete T x N data matrix.

    method:
      "eigh"  eigen-decomposition of the N x N covariance/correlation matrix;
      "dual"  eigen-decomposition of the T x T Gram matrix Z Z' (cheaper when T < N); the
              asset-space eigenvectors are recovered as V = Z' U / sqrt((T-1) lambda);
      "svd"   SVD of the centred data matrix (most accurate);
      "auto"  "dual" if T < N else "eigh".
    """
    X = np.asarray(X, dtype=float)
    if np.isnan(X).any():
        raise ValueError("fit_pca needs complete data (no NaN); drop or fill first")
    T, N = X.shape
    Xc, mu = la.center(X)
    if standardize:
        sd = np.sqrt(np.sum(Xc * Xc, axis=0) / (T - ddof))
        if np.any(sd <= 0):
            raise ValueError("a column has zero variance")
        Z = Xc / sd
    else:
        sd = np.ones(N)
        Z = Xc
    kmax = min(T - ddof, N) if ddof else min(T, N)
    k = kmax if n_components is None else min(n_components, kmax)
    if method == "auto":
        method = "dual" if T < N else "eigh"
    if method == "eigh":
        S = Z.T @ Z / (T - ddof)
        lam, V = la.eigh(0.5 * (S + S.T))
    elif method == "dual":
        G = Z @ Z.T / (T - ddof)
        lam_t, U = la.eigh(0.5 * (G + G.T))
        r = int(np.sum(lam_t > lam_t[0] * 1e-12))
        lam = np.zeros(N)
        lam[: min(r, N)] = lam_t[: min(r, N)]
        V = Z.T @ U[:, :r] / np.sqrt((T - ddof) * lam_t[:r])
        if V.shape[1] < k:
            k = V.shape[1]
    elif method == "svd":
        _, s, Vt = la.svd(Z)
        lam = np.zeros(N)
        lam[: s.size] = s * s / (T - ddof)
        V = Vt.T
    else:
        raise ValueError(f"unknown method {method}")
    lam = np.clip(lam, 0.0, None)
    V = sign_convention(V[:, :k])
    return PCAResult(eigenvalues=lam, components=V, mean=mu, scale=sd, standardize=standardize, n_obs=T,
                     total_var=np.sum(Z * Z, axis=0) / (T - ddof))


def pca_from_cov(S: np.ndarray, n_components: int | None = None, correlation: bool = False) -> PCAResult:
    """PCA of a given covariance matrix (e.g. an EWMA or shrunk estimate)."""
    S = np.asarray(S, dtype=float)
    N = S.shape[0]
    if correlation:
        R, sd = la.cov_to_corr(S)
    else:
        R, sd = S, np.ones(N)
    lam, V = la.eigh(R)
    lam = np.clip(lam, 0.0, None)
    k = N if n_components is None else min(n_components, N)
    return PCAResult(eigenvalues=lam, components=sign_convention(V[:, :k]), mean=np.zeros(N), scale=sd,
                     standardize=correlation, n_obs=0, total_var=np.diag(R).copy())


def gmv_weights_factor(V: np.ndarray, lam: np.ndarray, spec: np.ndarray) -> np.ndarray:
    """Unconstrained global-minimum-variance weights for Sigma = V diag(lam) V' + diag(spec).

    Uses the Woodbury identity Sigma^-1 = D^-1 - D^-1 V (diag(1/lam) + V'D^-1 V)^-1 V' D^-1, so the
    cost is O(N k^2) instead of O(N^3).
    """
    dinv = 1.0 / spec
    ones = np.ones(V.shape[0])
    if V.shape[1] == 0:
        x = dinv
    else:
        DV = V * dinv[:, None]
        M = np.diag(1.0 / lam) + V.T @ DV
        x = dinv * ones - DV @ la.cho_solve(la.cholesky(M), DV.T @ ones)
    return x / x.sum()


def factor_logdet_and_solve(V: np.ndarray, lam: np.ndarray, spec: np.ndarray, Y: np.ndarray) -> tuple[float, np.ndarray]:
    """log det Sigma and Sigma^-1 Y for the factor covariance (matrix determinant lemma + Woodbury)."""
    dinv = 1.0 / spec
    logdet = float(np.sum(np.log(spec)))
    if V.shape[1] == 0:
        return logdet, Y * (dinv[:, None] if Y.ndim == 2 else dinv)
    DV = V * dinv[:, None]
    M = np.diag(1.0 / lam) + V.T @ DV
    Lm = la.cholesky(M)
    logdet += 2.0 * float(np.sum(np.log(np.diag(Lm)))) + float(np.sum(np.log(lam)))
    DY = Y * (dinv[:, None] if Y.ndim == 2 else dinv)
    return logdet, DY - DV @ la.cho_solve(Lm, V.T @ DY)
