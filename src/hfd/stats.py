"""Statistical tests and resampling used by the experiments."""
from __future__ import annotations

import math

import numpy as np
from scipy import stats as sps

from . import linalg as la


def nw_mean_test(x: np.ndarray, lags: int) -> dict:
    """Mean of x with a Newey-West (Bartlett) standard error; t-statistic and p-values."""
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    n = len(x)
    m = float(x.mean())
    u = x - m
    s = float(u @ u) / n
    for l in range(1, lags + 1):
        s += 2.0 * (1.0 - l / (lags + 1.0)) * float(u[l:] @ u[:-l]) / n
    se = math.sqrt(max(s, 0.0) / n)
    t = m / se if se > 0 else np.nan
    return {"mean": m, "se": se, "t": t, "n": n,
            "p_two": float(2 * sps.t.sf(abs(t), n - 1)),
            "p_less": float(sps.t.cdf(t, n - 1)),
            "p_greater": float(sps.t.sf(t, n - 1))}


def moving_block_indices(n: int, block: int, rng: np.random.Generator) -> np.ndarray:
    """Indices of one moving-block bootstrap sample of length n."""
    nb = int(math.ceil(n / block))
    starts = rng.integers(0, n - block + 1, size=nb)
    idx = (starts[:, None] + np.arange(block)[None, :]).ravel()
    return idx[:n]


def block_bootstrap(stat_fn, arrays: list[np.ndarray], block: int, reps: int = 2000, seed: int = 0) -> np.ndarray:
    """Bootstrap distribution of stat_fn(*arrays) resampling rows in moving blocks (paired)."""
    rng = np.random.default_rng(seed)
    n = len(arrays[0])
    out = np.empty(reps)
    for r in range(reps):
        idx = moving_block_indices(n, block, rng)
        out[r] = stat_fn(*[a[idx] for a in arrays])
    return out


def bootstrap_pvalue_less(est: float, boot: np.ndarray) -> float:
    """One-sided p-value for H0: theta >= 0 vs H1: theta < 0 from a bootstrap distribution
    (centred: the distribution of boot - est approximates that of est - theta)."""
    return float(np.mean((boot - est) <= est))


def bootstrap_pvalue_greater(est: float, boot: np.ndarray) -> float:
    return float(np.mean((boot - est) >= est))


def clark_west(y: np.ndarray, f_base: np.ndarray, f_aug: np.ndarray, lags: int = 3) -> dict:
    """Clark-West (2007) test that a larger nested model improves MSPE (one-sided).

    adj_t = (y - f_base)^2 - [(y - f_aug)^2 - (f_base - f_aug)^2]; t-test of mean(adj) > 0 with
    Newey-West errors. Also returns the out-of-sample R^2 of the augmented vs the base model.
    """
    y, f1, f2 = (np.asarray(a, dtype=float) for a in (y, f_base, f_aug))
    e1 = y - f1
    e2 = y - f2
    adj = e1 ** 2 - (e2 ** 2 - (f1 - f2) ** 2)
    res = nw_mean_test(adj, lags)
    r2 = 1.0 - float(np.sum(e2 ** 2)) / float(np.sum(e1 ** 2))
    return {"cw_t": res["t"], "p": res["p_greater"], "oos_r2_vs_base": r2, "n": res["n"],
            "mspe_base": float(np.mean(e1 ** 2)), "mspe_aug": float(np.mean(e2 ** 2))}


def auc(y: np.ndarray, score: np.ndarray) -> float:
    """Area under the ROC curve (Mann-Whitney U / (n1 n0)), ties counted half."""
    y = np.asarray(y).astype(bool)
    s = np.asarray(score, dtype=float)
    pos, neg = s[y], s[~y]
    if len(pos) == 0 or len(neg) == 0:
        return np.nan
    allv = np.concatenate([pos, neg])
    order = np.argsort(allv, kind="mergesort")
    ranks = np.empty(len(allv))
    ranks[order] = np.arange(1, len(allv) + 1)
    vals, inv, counts = np.unique(allv, return_inverse=True, return_counts=True)
    sums = np.zeros(len(vals))
    np.add.at(sums, inv, ranks)
    ranks = sums[inv] / counts[inv]
    u = ranks[: len(pos)].sum() - len(pos) * (len(pos) + 1) / 2
    return float(u / (len(pos) * len(neg)))


def holm(pvals: dict) -> dict:
    """Holm-Bonferroni adjusted p-values for a dict {name: p}."""
    items = sorted(pvals.items(), key=lambda kv: kv[1])
    m = len(items)
    out = {}
    running = 0.0
    for i, (k, p) in enumerate(items):
        adj = min(1.0, (m - i) * p)
        running = max(running, adj)
        out[k] = running
    return out


def spearman(x: np.ndarray, y: np.ndarray) -> float:
    from .robust import _ranks
    r = _ranks(np.column_stack([x, y]))
    rc = r - r.mean(axis=0)
    return float(rc[:, 0] @ rc[:, 1] / math.sqrt(float(rc[:, 0] @ rc[:, 0]) * float(rc[:, 1] @ rc[:, 1])))


def jennrich(R1: np.ndarray, n1: int, R2: np.ndarray, n2: int) -> dict:
    """Jennrich (1970) chi-square test that two correlation matrices are equal."""
    p = R1.shape[0]
    Rbar = (n1 * R1 + n2 * R2) / (n1 + n2)
    c = n1 * n2 / (n1 + n2)
    Rinv = la.inv_spd(Rbar)
    Z = math.sqrt(c) * Rinv @ (R1 - R2)
    S = np.eye(p) + Rbar * Rinv
    dz = np.diag(Z)
    chi2 = 0.5 * float(np.trace(Z @ Z)) - float(dz @ la.cho_solve(la.cholesky(S), dz))
    df = p * (p - 1) // 2
    return {"chi2": chi2, "df": df, "p": float(sps.chi2.sf(chi2, df))}


def logit_fit(X: np.ndarray, y: np.ndarray, add_const: bool = True, max_iter: int = 100,
              tol: float = 1e-10) -> np.ndarray:
    """Logistic regression by iteratively reweighted least squares (Newton-Raphson):
    b <- b + (X'WX)^-1 X'(y - p), W = diag(p(1-p)). Returns coefficients (intercept first)."""
    X = np.asarray(X, dtype=float)
    if X.ndim == 1:
        X = X[:, None]
    if add_const:
        X = np.column_stack([np.ones(len(X)), X])
    y = np.asarray(y, dtype=float)
    b = np.zeros(X.shape[1])
    for _ in range(max_iter):
        eta = np.clip(X @ b, -35, 35)
        p = 1.0 / (1.0 + np.exp(-eta))
        W = np.clip(p * (1 - p), 1e-12, None)
        H = (X * W[:, None]).T @ X
        step = la.cho_solve(la.cholesky(0.5 * (H + H.T)), X.T @ (y - p))
        b = b + step
        if np.max(np.abs(step)) < tol:
            break
    return b


def logit_predict(b: np.ndarray, X: np.ndarray, add_const: bool = True) -> np.ndarray:
    X = np.asarray(X, dtype=float)
    if X.ndim == 1:
        X = X[:, None]
    if add_const:
        X = np.column_stack([np.ones(len(X)), X])
    return 1.0 / (1.0 + np.exp(-np.clip(X @ b, -35, 35)))


def max_drawdown(returns: np.ndarray) -> float:
    """Maximum drawdown (negative number) of a series of simple returns, starting at value 1."""
    v = np.cumprod(1.0 + np.asarray(returns, dtype=float))
    peak = np.maximum.accumulate(np.concatenate([[1.0], v]))[1:]
    return float(np.min(v / peak - 1.0)) if len(v) else 0.0


def cvar(returns: np.ndarray, alpha: float = 0.05) -> float:
    """Expected shortfall: mean of the worst alpha share of returns (negative number)."""
    r = np.sort(np.asarray(returns, dtype=float))
    k = max(1, int(math.floor(alpha * len(r))))
    return float(r[:k].mean())


def annualized_vol(returns: np.ndarray, periods: int = 252) -> float:
    r = np.asarray(returns, dtype=float)
    return float(np.std(r, ddof=1) * math.sqrt(periods))
