"""CSV import, exposures, dynamics and shocks on synthetic data with known answers."""
import io

import numpy as np
import pandas as pd
import pytest

from hfd import dynamics, exposures, shocks
from hfd.io import align_portfolio, read_holdings_csv, read_returns_csv


def test_read_prices_wide_and_percent_returns():
    days = pd.bdate_range("2024-01-01", periods=60)
    rng = np.random.default_rng(0)
    px = 100 * np.cumprod(1 + 0.01 * rng.standard_normal((60, 2)), axis=0)
    csv = pd.DataFrame(px, index=days, columns=["AAA", "BBB"]).rename_axis("Date").to_csv()
    rets, rep = read_returns_csv(io.StringIO(csv))
    assert rep.kind == "prices" and rep.frequency == "daily"
    np.testing.assert_allclose(rets["AAA"].to_numpy(), px[1:, 0] / px[:-1, 0] - 1, rtol=1e-10)
    pct = pd.DataFrame(100 * 0.02 * rng.standard_normal((60, 2)), index=days, columns=["A", "B"]).rename_axis("date")
    rets2, rep2 = read_returns_csv(io.StringIO(pct.to_csv()))
    np.testing.assert_allclose(rets2.to_numpy(), pct.to_numpy() / 100, rtol=1e-10)
    assert any("percent" in m for m in rep2.messages)


def test_read_long_format_and_holdings():
    rows = []
    for d in pd.bdate_range("2024-01-01", periods=30):
        for a, r in (("X", 0.01), ("Y", -0.02)):
            rows.append({"Date": d.date(), "Ticker": a, "Return": r})
    rets, rep = read_returns_csv(io.StringIO(pd.DataFrame(rows).to_csv(index=False)))
    assert list(rets.columns) == ["X", "Y"] and rets.shape == (30, 2)
    h = "ticker,weight %,sector\nX,60,Tech\nY,40,Utilities\nZ,10,Tech\n"
    hold, hrep = read_holdings_csv(io.StringIO(h.replace("weight %", "weight")))
    assert hold["weight"].sum() == pytest.approx(1.0)
    assert hold.set_index("asset")["weight"]["X"] == pytest.approx(60 / 110)
    w, arep = align_portfolio(hold, rets)
    assert list(w.index) == ["X", "Y"] and w.sum() == pytest.approx(1.0)
    assert any("no return series" in m for m in arep.messages)
    q = "symbol,shares,price\nX,10,5\nY,5,10\n"
    hold2, _ = read_holdings_csv(io.StringIO(q))
    np.testing.assert_allclose(hold2["weight"], [0.5, 0.5])


def synthetic_market(T=750, seed=0, hidden_from=None):
    """Market + 3 sectors + a hidden factor shared by 2 names in each sector."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2020-01-01", periods=T)
    mkt = 0.01 * rng.standard_normal(T)
    sect = 0.006 * rng.standard_normal((T, 3))
    hidden = 0.008 * rng.standard_normal(T)
    if hidden_from is not None:
        hidden[:hidden_from] = 0.0
    cols, groups, data = [], {}, []
    for s in range(3):
        for i in range(6):
            name = f"S{s}_{i}"
            beta_h = 1.0 if i < 2 else 0.0
            r = mkt * rng.uniform(0.8, 1.2) + sect[:, s] + beta_h * hidden + 0.006 * rng.standard_normal(T)
            data.append(r)
            cols.append(name)
            groups[name] = f"Sector{s}"
    R = pd.DataFrame(np.array(data).T, index=idx, columns=cols)
    R.attrs["sectors"] = pd.DataFrame(sect, index=idx, columns=[f"G:Sector{s}" for s in range(3)])
    return R, pd.Series(groups), pd.Series(mkt, index=idx, name="MKT"), pd.Series(hidden, index=idx, name="HID")


def test_factor_regression_and_risk_decomposition():
    R, groups, mkt, hid = synthetic_market()
    F = pd.concat([mkt, hid], axis=1)
    y = 0.5 * R["S0_0"] + 0.5 * R["S1_0"]
    tab, st = exposures.factor_regression(y, F)
    assert tab.loc["MKT", "beta"] == pytest.approx(1.0, abs=0.15)
    assert tab.loc["HID", "beta"] == pytest.approx(1.0, abs=0.1)
    ab = exposures.asset_betas(R, F)
    w = pd.Series(1 / 18, index=R.columns)
    dec = exposures.factor_risk_decomposition(w, ab["B"], F.cov(), ab["resid_var"])
    assert dec["by_factor"].sum() + dec["specific_var"] == pytest.approx(dec["total_var"], rel=1e-10)
    assert dec["by_asset"].sum() == pytest.approx(dec["total_var"], rel=1e-10)


def test_pca_decomposition_and_identification():
    R, groups, mkt, hid = synthetic_market()
    w = pd.Series(1 / 18, index=R.columns)
    out = exposures.pca_decomposition(R, w, k=5)
    assert out["port_var_share"].sum() == pytest.approx(1.0, abs=1e-10)
    F = pd.concat([mkt, hid], axis=1)
    comp, fac, cc = exposures.identify_components(out["scores"], F)
    assert comp.loc["PC1", "best_factor"] == "MKT" and comp.loc["PC1", "label"] == "identified"
    assert fac.loc["MKT", "r2_on_components"] > 0.8
    # canonical correlations vs the textbook eigen-formula
    S = out["scores"].to_numpy()
    Fm = F.loc[out["scores"].index].to_numpy()
    Z = np.column_stack([S, Fm])
    C = np.cov(Z, rowvar=False)
    k = S.shape[1]
    Sxx, Syy, Sxy = C[:k, :k], C[k:, k:], C[:k, k:]
    M = np.linalg.solve(Syy, Sxy.T) @ np.linalg.solve(Sxx, Sxy)
    ref = np.sqrt(np.sort(np.linalg.eigvals(M).real)[::-1])
    np.testing.assert_allclose(cc, ref[: len(cc)], atol=1e-8)


def test_residual_pca_finds_hidden_cross_sector_factor():
    R, groups, mkt, hid = synthetic_market()
    known = pd.concat([mkt, R.attrs["sectors"]], axis=1)          # sector factors from outside the panel
    res = exposures.residual_pca(R, known, k=3)
    assert res["n_above_edge"] == 1
    corr = np.corrcoef(res["scores"]["RPC1"], hid.loc[res["scores"].index])[0, 1]
    assert abs(corr) > 0.9
    sp = exposures.group_spread(res["loadings"]["RPC1"] * np.sign(corr), groups, top=6)
    assert sp["n_groups"] == 3
    w = pd.Series(1 / 18, index=R.columns)
    ov = exposures.overlap_table(w, res["loadings"], groups)
    assert (np.sign(ov["RPC1"]) == np.sign(ov["RPC1"].iloc[0])).all()


def test_sector_factors_built_from_the_same_few_assets_bias_the_residual_count():
    """Documented artifact: equal-weighted sector factors made from the panel's own 6-name sectors
    absorb a third of the hidden factor and force residuals within a sector to sum to ~0, which
    induces negative correlations whose eigenvalues exceed the Marchenko-Pastur edge."""
    R, groups, mkt, hid = synthetic_market(T=1000, hidden_from=1000)     # no hidden factor at all
    own = pd.concat([mkt, exposures.group_factors(R, groups, market=mkt)], axis=1)
    ext = pd.concat([mkt, R.attrs["sectors"]], axis=1)
    assert exposures.residual_pca(R, own, k=3)["n_above_edge"] >= 1
    assert exposures.residual_pca(R, ext, k=3)["n_above_edge"] == 0


def test_dynamics_detect_changes():
    R, groups, mkt, hid = synthetic_market(T=1000, hidden_from=500)
    known = pd.concat([mkt, R.attrs["sectors"]], axis=1)
    em = dynamics.emerging_factors(R, known, window=250, step=125)
    assert em["n_above_edge"].iloc[0] == 0
    assert em["n_above_edge"].iloc[-1] >= 1 and em["new"].any()
    y = R["S0_0"]
    F = pd.concat([mkt, hid], axis=1)
    tab = dynamics.beta_change_test(y, mkt.to_frame(), R.index[500])
    assert tab.attrs["p"] > 0.001                       # market beta did not change
    rb = dynamics.rolling_betas(y, F, window=250, step=50)
    early = rb.index <= R.index[499]                    # hidden factor identically 0: rank-deficient
    assert rb.loc[early, "MKT"].isna().all()
    assert rb.loc[~early, "MKT"].between(0.5, 1.5).all()
    cb = dynamics.correlation_breakdowns(R, window=250)
    assert len(cb) == 3
    ar = dynamics.absorption_ratio(R, window=250, halflife=125, step=50)
    assert ar["AR"].between(0, 1).all() and (ar["AR"] >= ar["PC1"]).all()
    rs = dynamics.rolling_structure(R, pd.Series(1 / 18, index=R.columns), window=250, step=250)
    assert rs["port_enb"].gt(1).all()


def test_shock_simulator():
    idx = pd.bdate_range("2020-02-18", periods=30)
    F = pd.DataFrame({"MKT": 0.01, "RATES": -0.002}, index=idx)
    betas = pd.Series({"MKT": 1.2, "RATES": 0.5})
    out = shocks.simulate_episode(betas, F, "2020-02-19", "2020-03-23")
    n = out["days"]
    assert out["predicted"] == pytest.approx(1.2 * (1.01 ** n - 1) + 0.5 * (0.998 ** n - 1))
    tab = shocks.all_episodes(betas, F)
    assert "COVID crash 2020" in tab.index
    assert tab.loc["COVID crash 2020", "predicted"] == pytest.approx(out["predicted"])
    F2 = F.copy()
    F2.loc[F2.index[:5], "RATES"] = np.nan                  # a factor without data -> incomplete
    tab2 = shocks.all_episodes(betas, F2)
    assert np.isnan(tab2.loc["COVID crash 2020", "predicted"]) and "RATES" in tab2.loc["COVID crash 2020", "factors_missing"]
