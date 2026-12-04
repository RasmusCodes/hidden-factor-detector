"""From-scratch numerical linear algebra used by every other module.

Only elementary array arithmetic from numpy is used (products, sums, slicing). No call to
numpy.linalg, scipy.linalg or scikit-learn happens here; the unit tests compare every routine with
those libraries.

Contents
--------
Covariance:      center, sample_cov, ewma_cov, cov_to_corr, ledoit_wolf, factor_cov
Triangular:      cholesky, cholesky_batched, solve_triangular, cho_solve, logdet_spd, inv_spd
Orthogonal:      householder_qr, lstsq
Symmetric eigen: tridiagonalize, tridiagonal_eigh, eigh, eigvalsh, jacobi_eigh, top_eigh
SVD:             svd (QR + one-sided Jacobi), svd_gram (via the smaller Gram matrix)
Subspaces:       orthogonal_procrustes, principal_angles, subspace_similarity

Conventions: eigenvalues are returned in DESCENDING order with eigenvectors as COLUMNS. Signs of
eigen/singular vectors are arbitrary; callers that need a convention apply one (see hfd.pca).
"""
from __future__ import annotations

import math

import numpy as np

EPS = np.finfo(float).eps


class LinAlgError(ValueError):
    """Raised when a decomposition cannot be computed (e.g. matrix not positive definite)."""


# ---------------------------------------------------------------------------------------------
# Covariance estimators
# ---------------------------------------------------------------------------------------------

def center(X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return (X - column means, column means)."""
    X = np.asarray(X, dtype=float)
    mu = X.sum(axis=0) / X.shape[0]
    return X - mu, mu


def sample_cov(X: np.ndarray, ddof: int = 1) -> np.ndarray:
    """Sample covariance of the columns of X (T observations x N variables).

    S = (X - 1 mu')' (X - 1 mu') / (T - ddof). ddof=1 gives the unbiased estimator.
    """
    Xc, _ = center(X)
    T = Xc.shape[0]
    if T - ddof <= 0:
        raise LinAlgError("not enough observations for the requested ddof")
    S = Xc.T @ Xc / (T - ddof)
    return 0.5 * (S + S.T)


def ewma_cov(X: np.ndarray, halflife: float | None = None, lam: float | None = None,
             demean: bool = True) -> np.ndarray:
    """Exponentially weighted covariance (most recent row = largest weight).

    Weight of the observation s periods before the last one: lam**s, with lam = 0.5**(1/halflife)
    if a half-life is given. Weights are normalised to sum to one; the mean (if demean) uses the
    same weights. The result is the weighted second moment around that mean (no small-sample
    correction), the convention of RiskMetrics and of Kritzman et al. (2011).
    """
    X = np.asarray(X, dtype=float)
    T = X.shape[0]
    if lam is None:
        if halflife is None:
            raise ValueError("give halflife or lam")
        lam = 0.5 ** (1.0 / halflife)
    w = lam ** np.arange(T - 1, -1, -1, dtype=float)
    w /= w.sum()
    mu = w @ X if demean else np.zeros(X.shape[1])
    Xc = X - mu
    S = (Xc * w[:, None]).T @ Xc
    return 0.5 * (S + S.T)


def cov_to_corr(S: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Correlation matrix and standard deviations from a covariance matrix."""
    S = np.asarray(S, dtype=float)
    sd = np.sqrt(np.diag(S))
    if np.any(sd <= 0):
        raise LinAlgError("zero or negative variance on the diagonal")
    R = S / np.outer(sd, sd)
    np.fill_diagonal(R, 1.0)
    return 0.5 * (R + R.T), sd


def ledoit_wolf(X: np.ndarray) -> tuple[np.ndarray, float]:
    """Ledoit-Wolf (2004) linear shrinkage of the covariance towards mu*I.

    Uses the maximum-likelihood sample covariance S (divide by T) of demeaned data, target
    mu*I with mu = tr(S)/N, and the optimal intensity delta = min(b2, d2)/d2 where
    d2 = ||S - mu I||_F^2 / N and b2 = (1/T^2) sum_t ||x_t x_t' - S||_F^2 / N.
    Returns (shrunk covariance, delta). Same estimator as sklearn.covariance.LedoitWolf.
    """
    Xc, _ = center(X)
    T, N = Xc.shape
    if N == 1:
        return np.atleast_2d(Xc.T @ Xc / T), 0.0
    S = Xc.T @ Xc / T
    mu = np.trace(S) / N
    d2 = (np.sum(S * S) - 2.0 * mu * np.trace(S) + N * mu * mu) / N
    # sum_t ||x_t x_t'||_F^2 = sum_t (x_t'x_t)^2 ; cross term gives T * ||S||_F^2
    sq = np.sum(Xc * Xc, axis=1)
    b2 = (np.sum(sq * sq) / T - np.sum(S * S)) / (T * N)
    b2 = min(b2, d2)
    delta = 0.0 if d2 == 0 else b2 / d2
    shrunk = (1.0 - delta) * S
    shrunk[np.diag_indices(N)] += delta * mu
    return shrunk, float(delta)


def factor_cov(V: np.ndarray, lam: np.ndarray, spec: np.ndarray) -> np.ndarray:
    """Dense factor-model covariance V diag(lam) V' + diag(spec)."""
    S = (V * lam) @ V.T
    S[np.diag_indices_from(S)] += spec
    return S


# ---------------------------------------------------------------------------------------------
# Triangular factorisations and solves
# ---------------------------------------------------------------------------------------------

def cholesky(A: np.ndarray) -> np.ndarray:
    """Lower-triangular L with A = L L' (left-looking column algorithm).

    Each column j uses the already-computed columns 0..j-1:
        L[j, j]   = sqrt(A[j, j] - sum_k L[j, k]^2)
        L[i>j, j] = (A[i, j] - sum_k L[i, k] L[j, k]) / L[j, j]
    """
    A = np.asarray(A, dtype=float)
    n = A.shape[0]
    if A.shape != (n, n):
        raise LinAlgError("matrix must be square")
    L = np.zeros_like(A)
    for j in range(n):
        row = L[j, :j]
        d = A[j, j] - row @ row
        if not d > 0.0:
            raise LinAlgError(f"matrix is not positive definite (pivot {j}: {d:.3e})")
        ljj = math.sqrt(d)
        L[j, j] = ljj
        if j + 1 < n:
            L[j + 1:, j] = (A[j + 1:, j] - L[j + 1:, :j] @ row) / ljj
    return L


def cholesky_batched(A: np.ndarray) -> np.ndarray:
    """Cholesky factors of a stack of SPD matrices A[b] (shape B x k x k), vectorised over B."""
    A = np.asarray(A, dtype=float)
    B, k, _ = A.shape
    L = np.zeros_like(A)
    for j in range(k):
        row = L[:, j, :j]                                   # B x j
        d = A[:, j, j] - np.einsum("bi,bi->b", row, row)
        if np.any(d <= 0):
            raise LinAlgError("a matrix in the batch is not positive definite")
        ljj = np.sqrt(d)
        L[:, j, j] = ljj
        if j + 1 < k:
            L[:, j + 1:, j] = (A[:, j + 1:, j] - np.einsum("bij,bj->bi", L[:, j + 1:, :j], row)) / ljj[:, None]
    return L


def cho_solve_batched(L: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Solve A[i] x[i] = b[i] for a stack of Cholesky factors L (B x k x k) and b (B x k)."""
    B, k, _ = L.shape
    y = b.astype(float).copy()
    for i in range(k):                                   # forward: L y = b
        if i:
            y[:, i] -= np.einsum("bj,bj->b", L[:, i, :i], y[:, :i])
        y[:, i] /= L[:, i, i]
    x = y
    for i in range(k - 1, -1, -1):                       # backward: L' x = y
        if i + 1 < k:
            x[:, i] -= np.einsum("bj,bj->b", L[:, i + 1:, i], x[:, i + 1:])
        x[:, i] /= L[:, i, i]
    return x


def solve_lower_t_batched(L: np.ndarray, z: np.ndarray) -> np.ndarray:
    """Solve L[i]' x[i] = z[i] (back substitution with the transposed factor), batched."""
    B, k, _ = L.shape
    x = z.astype(float).copy()
    for i in range(k - 1, -1, -1):
        if i + 1 < k:
            x[:, i] -= np.einsum("bj,bj->b", L[:, i + 1:, i], x[:, i + 1:])
        x[:, i] /= L[:, i, i]
    return x


def solve_triangular(L: np.ndarray, B: np.ndarray, lower: bool = True, trans: bool = False) -> np.ndarray:
    """Solve L x = B (or L' x = B if trans) for triangular L by substitution.

    B may be a vector or a matrix of right-hand sides (solved column-wise in one pass).
    """
    L = np.asarray(L, dtype=float)
    B = np.asarray(B, dtype=float)
    vec = B.ndim == 1
    X = (B[:, None] if vec else B).copy()
    n = L.shape[0]
    M = L.T if trans else L
    is_lower = lower != trans
    rng = range(n) if is_lower else range(n - 1, -1, -1)
    for i in rng:
        if is_lower:
            if i:
                X[i] -= M[i, :i] @ X[:i]
        else:
            if i + 1 < n:
                X[i] -= M[i, i + 1:] @ X[i + 1:]
        X[i] /= M[i, i]
    return X[:, 0] if vec else X


def cho_solve(L: np.ndarray, B: np.ndarray) -> np.ndarray:
    """Solve A x = B given the Cholesky factor L of A."""
    return solve_triangular(L, solve_triangular(L, B, lower=True), lower=True, trans=True)


def logdet_spd(A: np.ndarray) -> float:
    """log det A for symmetric positive definite A, via Cholesky."""
    L = cholesky(A)
    return 2.0 * float(np.sum(np.log(np.diag(L))))


def inv_spd(A: np.ndarray) -> np.ndarray:
    """Inverse of an SPD matrix via Cholesky (symmetrised)."""
    n = A.shape[0]
    X = cho_solve(cholesky(A), np.eye(n))
    return 0.5 * (X + X.T)


# ---------------------------------------------------------------------------------------------
# Householder QR and least squares
# ---------------------------------------------------------------------------------------------

def _householder_vector(x: np.ndarray) -> tuple[np.ndarray, float]:
    """v (v[0] = 1) and beta with (I - beta v v') x = -sign(x0) ||x|| e1."""
    alpha = math.sqrt(float(x @ x))
    v = x.astype(float).copy()
    if alpha == 0.0:
        return v * 0.0, 0.0
    sign = 1.0 if x[0] >= 0 else -1.0
    v[0] = x[0] + sign * alpha
    v0 = v[0]
    v /= v0
    beta = 2.0 / float(v @ v)
    return v, beta


def householder_qr(A: np.ndarray, positive_diagonal: bool = True) -> tuple[np.ndarray, np.ndarray]:
    """Reduced QR decomposition A = Q R of an m x n matrix (m >= n) by Householder reflections.

    Reflector k zeroes R[k+1:, k]. Q is accumulated by applying the reflectors in reverse order to
    the first n columns of the identity. With positive_diagonal the signs are fixed so that
    diag(R) >= 0, which makes the factorisation unique for full-column-rank A.
    """
    A = np.asarray(A, dtype=float)
    m, n = A.shape
    if m < n:
        raise LinAlgError("householder_qr expects m >= n (transpose wide matrices)")
    R = A.copy()
    vs, betas = [], []
    for k in range(n):
        v, beta = _householder_vector(R[k:, k])
        vs.append(v)
        betas.append(beta)
        if beta != 0.0:
            R[k:, k:] -= beta * np.outer(v, v @ R[k:, k:])
    Q = np.zeros((m, n))
    Q[:n, :n] = np.eye(n)
    for k in range(n - 1, -1, -1):
        v, beta = vs[k], betas[k]
        if beta != 0.0:
            Q[k:, :] -= beta * np.outer(v, v @ Q[k:, :])
    R = np.triu(R[:n, :])
    if positive_diagonal:
        s = np.where(np.diag(R) < 0, -1.0, 1.0)
        R *= s[:, None]
        Q *= s[None, :]
    return Q, R


def lstsq(X: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Least-squares solution of X b = y via Householder QR (X full column rank)."""
    Q, R = householder_qr(X)
    return solve_triangular(R, Q.T @ y, lower=False)


# ---------------------------------------------------------------------------------------------
# Symmetric eigenvalue problem
# ---------------------------------------------------------------------------------------------

def tridiagonalize(A: np.ndarray, compute_q: bool = True) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
    """Householder reduction of a symmetric matrix to tridiagonal form, A = Q T Q'.

    Step k reflects rows/columns k+1.. so that column k is zero below the subdiagonal. The two-sided
    update H A H is done as a symmetric rank-2 update: p = beta A v, w = p - (beta/2)(p'v) v,
    A <- A - v w' - w v'. Returns the diagonal d (n), off-diagonal e (n-1) and Q (or None).
    """
    A = np.array(A, dtype=float, copy=True)
    n = A.shape[0]
    if A.shape != (n, n):
        raise LinAlgError("matrix must be square")
    A = 0.5 * (A + A.T)
    vs, betas = [], []
    for k in range(n - 2):
        x = A[k + 1:, k]
        v, beta = _householder_vector(x)
        vs.append(v)
        betas.append(beta)
        if beta == 0.0:
            continue
        sub = A[k + 1:, k + 1:]
        p = beta * (sub @ v)
        w = p - (0.5 * beta * float(p @ v)) * v
        sub -= np.outer(v, w) + np.outer(w, v)
        # column/row k become (alpha, 0, ..., 0)
        alpha = A[k + 1, k] - beta * v[0] * float(v @ x)
        A[k + 1, k] = alpha
        A[k, k + 1] = alpha
        A[k + 2:, k] = 0.0
        A[k, k + 2:] = 0.0
    d = np.diag(A).copy()
    e = np.diag(A, -1).copy()
    Q = None
    if compute_q:
        Q = np.eye(n)
        for k in range(n - 3, -1, -1):
            v, beta = vs[k], betas[k]
            if beta != 0.0:
                Q[k + 1:, k + 1:] -= beta * np.outer(v, v @ Q[k + 1:, k + 1:])
    return d, e, Q


def tridiagonal_eigh(d: np.ndarray, e: np.ndarray, Z: np.ndarray | None = None,
                     max_iter: int = 60) -> tuple[np.ndarray, np.ndarray | None]:
    """Eigenvalues (and vectors) of a symmetric tridiagonal matrix by the implicit QL method.

    This is the classic EISPACK tql2 / Numerical Recipes tqli algorithm with an implicit Wilkinson
    shift: for each l, chase the bulge from the bottom of the unreduced block up to l with Givens
    rotations until the off-diagonal e[l] is negligible. If Z is given (an orthogonal matrix, e.g.
    the Q of tridiagonalize), the rotations are accumulated into it so that its COLUMNS become the
    eigenvectors of Q T Q'. Eigenvalues are returned unsorted.
    """
    n = len(d)
    dd = [float(x) for x in d]
    ee = [float(x) for x in e] + [0.0]      # ee[i] couples dd[i] and dd[i+1]
    Zt = None
    if Z is not None:
        Zt = np.array(Z, dtype=float).T.copy()   # rows = columns of Z (contiguous updates)
    for l in range(n):
        it = 0
        while True:
            m = l
            while m < n - 1:
                s_dd = abs(dd[m]) + abs(dd[m + 1])
                if abs(ee[m]) <= EPS * s_dd:
                    break
                m += 1
            if m == l:
                break
            it += 1
            if it > max_iter:
                raise LinAlgError("tridiagonal QL did not converge")
            g = (dd[l + 1] - dd[l]) / (2.0 * ee[l])
            r = math.hypot(g, 1.0)
            g = dd[m] - dd[l] + ee[l] / (g + (r if g >= 0 else -r))
            s = c = 1.0
            p = 0.0
            i = m - 1
            deflated = False
            while i >= l:
                f = s * ee[i]
                b = c * ee[i]
                r = math.hypot(f, g)
                ee[i + 1] = r
                if r == 0.0:
                    dd[i + 1] -= p
                    ee[m] = 0.0
                    deflated = True
                    break
                s = f / r
                c = g / r
                g = dd[i + 1] - p
                r = (dd[i] - g) * s + 2.0 * c * b
                p = s * r
                dd[i + 1] = g + p
                g = c * r - b
                if Zt is not None:
                    zi1 = Zt[i + 1].copy()
                    Zt[i + 1] = s * Zt[i] + c * zi1
                    Zt[i] = c * Zt[i] - s * zi1
                i -= 1
            if deflated:
                continue
            dd[l] -= p
            ee[l] = g
            ee[m] = 0.0
    vals = np.array(dd)
    return vals, (Zt.T if Zt is not None else None)


def eigh(A: np.ndarray, vectors: bool = True) -> tuple[np.ndarray, np.ndarray | None]:
    """Eigen-decomposition of a real symmetric matrix, eigenvalues in descending order.

    Householder tridiagonalisation followed by implicit QL on the tridiagonal matrix, with the
    rotations accumulated into the Householder Q.
    """
    A = np.asarray(A, dtype=float)
    n = A.shape[0]
    if n == 0:
        return np.zeros(0), np.zeros((0, 0))
    if n == 1:
        return A[0].astype(float).copy(), np.ones((1, 1))
    d, e, Q = tridiagonalize(A, compute_q=vectors)
    vals, V = tridiagonal_eigh(d, e, Q if vectors else None)
    order = np.argsort(-vals, kind="stable")
    vals = vals[order]
    if not vectors:
        return vals, None
    return vals, V[:, order]


def eigvalsh(A: np.ndarray) -> np.ndarray:
    """Eigenvalues only (descending)."""
    return eigh(A, vectors=False)[0]


def jacobi_eigh(A: np.ndarray, tol: float = 1e-14, max_sweeps: int = 100) -> tuple[np.ndarray, np.ndarray]:
    """Cyclic Jacobi eigenvalue algorithm (slow, very accurate; used as a cross-check).

    Each rotation in the (p, q) plane annihilates A[p, q]: with theta = (a_qq - a_pp)/(2 a_pq),
    t = sign(theta)/(|theta| + sqrt(theta^2 + 1)), c = 1/sqrt(1+t^2), s = t c.
    The off-diagonal norm is summed directly (not as total minus diagonal, which cancels to about
    sqrt(eps) * ||A|| and can stall the stopping rule), and for |theta| > 1e150 the rotation uses
    t = 1/(2 theta) so theta^2 cannot overflow.
    """
    A = np.array(A, dtype=float, copy=True)
    n = A.shape[0]
    V = np.eye(n)
    for _ in range(max_sweeps):
        off = math.sqrt(2.0 * float(np.sum(np.triu(A, 1) ** 2)))
        if off <= tol * math.sqrt(float(np.sum(A * A))):
            break
        for p in range(n - 1):
            for q in range(p + 1, n):
                apq = A[p, q]
                if abs(apq) < 1e-300:
                    continue
                theta = (A[q, q] - A[p, p]) / (2.0 * apq)
                if abs(theta) > 1e150:
                    t = 0.5 / theta
                else:
                    t = (1.0 if theta >= 0 else -1.0) / (abs(theta) + math.sqrt(theta * theta + 1.0))
                c = 1.0 / math.sqrt(t * t + 1.0)
                s = t * c
                ap = A[:, p].copy()
                aq = A[:, q].copy()
                A[:, p] = c * ap - s * aq
                A[:, q] = s * ap + c * aq
                ap = A[p, :].copy()
                aq = A[q, :].copy()
                A[p, :] = c * ap - s * aq
                A[q, :] = s * ap + c * aq
                vp = V[:, p].copy()
                vq = V[:, q].copy()
                V[:, p] = c * vp - s * vq
                V[:, q] = s * vp + c * vq
    else:
        raise LinAlgError("Jacobi eigenvalue iteration did not converge")
    vals = np.diag(A).copy()
    order = np.argsort(-vals, kind="stable")
    return vals[order], V[:, order]


def top_eigh(A: np.ndarray | None = None, k: int = 5, X: np.ndarray | None = None, oversample: int = 10,
             tol: float = 1e-10, max_iter: int = 1000, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Top-k eigenpairs of a symmetric positive semi-definite matrix by subspace iteration.

    Either pass A (n x n) or a data matrix X (A = X'X, never formed). Block size b = k + oversample;
    each iteration multiplies the block by A, re-orthonormalises it (Householder QR), and every few
    iterations performs a Rayleigh-Ritz step (eigen-decomposition of the small b x b projected
    matrix). Stops when the residual norms ||A v - lambda v|| of the top k Ritz pairs fall below
    tol * lambda_1.
    """
    if (A is None) == (X is None):
        raise ValueError("give exactly one of A or X")
    n = A.shape[0] if A is not None else X.shape[1]
    b = min(n, k + oversample)

    def mult(B):
        return A @ B if A is not None else X.T @ (X @ B)

    rng = np.random.default_rng(seed)
    Qb, _ = householder_qr(rng.standard_normal((n, b)))
    vals = vecs = None
    for it in range(max_iter):
        Y = mult(Qb)
        if it % 5 == 4 or it == max_iter - 1:
            H = Qb.T @ Y
            w, U = eigh(0.5 * (H + H.T))
            vecs = Qb @ U[:, :k]
            vals = w[:k]
            R = mult(vecs) - vecs * vals
            res = np.sqrt(np.sum(R * R, axis=0))
            if np.all(res <= tol * max(abs(w[0]), 1e-300)):
                return vals, vecs
            Qb, _ = householder_qr(Qb @ U)       # rotate block to the Ritz basis
            Y = mult(Qb)
        Qb, _ = householder_qr(Y)
    return vals, vecs


# ---------------------------------------------------------------------------------------------
# Singular value decomposition
# ---------------------------------------------------------------------------------------------

def _round_robin(n: int) -> list[tuple[np.ndarray, np.ndarray]]:
    """Pairings for a parallel Jacobi sweep: n-1 rounds of n/2 disjoint pairs (n even)."""
    players = list(range(n))
    rounds = []
    for _ in range(n - 1):
        P = np.array(players[: n // 2])
        Q = np.array(players[n // 2:][::-1])
        lo = np.minimum(P, Q)
        hi = np.maximum(P, Q)
        rounds.append((lo, hi))
        players = [players[0]] + [players[-1]] + players[1:-1]
    return rounds


def _jacobi_svd_square(R: np.ndarray, tol: float = 1e-15, max_sweeps: int = 60) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One-sided (Hestenes) Jacobi SVD of an n x n matrix, all disjoint pairs of a round at once.

    Columns u_p, u_q are rotated so that they become orthogonal: with alpha = |u_p|^2,
    beta = |u_q|^2, gamma = u_p'u_q, zeta = (beta - alpha)/(2 gamma),
    t = sign(zeta)/(|zeta| + sqrt(1 + zeta^2)), c = 1/sqrt(1 + t^2), s = c t. When all column
    pairs are orthogonal, the column norms are the singular values.
    """
    n = R.shape[1]
    U = R.astype(float).copy()
    pad = n % 2
    if pad:
        U = np.hstack([U, np.zeros((U.shape[0], 1))])
    m2 = U.shape[1]
    V = np.eye(m2)
    rounds = _round_robin(m2)
    for _ in range(max_sweeps):
        rotated = False
        for P, Q in rounds:
            up, uq = U[:, P], U[:, Q]
            alpha = np.sum(up * up, axis=0)
            beta = np.sum(uq * uq, axis=0)
            gamma = np.sum(up * uq, axis=0)
            need = np.abs(gamma) > tol * np.sqrt(alpha * beta)
            need &= (alpha > 0) & (beta > 0)
            if not np.any(need):
                continue
            rotated = True
            Pn, Qn = P[need], Q[need]
            g = gamma[need]
            zeta = (beta[need] - alpha[need]) / (2.0 * g)
            t = np.where(zeta >= 0, 1.0, -1.0) / (np.abs(zeta) + np.sqrt(1.0 + zeta * zeta))
            c = 1.0 / np.sqrt(1.0 + t * t)
            s = c * t
            up, uq = U[:, Pn], U[:, Qn]
            U[:, Pn] = c * up - s * uq
            U[:, Qn] = s * up + c * uq
            vp, vq = V[:, Pn], V[:, Qn]
            V[:, Pn] = c * vp - s * vq
            V[:, Qn] = s * vp + c * vq
        if not rotated:
            break
    else:
        raise LinAlgError("one-sided Jacobi SVD did not converge")
    if pad:
        U = U[:, :n]
        V = V[:n, :n]
    sv = np.sqrt(np.sum(U * U, axis=0))
    order = np.argsort(-sv, kind="stable")
    sv = sv[order]
    U = U[:, order]
    V = V[:, order]
    nz = sv > sv[0] * EPS * max(R.shape) if sv.size and sv[0] > 0 else np.zeros_like(sv, dtype=bool)
    U[:, nz] /= sv[nz]
    if np.any(~nz):                            # complete U for (numerically) zero singular values
        U = _complete_orthonormal(U, nz)
    return U, sv, V


def _complete_orthonormal(U: np.ndarray, keep: np.ndarray) -> np.ndarray:
    """Replace the columns of U where keep is False by orthonormal vectors orthogonal to the rest."""
    m, n = U.shape
    good = U[:, keep]
    out = U.copy()
    rng = np.random.default_rng(12345)
    for j in np.where(~keep)[0]:
        x = rng.standard_normal(m)
        for _ in range(2):
            if good.shape[1]:
                x -= good @ (good.T @ x)
        x /= math.sqrt(float(x @ x))
        out[:, j] = x
        good = np.hstack([good, x[:, None]])
    return out


def svd(A: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Thin SVD A = U diag(s) V' (s descending): Householder QR, then one-sided Jacobi on R.

    For m >= n: A = Q R, R = U_R S V' (Jacobi), U = Q U_R. Wide matrices are transposed.
    Returns U (m x r), s (r), Vt (r x n) with r = min(m, n), matching numpy's full_matrices=False.
    """
    A = np.asarray(A, dtype=float)
    m, n = A.shape
    if m < n:
        U, s, Vt = svd(A.T)
        return Vt.T, s, U.T
    Q, R = householder_qr(A, positive_diagonal=False)
    Ur, s, V = _jacobi_svd_square(R)
    return Q @ Ur, s, V.T


def svd_gram(A: np.ndarray, k: int | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Fast thin SVD through the eigen-decomposition of the smaller Gram matrix.

    If m >= n: A'A = V S^2 V', U = A V / s. Accurate for singular values well above
    sqrt(eps) * s_max (squaring the matrix squares its condition number); used where only the
    dominant singular triplets matter (robust PCA thresholding, large panels).
    """
    A = np.asarray(A, dtype=float)
    m, n = A.shape
    if m < n:
        U, s, Vt = svd_gram(A.T, k)
        return Vt.T, s, U.T
    lam, V = eigh(A.T @ A)
    lam = np.clip(lam, 0.0, None)
    s = np.sqrt(lam)
    if k is not None:
        s, V = s[:k], V[:, :k]
    keep = s > s[0] * 1e-12 if s.size and s[0] > 0 else np.zeros_like(s, dtype=bool)
    U = np.zeros((m, s.size))
    U[:, keep] = (A @ V[:, keep]) / s[keep]
    return U, s, V.T


# ---------------------------------------------------------------------------------------------
# Subspace tools
# ---------------------------------------------------------------------------------------------

def orthogonal_procrustes(A: np.ndarray, B: np.ndarray) -> np.ndarray:
    """Orthogonal R minimising ||A R - B||_F: R = U V' where A'B = U S V'."""
    U, _, Vt = svd(A.T @ B)
    return U @ Vt


def principal_angles(A: np.ndarray, B: np.ndarray) -> np.ndarray:
    """Principal angles (radians, ascending) between the column spaces of A and B."""
    Qa, _ = householder_qr(A)
    Qb, _ = householder_qr(B)
    M = Qa.T @ Qb
    s = svd(M)[1] if M.shape[0] >= 1 else np.zeros(0)
    s = np.clip(s, -1.0, 1.0)
    return np.arccos(s)


def subspace_similarity(V1: np.ndarray, V2: np.ndarray) -> float:
    """||V1'V2||_F^2 / k for orthonormal n x k bases: 1 for identical subspaces, ~k/n if random.

    Equals the mean squared cosine of the principal angles.
    """
    M = V1.T @ V2
    return float(np.sum(M * M) / V1.shape[1])
