"""How many factors? Criteria for the number of common factors in a T x N panel.

All functions take eigenvalues in DESCENDING order of the sample correlation matrix (or of the
covariance of standardised data) unless stated otherwise.

- Marchenko-Pastur edge: under pure noise with variance sigma^2 and N/T -> q, the eigenvalues of
  the sample correlation matrix fill [sigma^2 (1-sqrt q)^2, sigma^2 (1+sqrt q)^2]. Eigenvalues
  above the upper edge are "signal" (random-matrix theory; Laloux et al. 1999).
- Bai-Ng (2002) information criteria: minimise ln V(k) + k g(N, T), V(k) = mean squared residual
  of a k-factor PCA fit.
- Ahn-Horenstein (2013): maximise the eigenvalue ratio mu_k / mu_{k+1} (ER) or the growth ratio
  of the residual variance (GR), with a mock eigenvalue that allows k = 0.
- Onatski (2010): edge-distribution estimator, separates spikes from the bulk using the
  Tracy-Widom-type spacing of the largest noise eigenvalues.
- Horn's parallel analysis: compare each eigenvalue with the same-rank eigenvalue of data whose
  columns were independently permuted (destroys cross-correlation, keeps marginals).
- Kaiser: eigenvalues above 1 (a variable's worth of variance).
"""
from __future__ import annotations

import math

import numpy as np

from . import linalg as la


def mp_edge(N: int, T: int, sigma2: float = 1.0) -> float:
    q = N / T
    return sigma2 * (1.0 + math.sqrt(q)) ** 2


def mp_count(eigs: np.ndarray, N: int, T: int, sigma2: float = 1.0) -> int:
    return int(np.sum(np.asarray(eigs) > mp_edge(N, T, sigma2)))


def _residual_var(eigs: np.ndarray, kmax: int) -> np.ndarray:
    """V(k) proportional to sum_{j>k} lambda_j for k = 0..kmax+1."""
    lam = np.asarray(eigs, dtype=float)
    tail = np.cumsum(lam[::-1])[::-1]                 # tail[k] = sum_{j>=k} lam_j (0-based)
    out = np.empty(kmax + 2)
    for k in range(kmax + 2):
        out[k] = tail[k] if k < lam.size else 0.0
    return out


def bai_ng(eigs: np.ndarray, N: int, T: int, kmax: int = 20, criterion: str = "ICp2") -> int:
    """Bai-Ng (2002) estimate of the number of factors (k in 0..kmax)."""
    V = _residual_var(eigs, kmax)[: kmax + 1] / N
    NT, NpT = N * T, N + T
    c2 = min(N, T)
    k = np.arange(kmax + 1)
    if criterion == "ICp1":
        pen = k * (NpT / NT) * math.log(NT / NpT)
    elif criterion == "ICp2":
        pen = k * (NpT / NT) * math.log(c2)
    elif criterion == "ICp3":
        pen = k * math.log(c2) / c2
    else:
        raise ValueError(criterion)
    with np.errstate(divide="ignore"):
        ic = np.log(V) + pen
    return int(np.argmin(ic))


def ahn_horenstein(eigs: np.ndarray, N: int, T: int, kmax: int = 20) -> tuple[int, int]:
    """Ahn-Horenstein (2013) (ER, GR) estimates, k in 0..kmax."""
    m = min(N, T)
    lam = np.asarray(eigs, dtype=float)[:m]
    lam = np.clip(lam, 0.0, None)
    V = _residual_var(lam, kmax + 1)                  # V[k] = sum_{j>k} (0-based tail from index k)
    mock = V[0] / math.log(m)
    mu = np.concatenate([[mock], lam])                # mu[0] = mock, mu[k] = lambda_k (1-based)
    er = mu[: kmax + 1] / mu[1: kmax + 2]
    # GR(k) = ln(1 + mu*_k) / ln(1 + mu*_{k+1}), mu*_k = mu_k / V(k)   (V(k) = sum_{j>k} mu_j)
    Vk = np.concatenate([[V[0] + mock], V])           # Vk[k] = sum_{j>=k+1} mu_j for k>=0 incl. mock
    star = mu[: kmax + 2] / Vk[1: kmax + 3]
    gr = np.log1p(star[: kmax + 1]) / np.log1p(star[1: kmax + 2])
    return int(np.argmax(er)), int(np.argmax(gr))


def onatski(eigs: np.ndarray, kmax: int = 20, max_iter: int = 20) -> int:
    """Onatski (2010) edge-distribution estimator."""
    lam = np.asarray(eigs, dtype=float)
    if lam.size < kmax + 6:
        raise ValueError("need at least kmax + 6 eigenvalues")
    j = kmax + 1
    k_hat = 0
    for _ in range(max_iter):
        idx = np.arange(j, j + 5)                    # 1-based ranks j..j+4
        y = lam[idx - 1]
        x = (idx - 1.0) ** (2.0 / 3.0)
        xc = x - x.mean()
        beta = float(xc @ (y - y.mean()) / (xc @ xc))
        delta = 2.0 * abs(beta)
        gaps = lam[:kmax] - lam[1: kmax + 1]
        cand = np.where(gaps >= delta)[0]
        new_k = int(cand.max() + 1) if cand.size else 0
        if new_k == k_hat and _ > 0:
            break
        k_hat = new_k
        j = k_hat + 1
    return k_hat


def kaiser(eigs: np.ndarray) -> int:
    return int(np.sum(np.asarray(eigs) > 1.0))


def standardize(X: np.ndarray, ddof: int = 1) -> np.ndarray:
    Xc, _ = la.center(X)
    sd = np.sqrt(np.sum(Xc * Xc, axis=0) / (X.shape[0] - ddof))
    return Xc / sd


def corr_eigenvalues(X: np.ndarray, standardized: bool = False) -> np.ndarray:
    """Eigenvalues of the sample correlation matrix (descending, length N), via the smaller Gram."""
    Z = X if standardized else standardize(X)
    T, N = Z.shape
    if T - 1 < N:
        lam_t = la.eigvalsh(Z @ Z.T / (T - 1))
        out = np.zeros(N)
        out[: lam_t.size] = np.clip(lam_t, 0, None)
        return out
    return np.clip(la.eigvalsh(Z.T @ Z / (T - 1)), 0, None)


def parallel_analysis(X: np.ndarray, n_perm: int = 20, quantile: float = 0.95, seed: int = 0,
                      kmax: int | None = None) -> tuple[int, np.ndarray]:
    """Horn's parallel analysis. Returns (count, threshold eigenvalues by rank).

    The count is the number of LEADING eigenvalues that exceed the permutation quantile of the
    same rank (counting stops at the first failure).
    """
    Z = standardize(X)
    rng = np.random.default_rng(seed)
    perm_eigs = []
    for _ in range(n_perm):
        P = rng.permuted(Z, axis=0)                  # each column shuffled independently
        perm_eigs.append(corr_eigenvalues(P))
    thr = np.quantile(np.array(perm_eigs), quantile, axis=0)
    eigs = corr_eigenvalues(Z, standardized=True)
    limit = len(eigs) if kmax is None else kmax
    count = 0
    for j in range(limit):
        if eigs[j] > thr[j]:
            count += 1
        else:
            break
    return count, thr


def all_criteria(X: np.ndarray, kmax: int = 20, n_perm: int = 20, seed: int = 0) -> dict:
    """Every criterion on one complete T x N window (correlation scale)."""
    T, N = X.shape
    eigs = corr_eigenvalues(X)
    er, gr = ahn_horenstein(eigs, N, T, kmax)
    out = {
        "N": N, "T": T,
        "MP": mp_count(eigs, N, T),
        "BN_ICp2": bai_ng(eigs, N, T, kmax, "ICp2"),
        "BN_ICp1": bai_ng(eigs, N, T, kmax, "ICp1"),
        "ER": er, "GR": gr,
        "Kaiser": kaiser(eigs),
        "lambda1_share": float(eigs[0] / eigs.sum()),
    }
    try:
        out["Onatski"] = onatski(eigs, kmax)
    except ValueError:
        out["Onatski"] = np.nan
    if n_perm:
        out["PA"] = parallel_analysis(X, n_perm=n_perm, seed=seed, kmax=max(kmax, 60))[0]
    out["eigs"] = eigs
    return out
