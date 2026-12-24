"""The local factors (MKT_SPY, GROWTH, SEMIS, AI_INFRA, POWER, GICS sectors) are built from simple
returns, although SPY / IWF / IWD are stored as log returns (correction of 2026-12-24). Synthetic data."""
import numpy as np
import pandas as pd

from hfd import factors as fl
from hfd.build import etf_simple, group_factor, local_factors

CAL = pd.bdate_range("1998-12-01", periods=80)            # spans the GICS sectors' 1999-01-04 start
RF = pd.Series(0.0001, index=CAL)


def frames(seed: int = 0):
    """ETF log returns, and a stock panel in which every stock returns exactly what SPY returns."""
    rng = np.random.default_rng(seed)
    etf = pd.DataFrame(rng.normal(0.0, 0.03, (len(CAL), 3)), index=CAL, columns=["SPY", "IWF", "IWD"])
    semis = ["CHIPA", "CHIPB", "CHIPC"]
    names = semis + fl.AI_INFRA_NAMES[:4] + fl.POWER_NAMES[:4] + ["BANKA", "BANKB", "BANKC"]
    tr = pd.DataFrame({n: np.expm1(etf["SPY"]) for n in names})
    sector = (["Information Technology"] * (len(semis) + 4) + ["Utilities"] * 4 + ["Financials"] * 3)
    sub = ["Semiconductors"] * len(semis) + ["Other"] * (len(names) - len(semis))
    gics = pd.DataFrame({"gics_sector": sector, "gics_sub_industry": sub}, index=names)
    return etf, tr, gics


def test_factors_of_stocks_that_track_spy_are_zero():
    etf, tr, gics = frames()
    loc, sect, used = local_factors(etf, tr, gics, CAL, RF)
    assert used["SEMIS"] == ["CHIPA", "CHIPB", "CHIPC"] and used["AI_INFRA"] == fl.AI_INFRA_NAMES[:4]
    assert np.allclose(loc[["SEMIS", "AI_INFRA", "POWER"]].to_numpy(), 0.0, atol=1e-15)
    assert set(sect.columns) == {"G:Information Technology", "G:Utilities", "G:Financials"}
    assert sect.index.min() == pd.Timestamp("1999-01-04")
    assert np.allclose(sect.to_numpy(), 0.0, atol=1e-15)
    # the construction before the correction (simple stock returns minus SPY's log return) is not zero
    old = tr.mean(axis=1) - etf["SPY"]
    assert old.abs().max() > 1e-4 and (old > 0).all()      # exp(x) - 1 - x > 0: a drift of about var/2 a day


def test_mkt_spy_and_growth_are_simple_returns():
    etf, tr, gics = frames(1)
    loc, _, _ = local_factors(etf, tr, gics, CAL, RF)
    # MKT_SPY + RF compounds to SPY's growth, which the log returns sum to
    assert np.isclose((1.0 + loc["MKT_SPY"] + RF).prod(), np.exp(etf["SPY"].sum()), rtol=1e-12)
    assert np.allclose(loc["GROWTH"], np.expm1(etf["IWF"]) - np.expm1(etf["IWD"]))
    assert np.allclose(etf_simple(etf), np.expm1(etf))
    # without the stock panel only the ETF factors are built
    only, sect, used = local_factors(etf, None, None, CAL, RF)
    assert list(only.columns) == ["MKT_SPY", "GROWTH"] and sect is None and used == {}


def test_group_factor_needs_three_names_with_a_return():
    etf, tr, _ = frames(2)
    spy = np.expm1(etf["SPY"])
    tr = tr[["CHIPA", "CHIPB", "CHIPC"]].copy()
    tr.iloc[5, 0] = np.nan                                 # only two names on day 5
    tr.iloc[6, 0] = tr.iloc[6, 0] + 0.03                   # one name 3% above SPY on day 6
    f, used = group_factor(tr, ["CHIPA", "CHIPB", "CHIPC", "NOTHERE"], spy)
    assert used == ["CHIPA", "CHIPB", "CHIPC"]
    assert np.isnan(f.iloc[5]) and np.isclose(f.iloc[6], 0.01) and np.isclose(f.iloc[7], 0.0)
