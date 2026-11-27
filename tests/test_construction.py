"""QP solvers, portfolio constructions and the backtest simulator."""
import numpy as np
import pandas as pd
import pytest
from scipy.optimize import minimize

from hfd import construction as C
from hfd.backtest import simulate
from hfd.qp import dense_portfolio_rows, portfolio_constraints, solve_qp, solve_qp_lowrank


def risk_model(N=40, k=3, seed=0):
    rng = np.random.default_rng(seed)
    R = 0.01 * (rng.standard_normal((300, k)) * [2.0, 1.2, 0.8, 0.6][:k]) @ rng.standard_normal((k, N)) \
        + 0.01 * rng.standard_normal((300, N)) * rng.uniform(0.5, 1.5, N)
    return C.risk_model_from_returns(R, k=k), R


def slsqp(fun, n, cons, bounds):
    res = minimize(fun, np.full(n, 1.0 / n), method="SLSQP", bounds=bounds, constraints=cons,
                   options={"ftol": 1e-15, "maxiter": 2000})
    return res.x


def test_dense_qp_matches_closed_form_gmv():
    rm, _ = risk_model()
    S = rm.cov()
    n = rm.N
    A, l, u = np.ones((1, n)), np.array([1.0]), np.array([1.0])
    res = solve_qp(2 * S, np.zeros(n), A, l, u)
    ref = np.linalg.solve(S, np.ones(n))
    np.testing.assert_allclose(res.x, ref / ref.sum(), atol=1e-7)
    assert res.status == "solved"


def test_qp_with_box_and_groups_matches_slsqp_and_lowrank_agrees():
    rm, _ = risk_model(N=25, seed=1)
    S = rm.cov()
    n = rm.N
    groups = np.repeat(np.arange(5), 5)
    A, l, u = portfolio_constraints(n, 0.0, 0.08, groups, 0.25)
    dense = solve_qp(2 * S, np.zeros(n), A, l, u)
    Ad, ld, ud = dense_portfolio_rows(n, groups, 0.25)
    pdg, W = rm.qp_terms()
    low = solve_qp_lowrank(pdg, W, np.zeros(n), Ad, ld, ud, 0.0, 0.08)
    cons = [{"type": "eq", "fun": lambda w: w.sum() - 1}]
    for g in range(5):
        cons.append({"type": "ineq", "fun": lambda w, g=g: 0.25 - w[groups == g].sum()})
    ref = slsqp(lambda w: w @ S @ w, n, cons, [(0, 0.08)] * n)
    assert dense.x @ S @ dense.x == pytest.approx(ref @ S @ ref, rel=1e-6)
    np.testing.assert_allclose(low.x, dense.x, atol=1e-6)
    np.testing.assert_allclose(dense.x, ref, atol=1e-4)


def test_min_variance_and_capped_simplex_projection():
    rm, _ = risk_model(N=30, seed=2)
    w, status = C.min_variance(rm, ub=0.1)
    assert status == "solved"
    assert w.min() >= 0 and w.max() <= 0.1 + 1e-12 and w.sum() == pytest.approx(1.0)
    S = rm.cov()
    ref = slsqp(lambda x: x @ S @ x, 30, [{"type": "eq", "fun": lambda x: x.sum() - 1}], [(0, 0.1)] * 30)
    assert w @ S @ w <= ref @ S @ ref * (1 + 1e-6)
    rng = np.random.default_rng(3)
    y = rng.standard_normal(20)
    p = C.project_capped_simplex(y, 0.2)
    ref = slsqp(lambda x: np.sum((x - y) ** 2), 20, [{"type": "eq", "fun": lambda x: x.sum() - 1}], [(0, 0.2)] * 20)
    np.testing.assert_allclose(p, ref, atol=1e-6)
    groups = np.repeat(np.arange(4), 5)
    pg = C.project_feasible(y, 0.2, groups, 0.3)
    cons = [{"type": "eq", "fun": lambda x: x.sum() - 1}] + \
           [{"type": "ineq", "fun": lambda x, g=g: 0.3 - x[groups == g].sum()} for g in range(4)]
    ref = slsqp(lambda x: np.sum((x - y) ** 2), 20, cons, [(0, 0.2)] * 20)
    np.testing.assert_allclose(pg, ref, atol=1e-6)


def test_erc_equalises_risk_contributions():
    rm, _ = risk_model(N=30, seed=4)
    w = C.erc(rm)
    rc = C.risk_contributions(w, rm)
    np.testing.assert_allclose(rc / rc.sum(), 1 / 30, rtol=1e-6)
    diag = C.RiskModel(np.zeros((4, 0)), np.zeros(0), np.array([1.0, 4.0, 9.0, 16.0]))
    np.testing.assert_allclose(C.erc(diag), np.array([1, 1 / 2, 1 / 3, 1 / 4]) / (25 / 12), rtol=1e-8)


def test_max_enb_equalises_principal_buckets():
    V = np.eye(3)
    rm = C.RiskModel(V, np.array([1.0, 4.0, 9.0]), np.full(3, 1e-10))
    w, enb = C.max_enb(rm, ub=1.0, starts=[np.full(3, 1 / 3)], max_iter=2000, tol=1e-14)
    ref = np.array([1, 1 / 2, 1 / 3]) / (11 / 6)
    np.testing.assert_allclose(w, ref, atol=1e-4)
    assert enb == pytest.approx(3.0, abs=1e-3)


def test_factor_constrained_is_neutral_and_tracks():
    rm, _ = risk_model(N=60, k=4, seed=5)
    w_ref = np.full(60, 1 / 60)
    w, how = C.factor_constrained(rm, w_ref, neutral=[1, 2, 3], ub=0.05)
    assert how == "neutral"
    np.testing.assert_allclose(rm.V[:, 1:4].T @ w, 0.0, atol=1e-7)
    assert w.min() >= -1e-12 and w.max() <= 0.05 + 1e-9 and w.sum() == pytest.approx(1.0)


def test_simulate_drift_costs_and_delisting():
    days = pd.bdate_range("2020-01-01", periods=6)
    r = pd.DataFrame({"A": [0.0, 0.10, 0.10, 0.10, 0.0, 0.0],
                      "B": [0.0, 0.00, -0.5, np.nan, np.nan, np.nan]}, index=days)
    rf = pd.Series(0.01, index=days)
    targets = {days[0]: pd.Series({"A": 0.5, "B": 0.5}), days[3]: pd.Series({"A": 1.0})}
    res = simulate(r, rf, targets, cost_bps=100)
    v = (1 + res.daily["net"]).cumprod()
    # first period: day1 A +10%, B 0; day2 A +10%, B -50% (last valid -> sold at close); day3 B cash +1%
    V1 = 0.5 * 1.1 + 0.5
    V2 = 0.5 * 1.21 + 0.25
    V3 = 0.5 * 1.331 + 0.25 * 1.01
    np.testing.assert_allclose(res.daily["gross"].iloc[:3], [V1 - 1, V2 / V1 - 1, V3 / V2 - 1], atol=1e-12)
    assert res.rebalances["turnover"].iloc[0] == pytest.approx(1.0)
    hA = 0.5 * 1.331 / V3
    assert res.rebalances["turnover"].iloc[1] == pytest.approx(1.0 - hA, rel=1e-12)   # buy A with cash
    assert res.daily["net"].iloc[0] == pytest.approx(0.99 * (1 + (V1 - 1)) - 1)
    assert len(res.daily) == 5
    assert v.iloc[-1] > 0
