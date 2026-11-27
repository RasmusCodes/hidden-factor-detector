"""PCA, number-of-factors criteria, rotations, robust PCA, ML and Bayesian factor analysis."""
import numpy as np
import pytest

from hfd import linalg as la
from hfd import nfactors as nf
from hfd import pca as P
from hfd import robust, rotation
from hfd.bayes_fa import bayesian_factor_analysis
from hfd.fa import factor_analysis


def factor_data(T=500, N=60, k=3, strength=(4.0, 3.0, 2.0), noise=1.0, seed=0):
    rng = np.random.default_rng(seed)
    B = rng.standard_normal((N, k))
    F = rng.standard_normal((T, k)) * np.array(strength[:k])
    E = rng.standard_normal((T, N)) * noise
    return F @ B.T + E, B


@pytest.mark.parametrize("standardize", [False, True])
def test_pca_matches_sklearn(standardize):
    from sklearn.decomposition import PCA as SKPCA
    X, _ = factor_data(T=300, N=25)
    res = P.fit_pca(X, n_components=6, standardize=standardize)
    Z = X - X.mean(0)
    if standardize:
        Z = Z / Z.std(0, ddof=1)
    sk = SKPCA(n_components=6).fit(Z)
    np.testing.assert_allclose(res.eigenvalues[:6], sk.explained_variance_, rtol=1e-10)
    np.testing.assert_allclose(res.explained_variance_ratio, sk.explained_variance_ratio_, rtol=1e-10)
    cos = np.abs(np.sum(res.components * sk.components_.T, axis=0))
    np.testing.assert_allclose(cos, 1.0, atol=1e-9)
    F = res.transform(X)
    Fs = sk.transform(Z)
    np.testing.assert_allclose(np.abs(F), np.abs(Fs), atol=1e-8)


def test_pca_methods_agree_and_loadings_are_correlations():
    X, _ = factor_data(T=80, N=120, seed=3)          # T < N: dual path
    a = P.fit_pca(X, n_components=5, standardize=True, method="eigh")
    b = P.fit_pca(X, n_components=5, standardize=True, method="dual")
    c = P.fit_pca(X, n_components=5, standardize=True, method="svd")
    for r in (b, c):
        np.testing.assert_allclose(r.eigenvalues[:5], a.eigenvalues[:5], rtol=1e-9)
        np.testing.assert_allclose(r.components, a.components, atol=1e-8)   # same sign convention
    F = a.transform(X)
    corr = np.array([[np.corrcoef(X[:, i], F[:, j])[0, 1] for j in range(5)] for i in range(X.shape[1])])
    np.testing.assert_allclose(a.loadings, corr, atol=1e-9)
    assert np.all(a.components.sum(axis=0) > 0)


def test_factor_cov_helpers():
    X, _ = factor_data(T=400, N=30, seed=4)
    res = P.fit_pca(X, n_components=3)
    V, lam, spec = res.components, res.eigenvalues[:3], res.residual_variances()
    S = la.factor_cov(V, lam, spec)
    w = P.gmv_weights_factor(V, lam, spec)
    ref = np.linalg.solve(S, np.ones(30))
    np.testing.assert_allclose(w, ref / ref.sum(), rtol=1e-9)
    Y = np.random.default_rng(1).standard_normal((30, 4))
    logdet, sol = P.factor_logdet_and_solve(V, lam, spec, Y)
    assert logdet == pytest.approx(np.linalg.slogdet(S)[1], rel=1e-10)
    np.testing.assert_allclose(sol, np.linalg.solve(S, Y), rtol=1e-8)
    np.testing.assert_allclose(np.diag(res.factor_covariance()), np.diag(la.sample_cov(X)), rtol=1e-9)


def homogeneous_factor_data(T=500, N=100, k=3, noise_share=0.3, seed=0):
    """Factor model in which every asset has the same idiosyncratic share (after standardising)."""
    rng = np.random.default_rng(seed)
    B = rng.standard_normal((N, k))
    F = rng.standard_normal((T, k)) * np.array([3.0, 2.5, 2.0])[:k]
    C = F @ B.T
    sig = np.sqrt(noise_share / (1 - noise_share) * C.var(axis=0))
    return C + rng.standard_normal((T, N)) * sig


def test_number_of_factor_criteria_recover_k():
    X = homogeneous_factor_data(seed=7)
    out = nf.all_criteria(X, kmax=10, n_perm=10)
    for key in ("MP", "BN_ICp2", "ER", "GR", "Onatski", "PA"):
        assert out[key] == 3, (key, out[key])


def test_bai_ng_overestimates_with_uneven_noise():
    """Documented weakness: with very uneven idiosyncratic shares (after standardising), the
    largest idiosyncratic variances look like extra factors to ICp2, while MP / ER / PA do not."""
    X, _ = factor_data(T=500, N=100, k=3, strength=(3.0, 2.5, 2.0), seed=7)
    out = nf.all_criteria(X, kmax=10, n_perm=10)
    assert out["BN_ICp2"] > 3
    assert out["MP"] == out["ER"] == out["PA"] == 3


def test_criteria_on_noise():
    rng = np.random.default_rng(8)
    X = rng.standard_normal((400, 80))
    out = nf.all_criteria(X, kmax=10, n_perm=10)
    assert out["MP"] <= 1
    assert out["PA"] == 0
    assert out["BN_ICp2"] == 0
    assert nf.mp_edge(80, 400) == pytest.approx((1 + np.sqrt(0.2)) ** 2)


def test_varimax_matches_sklearn_and_preserves_fit():
    from sklearn.decomposition._factor_analysis import _ortho_rotation
    rng = np.random.default_rng(9)
    L = rng.standard_normal((20, 4))
    got, T = rotation.varimax(L, normalize=False, tol=1e-6, max_iter=100)
    ref = _ortho_rotation(L, method="varimax", tol=1e-6, max_iter=100).T
    np.testing.assert_allclose(got, ref, atol=1e-8)
    np.testing.assert_allclose(T.T @ T, np.eye(4), atol=1e-10)
    np.testing.assert_allclose(got @ got.T, L @ L.T, atol=1e-9)
    q, _ = rotation.quartimax(L, normalize=False, max_iter=100)
    refq = _ortho_rotation(L, method="quartimax", tol=1e-6, max_iter=100).T
    np.testing.assert_allclose(q, refq, atol=1e-8)


def test_varimax_recovers_simple_structure_and_promax_invariance():
    rng = np.random.default_rng(10)
    L_true = np.zeros((30, 3))
    for j in range(3):
        L_true[10 * j: 10 * (j + 1), j] = 0.6 + 0.3 * rng.random(10)
    R, _ = np.linalg.qr(rng.standard_normal((3, 3)))
    rotated, _ = rotation.varimax(L_true @ R)
    cos = np.abs(rotated.T @ L_true) / np.outer(np.linalg.norm(rotated, axis=0), np.linalg.norm(L_true, axis=0))
    assert np.all(cos.max(axis=1) > 0.999)
    pattern, T, Phi = rotation.promax(L_true @ R)
    np.testing.assert_allclose(pattern @ Phi @ pattern.T, L_true @ L_true.T, atol=1e-9)
    np.testing.assert_allclose(np.diag(Phi), 1.0, atol=1e-10)


def test_pcp_recovers_low_rank_plus_sparse():
    rng = np.random.default_rng(11)
    m, n, r = 120, 80, 3
    L0 = rng.standard_normal((m, r)) @ rng.standard_normal((r, n))
    S0 = np.zeros((m, n))
    mask = rng.random((m, n)) < 0.05
    S0[mask] = rng.choice([-1, 1], mask.sum()) * rng.uniform(5, 10, mask.sum())
    res = robust.pcp(L0 + S0, tol=1e-8)
    assert res.converged
    assert res.rank == r
    assert np.linalg.norm(res.L - L0) / np.linalg.norm(L0) < 1e-4
    assert np.linalg.norm(res.S - S0) / np.linalg.norm(S0) < 1e-4


def test_tyler_and_spearman():
    from scipy.stats import spearmanr
    rng = np.random.default_rng(12)
    N, T = 5, 3000
    C = 0.5 * np.ones((N, N)) + 0.5 * np.eye(N)
    Lc = np.linalg.cholesky(C)
    g = rng.standard_normal((T, N)) @ Lc.T
    w = np.sqrt(rng.chisquare(1.5, size=T) / 1.5)          # multivariate t, nu = 1.5 (infinite variance)
    X = g / w[:, None]
    shape = robust.tyler_scatter(X)
    Rt, _ = la.cov_to_corr(shape)
    Rs = np.corrcoef(X, rowvar=False)
    assert np.abs(Rt - C).max() < np.abs(Rs - C).max()
    assert np.abs(Rt - C).max() < 0.05
    got = robust.spearman_corr(X[:500], gaussian_scale=False)
    np.testing.assert_allclose(got, spearmanr(X[:500]).statistic, atol=1e-12)


def test_factor_analysis_matches_sklearn():
    from sklearn.decomposition import FactorAnalysis
    X, _ = factor_data(T=800, N=12, k=2, strength=(2.0, 1.5), seed=13)
    X = X * np.linspace(0.5, 2.0, 12)                     # heterogeneous scales
    res = factor_analysis(X, 2)
    sk = FactorAnalysis(n_components=2, tol=1e-12, max_iter=20000).fit(X)
    # the likelihood is very flat near the optimum: equal log-likelihoods, covariances to 1e-4
    assert res.loglik == pytest.approx(sk.score(X) * len(X), rel=1e-11)
    np.testing.assert_allclose(res.covariance(), sk.get_covariance(), rtol=1e-4, atol=1e-6)
    # ML stationarity: fitted variances equal the sample variances (ddof = 0)
    np.testing.assert_allclose(np.diag(res.covariance()), X.var(axis=0), rtol=1e-6)
    assert np.all(np.diff(res.history) > -1e-8 * abs(res.history[-1]))
    em = factor_analysis(X, 2, method="em")
    assert em.loglik == pytest.approx(res.loglik, rel=1e-9)
    assert np.all(np.diff(em.history) > -1e-8 * abs(em.history[-1]))      # EM never decreases


def test_bayesian_fa_finds_three_factors():
    X, B = factor_data(T=400, N=20, k=3, strength=(2.0, 1.6, 1.3), seed=14)
    res = bayesian_factor_analysis(X, kmax=10, n_iter=1500, burn=500, thin=5, seed=1)
    assert res.k_eff == 3
    Z = (X - X.mean(0)) / X.std(0, ddof=1)
    R = np.corrcoef(Z, rowvar=False)
    err = np.linalg.norm(res.omega_mean - R) / np.linalg.norm(R)
    assert err < 0.1
    assert res.column_share[:3].sum() > 0.95
