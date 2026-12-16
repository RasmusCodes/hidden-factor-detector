"""The overlap test of docs/alpaca_overlap_rule.md on synthetic data: what passes, what fails each
condition, and how corporate-action days are classified."""
import numpy as np
import pandas as pd
import pytest

from hfd import overlap as OV
from hfd import sources as S

DAYS = S.nyse_days("2025-12-01", "2026-11-12")
STOCKS = [f"S{i:02d}" for i in range(60)]
UNIVERSE = STOCKS + list(OV.ETFS)


def synthetic(seed=0):
    """Yahoo and Alpaca frames that agree: Alpaca raw = split = all except on dividend days, where the
    all-adjusted return adds the dividend; Yahoo stocks = Alpaca all, Yahoo ETFs = log(1 + all)."""
    rng = np.random.default_rng(seed)
    raw = pd.DataFrame(rng.normal(0, 0.015, (len(DAYS), len(UNIVERSE))), index=DAYS, columns=UNIVERSE)
    split = raw.copy()
    all_ = raw.copy()
    for j, c in enumerate(UNIVERSE):                                     # four quarterly dividends of 30 bp
        for k in (40, 100, 160, 215):
            all_.iloc[k, j] += 0.003
    yahoo = all_.copy()
    for c in OV.ETFS:
        yahoo[c] = np.log1p(all_[c])
    return yahoo, raw, split, all_


def test_classify_split_large_small_ordinary():
    ix = pd.to_datetime(["2026-05-01", "2026-05-04", "2026-05-05", "2026-05-06", "2026-06-01"])
    raw = pd.DataFrame({"FDX": [0.01, -0.49, 0.01, 0.01, 0.01]}, index=ix)
    split = pd.DataFrame({"FDX": [0.01, 0.02, 0.01, 0.01, 0.01]}, index=ix)
    all_ = pd.DataFrame({"FDX": [0.01, 0.02, 0.013, 0.09, 0.012]}, index=ix)
    c = OV.classify(raw, split, all_)["FDX"].tolist()
    assert c == ["ordinary", "split", "small", "large", "large"]          # 06-01 is a named spin-off day
    all_.iloc[0, 0] = np.nan
    assert pd.isna(OV.classify(raw, split, all_).iloc[0, 0])


def test_identical_sources_pass():
    res = OV.evaluate(*synthetic(), UNIVERSE)
    assert res["passed"], res["conditions"]
    assert res["conditions"]["P2"]["tested"] == 60 and res["conditions"]["P4"]["value"]["median_bp"] == 0.0
    assert res["day_classes"]["small"] == 63 * 4 and res["rule_id"] == "alpaca-overlap-v1"


def test_a_missed_dividend_fails_the_stock_and_two_fail_the_switch():
    y, raw, split, all_ = synthetic()
    k = 100
    y.iloc[k, 0] -= 0.006                                                # Yahoo misses a 60 bp dividend
    res = OV.evaluate(y, raw, split, all_, UNIVERSE)
    assert [f["name"] for f in res["failures"]] == ["S00"] and res["failures"][0]["failed"] == ["S5"]
    assert res["conditions"]["P2"]["pass"]                                # 59 of 60 = 98.3%
    y.iloc[k, 1] -= 0.006
    res = OV.evaluate(y, raw, split, all_, UNIVERSE)
    assert not res["conditions"]["P2"]["pass"] and not res["passed"]


def test_noisy_closes_fail_s1_s2_and_p4():
    y, raw, split, all_ = synthetic()
    noise = np.random.default_rng(1).normal(0, 0.0004, all_.shape)      # ~4 bp disagreement every day
    res = OV.evaluate(y, raw + noise, split + noise, all_ + noise, UNIVERSE)
    assert not res["conditions"]["P4"]["pass"] and not res["conditions"]["P2"]["pass"]
    assert "S1" in res["failures"][0]["failed"]


def test_an_etf_failure_fails_p3():
    y, raw, split, all_ = synthetic()
    y.loc["2026-03-02":"2026-03-31", "IWD"] += 0.002
    res = OV.evaluate(y, raw, split, all_, UNIVERSE)
    assert not res["conditions"]["P3"]["pass"] and res["conditions"]["P3"]["value"]["IWD"] is False
    assert res["conditions"]["P2"]["pass"]                                # ETFs do not count in P2


def test_missing_names_fail_p1_and_short_histories_are_not_tested():
    y, raw, split, all_ = synthetic()
    for f in (raw, split, all_):
        f.loc[:, ["S58", "S59"]] = np.nan
    res = OV.evaluate(y, raw, split, all_, UNIVERSE)
    assert not res["conditions"]["P1"]["pass"] and res["conditions"]["P1"]["missing"] == ["S58", "S59"]
    y, raw, split, all_ = synthetic()
    y.loc[:"2026-07-31", "S10"] = np.nan                                 # a mid-2026 listing: about 70 days
    res = OV.evaluate(y, raw, split, all_, UNIVERSE)
    assert res["too_short"] == ["S10"] and res["conditions"]["P2"]["tested"] == 59 and res["passed"]


def test_large_distributions_are_excluded_and_listed():
    y, raw, split, all_ = synthetic()
    names = STOCKS[:3] + ["FDX"] + STOCKS[3:]
    y, raw, split, all_ = (f.rename(columns={"S59": "FDX"}) for f in (y, raw, split, all_))
    y.loc["2026-06-01", "FDX"] = 0.0415                                  # Yahoo: open-to-close return
    res = OV.evaluate(y, raw, split, all_, [n for n in names if n != "S59"] + list(OV.ETFS))
    assert res["passed"]
    assert [(x["name"], x["date"]) for x in res["large_distributions"]] == [("FDX", "2026-06-01")]


def test_back_history_check():
    ix = S.nyse_days("2015-12-31", "2025-12-31")
    rng = np.random.default_rng(2)
    y = pd.DataFrame(rng.normal(0.0004, 0.015, (len(ix), 5)), index=ix, columns=list("ABCDE"))
    b = OV.back_history(y, y.copy(), list("ABCDE"))
    assert b["pass"] and b["median_abs_diff_pp"] == 0.0 and b["stocks"] == 5
    b = OV.back_history(y, y + 0.0001, list("ABCDE"))                    # 1 bp a day: about 2.5 points a year
    assert not b["pass"] and b["median_abs_diff_pp"] == pytest.approx(2.9, abs=0.6)
