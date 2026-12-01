"""Kalman filter / smoother / DFM / time-varying betas, regression and statistics helpers."""
import numpy as np
import pytest
from scipy import stats as sps

from hfd import dfm, regression, stats
from hfd import linalg as la


def _brute_force(y, Z, h, T, Q, a1, P1):
    """Joint Gaussian of all states and observations for a small model."""
    n, N = y.shape
    k = T.shape[0]
    # state covariance blocks
    Ps = [P1]
    for t in range(1, n):
        Ps.append(T @ Ps[-1] @ T.T + Q)
    means = [a1]
    for t in range(1, n):
        means.append(T @ means[-1])
    C = np.zeros((n * k, n * k))
    for s in range(n):
        for t in range(s, n):
            blk = np.linalg.matrix_power(T, t - s) @ Ps[s]
            C[t * k:(t + 1) * k, s * k:(s + 1) * k] = blk
            C[s * k:(s + 1) * k, t * k:(t + 1) * k] = blk.T
    m_a = np.concatenate(means)
    Zbig = np.kron(np.eye(n), Z)
    obs = ~np.isnan(y.ravel())
    Zo = Zbig[obs]
    Sy = Zo @ C @ Zo.T + np.diag(np.tile(h, n)[obs])
    my = Zo @ m_a
    yo = y.ravel()[obs]
    ll = sps.multivariate_normal(mean=my, cov=Sy).logpdf(yo)
    Ea = m_a + C @ Zo.T @ np.linalg.solve(Sy, yo - my)
    return ll, Ea.reshape(n, k)


def test_kalman_loglik_and_smoother_match_brute_force():
    rng = np.random.default_rng(0)
    n, N, k = 7, 3, 2
    Z = rng.standard_normal((N, k))
    h = np.array([0.5, 0.8, 0.3])
    T = np.array([[0.7, 0.1], [0.0, 0.5]])
    Q = np.array([[1.0, 0.2], [0.2, 0.6]])
    a1 = np.array([0.1, -0.2])
    P1 = np.array([[1.5, 0.1], [0.1, 1.0]])
    y = rng.standard_normal((n, N))
    y[2, 1] = np.nan
    y[4] = np.nan
    f = dfm.kalman_filter(y, Z, h, T, Q, a1, P1)
    sm = dfm.rts_smoother(f, T)
    ll, Ea = _brute_force(y, Z, h, T, Q, a1, P1)
    assert f.loglik == pytest.approx(ll, rel=1e-10)
    np.testing.assert_allclose(sm.a_smooth, Ea, atol=1e-10)


def test_tvp_regression_with_zero_state_noise_equals_ols():
    rng = np.random.default_rng(1)
    n = 300
    x = rng.standard_normal((n, 2))
    y = 0.3 + x @ np.array([1.2, -0.5]) + 0.5 * rng.standard_normal(n)
    res = dfm.tvp_regression(y, x, q_grid=np.array([0.0]))
    ols = np.linalg.lstsq(np.column_stack([np.ones(n), x]), y, rcond=None)[0]
    np.testing.assert_allclose(res.beta_filt[-1], ols, rtol=1e-4, atol=1e-5)
    np.testing.assert_allclose(res.beta_smooth[0], ols, rtol=1e-4, atol=1e-5)


def test_tvp_regression_tracks_a_moving_beta():
    rng = np.random.default_rng(2)
    n = 1500
    x = rng.standard_normal(n)
    beta = np.concatenate([np.full(750, 0.5), np.full(750, 1.5)])
    y = beta * x + 0.3 * rng.standard_normal(n)
    res = dfm.tvp_regression(y, x, add_const=False)
    assert res.q > 0
    assert abs(res.beta_smooth[300, 0] - 0.5) < 0.15
    assert abs(res.beta_smooth[1200, 0] - 1.5) < 0.15


def test_dfm_em_increases_likelihood_and_finds_factor_space():
    rng = np.random.default_rng(3)
    n, N, k = 400, 15, 2
    A = np.array([[0.8, 0.0], [0.1, 0.5]])
    f = np.zeros((n, k))
    for t in range(1, n):
        f[t] = A @ f[t - 1] + rng.standard_normal(k)
    Lmb = rng.standard_normal((N, k))
    Y = f @ Lmb.T + 0.7 * rng.standard_normal((n, N))
    res = dfm.dfm_em(Y, k, max_iter=300, tol=1e-9, standardize=False)
    path = np.array(res.loglik_path)
    assert np.all(np.diff(path) > -1e-6 * abs(path[-1]))
    Qa, _ = np.linalg.qr(res.loadings)
    Qt, _ = np.linalg.qr(Lmb)
    assert la.subspace_similarity(Qa, Qt) > 0.97
    ev = np.sort(np.abs(np.linalg.eigvals(res.A)))[::-1]
    np.testing.assert_allclose(ev, [0.8, 0.5], atol=0.12)


def test_ols_matches_statsmodels():
    import statsmodels.api as sm
    rng = np.random.default_rng(4)
    n = 250
    X = rng.standard_normal((n, 3))
    e = np.zeros(n)
    for t in range(1, n):
        e[t] = 0.5 * e[t - 1] + rng.standard_normal()
    y = 0.1 + X @ np.array([0.5, -1.0, 0.2]) + e
    ref = sm.OLS(y, sm.add_constant(X)).fit()
    got = regression.ols(y, X)
    np.testing.assert_allclose(got.params, ref.params, rtol=1e-10)
    np.testing.assert_allclose(got.bse, ref.bse, rtol=1e-9)
    assert got.rsquared == pytest.approx(ref.rsquared, rel=1e-10)
    assert got.rsquared_adj == pytest.approx(ref.rsquared_adj, rel=1e-10)
    for corr in (True, False):
        refh = sm.OLS(y, sm.add_constant(X)).fit(cov_type="HAC", cov_kwds={"maxlags": 5, "use_correction": corr})
        goth = regression.ols(y, X, hac_lags=5, use_correction=corr)
        np.testing.assert_allclose(goth.bse, refh.bse, rtol=1e-9)


def test_multi_and_rolling_ols():
    rng = np.random.default_rng(5)
    X = rng.standard_normal((120, 2))
    Y = rng.standard_normal((120, 4))
    out = regression.multi_ols(Y, X)
    for j in range(4):
        b = np.linalg.lstsq(np.column_stack([np.ones(120), X]), Y[:, j], rcond=None)[0]
        np.testing.assert_allclose(out["B"][j], b[1:], rtol=1e-10)
        assert out["alpha"][j] == pytest.approx(b[0], rel=1e-9, abs=1e-12)
    ends, params = regression.rolling_ols(Y[:, 0], X, window=60, step=20)
    b = np.linalg.lstsq(np.column_stack([np.ones(60), X[:60]]), Y[:60, 0], rcond=None)[0]
    np.testing.assert_allclose(params[0], b, rtol=1e-10)


def test_nw_mean_test_matches_statsmodels():
    import statsmodels.api as sm
    rng = np.random.default_rng(6)
    x = rng.standard_normal(200) + 0.1
    ref = sm.OLS(x, np.ones(200)).fit(cov_type="HAC", cov_kwds={"maxlags": 4, "use_correction": False})
    got = stats.nw_mean_test(x, 4)
    assert got["se"] == pytest.approx(ref.bse[0], rel=1e-10)


def test_logit_matches_statsmodels():
    import statsmodels.api as sm
    rng = np.random.default_rng(8)
    X = rng.standard_normal((500, 2))
    p = 1 / (1 + np.exp(-(-1.0 + X @ np.array([0.8, -0.5]))))
    y = (rng.random(500) < p).astype(float)
    ref = sm.Logit(y, sm.add_constant(X)).fit(disp=0)
    got = stats.logit_fit(X, y)
    np.testing.assert_allclose(got, ref.params, rtol=1e-7)
    np.testing.assert_allclose(stats.logit_predict(got, X), ref.predict(sm.add_constant(X)), rtol=1e-7)


def test_auc_holm_drawdown_cvar_clark_west_jennrich():
    from sklearn.metrics import roc_auc_score
    from statsmodels.stats.multitest import multipletests
    rng = np.random.default_rng(7)
    y = rng.random(300) < 0.3
    s = np.round(rng.standard_normal(300) + y, 1)           # ties on purpose
    assert stats.auc(y, s) == pytest.approx(roc_auc_score(y, s), rel=1e-12)
    p = {"a": 0.01, "b": 0.04, "c": 0.03, "d": 0.2}
    adj = stats.holm(p)
    ref = multipletests(list(p.values()), method="holm")[1]
    np.testing.assert_allclose([adj[k] for k in p], ref, rtol=1e-12)
    r = np.array([0.1, -0.2, 0.05, -0.1, 0.3])
    v = np.cumprod(1 + r)
    peak = np.maximum.accumulate(np.concatenate([[1], v]))[1:]
    assert stats.max_drawdown(r) == pytest.approx(np.min(v / peak - 1))
    assert stats.cvar(np.arange(100.0), 0.05) == pytest.approx(2.0)
    # Clark-West: forecasts identical -> statistic 0
    yy = rng.standard_normal(100)
    f = np.zeros(100)
    cw = stats.clark_west(yy, f, f)
    assert cw["oos_r2_vs_base"] == pytest.approx(0.0)
    # Jennrich: rejection rate close to nominal under H0
    rej = 0
    C = 0.4 * np.ones((4, 4)) + 0.6 * np.eye(4)
    Lc = np.linalg.cholesky(C)
    for i in range(200):
        a = rng.standard_normal((150, 4)) @ Lc.T
        b = rng.standard_normal((150, 4)) @ Lc.T
        res = stats.jennrich(np.corrcoef(a, rowvar=False), 150, np.corrcoef(b, rowvar=False), 150)
        rej += res["p"] < 0.05
    assert 0.01 <= rej / 200 <= 0.11
