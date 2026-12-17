"""The overlap test of docs/alpaca_overlap_rule.md on synthetic data: what passes, what fails each
condition under each feed's rule, and how corporate-action days are classified."""
import numpy as np
import pandas as pd
import pytest

from hfd import overlap as OV
from hfd import sources as S

DAYS = S.nyse_days("2025-12-01", "2026-11-12")
STOCKS = [f"S{i:02d}" for i in range(60)]
UNIVERSE = STOCKS + list(OV.ETFS)
GROUPS = {"G:A": STOCKS[:20], "G:B": STOCKS[20:40], "G:C": STOCKS[40:], "SEMIS": STOCKS[:8],
          "AI_INFRA": STOCKS[8:16], "POWER": STOCKS[16:24]}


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


def close_gaps(n, sd, seed):
    """What a close that is not the official close adds to a return: d_t = e_t - e_(t-1), with a close
    gap e ~ N(0, sd) per day (the same for the raw, split and all-adjusted bars of one feed)."""
    e = np.random.default_rng(seed).normal(0, sd, (len(DAYS) + 1, n))
    return e[1:] - e[:-1]


def with_gaps(frames, gaps: pd.DataFrame):
    return [f + gaps for f in frames]


def test_classify_split_large_small_ordinary():
    ix = pd.to_datetime(["2026-05-01", "2026-05-04", "2026-05-05", "2026-05-06", "2026-06-01"])
    raw = pd.DataFrame({"FDX": [0.01, -0.49, 0.01, 0.01, 0.01]}, index=ix)
    split = pd.DataFrame({"FDX": [0.01, 0.02, 0.01, 0.01, 0.01]}, index=ix)
    all_ = pd.DataFrame({"FDX": [0.01, 0.02, 0.013, 0.09, 0.012]}, index=ix)
    c = OV.classify(raw, split, all_)["FDX"].tolist()
    assert c == ["ordinary", "split", "small", "large", "large"]          # 06-01 is a named spin-off day
    all_.iloc[0, 0] = np.nan
    assert pd.isna(OV.classify(raw, split, all_).iloc[0, 0])


# ---- SIP feed: rule alpaca-overlap-v1, unchanged ------------------------------------------------------

def test_identical_sources_pass():
    res = OV.evaluate(*synthetic(), UNIVERSE, feed="sip")
    assert res["passed"], res["conditions"]
    assert res["conditions"]["P2"]["tested"] == 60 and res["conditions"]["P4"]["value"]["median_bp"] == 0.0
    assert res["day_classes"]["small"] == 63 * 4 and res["rule_id"] == "alpaca-overlap-v1" and res["feed"] == "sip"
    assert "P6" not in res["conditions"] and res["thresholds"]["s1_median"] == 1e-4


def test_a_missed_dividend_fails_the_stock_and_two_fail_the_switch():
    y, raw, split, all_ = synthetic()
    k = 100
    y.iloc[k, 0] -= 0.006                                                # Yahoo misses a 60 bp dividend
    res = OV.evaluate(y, raw, split, all_, UNIVERSE, feed="sip")
    assert [f["name"] for f in res["failures"]] == ["S00"] and res["failures"][0]["failed"] == ["S5"]
    assert res["conditions"]["P2"]["pass"]                                # 59 of 60 = 98.3%
    y.iloc[k, 1] -= 0.006
    res = OV.evaluate(y, raw, split, all_, UNIVERSE, feed="sip")
    assert not res["conditions"]["P2"]["pass"] and not res["passed"]


def test_noisy_closes_fail_s1_s2_and_p4():
    y, raw, split, all_ = synthetic()
    noise = np.random.default_rng(1).normal(0, 0.0004, all_.shape)      # ~4 bp disagreement every day
    res = OV.evaluate(y, raw + noise, split + noise, all_ + noise, UNIVERSE, feed="sip")
    assert not res["conditions"]["P4"]["pass"] and not res["conditions"]["P2"]["pass"]
    assert "S1" in res["failures"][0]["failed"]


def test_an_etf_failure_fails_p3():
    y, raw, split, all_ = synthetic()
    y.loc["2026-03-02":"2026-03-31", "IWD"] += 0.002
    res = OV.evaluate(y, raw, split, all_, UNIVERSE, feed="sip")
    assert not res["conditions"]["P3"]["pass"] and res["conditions"]["P3"]["value"]["IWD"] is False
    assert res["conditions"]["P2"]["pass"]                                # ETFs do not count in P2


def test_missing_names_fail_p1_and_short_histories_are_not_tested():
    y, raw, split, all_ = synthetic()
    for f in (raw, split, all_):
        f.loc[:, ["S58", "S59"]] = np.nan
    res = OV.evaluate(y, raw, split, all_, UNIVERSE, feed="sip")
    assert not res["conditions"]["P1"]["pass"] and res["conditions"]["P1"]["missing"] == ["S58", "S59"]
    y, raw, split, all_ = synthetic()
    y.loc[:"2026-07-31", "S10"] = np.nan                                 # a mid-2026 listing: about 70 days
    res = OV.evaluate(y, raw, split, all_, UNIVERSE, feed="sip")
    assert res["too_short"] == ["S10"] and res["conditions"]["P2"]["tested"] == 59 and res["passed"]


def test_large_distributions_are_excluded_and_listed():
    y, raw, split, all_ = synthetic()
    names = STOCKS[:3] + ["FDX"] + STOCKS[3:]
    y, raw, split, all_ = (f.rename(columns={"S59": "FDX"}) for f in (y, raw, split, all_))
    y.loc["2026-06-01", "FDX"] = 0.0415                                  # Yahoo: open-to-close return
    res = OV.evaluate(y, raw, split, all_, [n for n in names if n != "S59"] + list(OV.ETFS), feed="sip")
    assert res["passed"]
    assert [(x["name"], x["date"]) for x in res["large_distributions"]] == [("FDX", "2026-06-01")]


# ---- IEX feed: rule alpaca-overlap-iex-v1 (Amendment 1) ---------------------------------------------

def test_iex_close_gaps_pass_the_iex_rule_and_fail_v1():
    y, raw, split, all_ = synthetic()
    gaps = pd.DataFrame(0.0, index=DAYS, columns=UNIVERSE)
    gaps[STOCKS] = close_gaps(len(STOCKS), 0.0005, seed=3)              # 5 bp close gaps on the stocks
    gaps[list(OV.ETFS)] = close_gaps(3, 0.00015, seed=4)                # 1.5 bp on the ETFs
    a = with_gaps((raw, split, all_), gaps)
    iex = OV.evaluate(y, *a, UNIVERSE, feed="iex", groups=GROUPS)
    assert iex["passed"], iex["conditions"]
    assert iex["rule_id"] == "alpaca-overlap-iex-v1" and iex["feed"] == "iex" and iex["thresholds"]["p6_corr"] == 0.995
    assert set(iex["conditions"]) == {"P1", "P2", "P3", "P4", "P5", "P6"} and iex["day_classes"]["small"] == 63 * 4
    sip = OV.evaluate(y, *a, UNIVERSE, feed="sip")
    assert not sip["passed"] and not sip["conditions"]["P4"]["pass"] and not sip["conditions"]["P2"]["pass"]


def test_iex_missing_bars_fail_s6_and_cannot_make_a_stock_too_short():
    y, raw, split, all_ = synthetic()
    rng = np.random.default_rng(5)
    win = DAYS[DAYS >= "2026-01-02"]
    few = rng.choice(win, 15, replace=False)                            # about 7% of the window
    many = rng.choice(win, int(len(win) * 0.6), replace=False)
    for f in (raw, split, all_):
        f.loc[few, "S00"] = np.nan
        f.loc[many, "S01"] = np.nan
    res = OV.evaluate(y, raw, split, all_, UNIVERSE, feed="iex", groups=GROUPS)
    fails = {f["name"]: f["failed"] for f in res["failures"]}
    assert fails["S00"] == ["S6"] and "S6" in fails["S01"]
    assert res["too_short"] == [] and res["conditions"]["P2"]["tested"] == 60
    assert res["names"]["S00"]["s6_day_cover"] == pytest.approx(1 - 15 / len(win), abs=1e-4)
    v1 = OV.evaluate(y, raw, split, all_, UNIVERSE, feed="sip")         # v1: no S6, S01 is "too short"
    assert "S01" in v1["too_short"] and "S00" not in {f["name"] for f in v1["failures"]}


def test_iex_p6_catches_close_gaps_that_do_not_average_out():
    y, raw, split, all_ = synthetic()
    gaps = pd.DataFrame(0.0, index=DAYS, columns=UNIVERSE)
    common = close_gaps(1, 0.0015, seed=6)[:, 0]                         # one 15 bp gap shared by G:A's names
    for c in GROUPS["G:A"]:
        gaps[c] = common
    res = OV.evaluate(y, *with_gaps((raw, split, all_), gaps), UNIVERSE, feed="iex", groups=GROUPS)
    c = res["conditions"]
    assert c["P2"]["pass"] and c["P4"]["pass"] and c["P3"]["pass"]       # every stock passes on its own
    assert not c["P6"]["pass"] and "G:A" in c["P6"]["failing"] and "G:B" not in c["P6"]["failing"]
    assert not res["passed"]


def test_iex_growth_spread_is_checked_apart_from_each_etf():
    y, raw, split, all_ = synthetic()
    s = np.random.default_rng(7).normal(0, 0.002, len(DAYS))           # IWF - IWD: a 20 bp daily spread
    for f in (raw, split, all_):
        f["IWD"] = f["IWF"] - s
    y["IWD"] = np.log1p(all_["IWD"])
    gaps = pd.DataFrame(0.0, index=DAYS, columns=UNIVERSE)
    gaps["IWF"] = close_gaps(1, 0.0002, seed=8)[:, 0]                   # 2 bp close gaps on IWF alone
    p3 = OV.evaluate(y, *with_gaps((raw, split, all_), gaps), UNIVERSE, feed="iex", groups=GROUPS)["conditions"]["P3"]
    assert all(p3["value"].values())                                     # each ETF passes S1-S6
    assert p3["spread_corr"] < 0.995 and not p3["pass"]


def test_the_feed_must_be_named_and_the_iex_rule_needs_the_factor_groups():
    args = synthetic()
    with pytest.raises(TypeError):
        OV.evaluate(*args, UNIVERSE)
    with pytest.raises(ValueError, match="unknown Alpaca feed"):
        OV.evaluate(*args, UNIVERSE, feed="otc")
    with pytest.raises(ValueError, match="P6"):
        OV.evaluate(*args, UNIVERSE, feed="iex")


def test_factor_groups_and_group_factor_follow_the_build():
    sec = pd.DataFrame({"sid": ["NVDA", "AMD", "XOM", "OLD", "VST"],
                        "gics_sector": ["Information Technology"] * 2 + ["Energy"] * 2 + ["Utilities"],
                        "gics_sub_industry": ["Semiconductors"] * 2 + ["Integrated Oil & Gas"] * 2 + ["Electric Utilities"],
                        "is_current_member": [True, True, True, False, True]})
    g = OV.factor_groups(sec, ["NVDA", "AMD", "XOM", "VST", "ANET"])
    assert g["G:Information Technology"] == ["NVDA", "AMD"] and g["G:Energy"] == ["XOM"]
    assert g["SEMIS"] == ["NVDA", "AMD"] and g["AI_INFRA"] == ["ANET"] and g["POWER"] == ["VST"]
    ix = pd.to_datetime(["2026-01-05", "2026-01-06"])
    R = pd.DataFrame({"A": [0.01, 0.02], "B": [0.03, np.nan], "C": [0.02, np.nan], "D": [0.0, 0.01]}, index=ix)
    f = OV.group_factor(R, ["A", "B", "C", "D", "Z"], pd.Series([0.005, 0.0], index=ix))
    assert f.iloc[0] == pytest.approx(0.015 - 0.005) and np.isnan(f.iloc[1])   # day 2: only two names


def test_back_history_check():
    ix = S.nyse_days("2015-12-31", "2025-12-31")
    rng = np.random.default_rng(2)
    y = pd.DataFrame(rng.normal(0.0004, 0.015, (len(ix), 5)), index=ix, columns=list("ABCDE"))
    b = OV.back_history(y, y.copy(), list("ABCDE"))
    assert b["pass"] and b["median_abs_diff_pp"] == 0.0 and b["stocks"] == 5
    b = OV.back_history(y, y + 0.0001, list("ABCDE"))                    # 1 bp a day: about 2.5 points a year
    assert not b["pass"] and b["median_abs_diff_pp"] == pytest.approx(2.9, abs=0.6)
