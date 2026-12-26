"""COR's CoreSite days in the frozen Yahoo panel (hfd.frozenfix) on a synthetic Yahoo chart: no files, no network."""
import numpy as np
import pandas as pd
import pytest

from hfd import frozenfix as FF

LISTED = ("2019-03-28", "2019-06-27")


def ts(day):
    """Yahoo's daily timestamps: the session's open, 09:30 New York time."""
    return int(pd.Timestamp(f"{day} 09:30", tz="America/New_York").timestamp())


def chart(closes: dict, divs: dict) -> dict:
    days = sorted(closes)
    return {"chart": {"result": [{
        "timestamp": [ts(d) for d in days],
        "indicators": {"quote": [{"close": [closes[d] for d in days]}]},
        "events": {"dividends": {str(ts(d)): {"amount": a, "date": ts(d)} for d, a in divs.items()}}}]}}


def sample():
    closes = {"2019-02-14": 80.0, "2019-02-15": 81.0, "2019-03-27": 84.0, "2019-03-28": 85.0,
              "2019-06-26": 90.0, "2019-06-27": 88.0}
    divs = {"2019-02-15": 0.40, "2019-03-28": 1.10, "2019-06-27": 1.22}          # own (February), CoreSite, CoreSite
    panel = pd.Series({pd.Timestamp("2019-03-28"): (85.0 + 1.10) / 84.0 - 1, pd.Timestamp("2019-06-27"): (88.0 + 1.22) / 90.0 - 1,
                       pd.Timestamp("2019-02-15"): (81.0 + 0.40) / 80.0 - 1})
    return closes, divs, panel


def test_chart_frame_reads_closes_and_dividends_by_new_york_date():
    closes, divs, _ = sample()
    close, d = FF.chart_frame(chart(closes, divs))
    assert close.index[0] == pd.Timestamp("2019-02-14") and close.iloc[-1] == 88.0
    assert d[pd.Timestamp("2019-03-28")] == [1.10]


def test_corrected_values_are_cencoras_own_price_return():
    closes, divs, panel = sample()
    vals, problems = FF.corrected_values(chart(closes, divs), panel, days=LISTED)
    assert problems == []
    assert list(vals["date"]) == [pd.Timestamp(d) for d in LISTED] and set(vals["ticker"]) == {"COR"}
    assert vals["value"].tolist() == pytest.approx([85.0 / 84.0 - 1, 88.0 / 90.0 - 1])


def test_corrected_values_stop_when_the_cache_or_the_panel_disagree():
    closes, divs, panel = sample()
    bad = panel.copy()
    bad[pd.Timestamp("2019-03-28")] += 0.001                                      # not the panel's booking
    assert any("panel's value" in p for p in FF.corrected_values(chart(closes, divs), bad, days=LISTED)[1])
    no_div = {k: v for k, v in divs.items() if k != "2019-06-27"}
    assert any("0 dividends" in p for p in FF.corrected_values(chart(closes, no_div), panel, days=LISTED)[1])
    odd = {**divs, "2019-04-15": 0.40}                                            # outside Cencora's months, not listed
    assert any("outside Cencora's months" in p for p in FF.corrected_values(chart(closes, odd), panel, days=LISTED)[1])
    own = ("2019-02-15", "2019-03-28")                                            # a listed day in an own month
    assert any("months of Cencora" in p or "month of Cencora" in p
               for p in FF.corrected_values(chart(closes, divs), panel, days=own)[1])


def test_apply_replaces_listed_days_or_sets_them_missing(tmp_path):
    ix = pd.DatetimeIndex(["2019-03-27", "2019-03-28", "2019-06-27"])
    tr = pd.DataFrame({"COR": [0.001, 0.02, 0.003], "AAA": [0.0, 0.0, 0.0]}, index=ix)
    vals = pd.DataFrame({"date": [pd.Timestamp("2019-03-28")], "ticker": ["COR"], "value": [0.012]})
    FF.save_values(tmp_path, vals)
    out, info = FF.apply(tr, FF.load_values(tmp_path), days=LISTED + ("2030-01-02",))
    assert out.at[pd.Timestamp("2019-03-28"), "COR"] == 0.012 and np.isnan(out.at[pd.Timestamp("2019-06-27"), "COR"])
    assert out["AAA"].equals(tr["AAA"]) and tr.at[pd.Timestamp("2019-03-28"), "COR"] == 0.02
    assert info == {"rule_id": FF.RULE_ID, "ticker": "COR", "listed": 3, "replaced": 1,
                    "set_missing": ["COR 2019-06-27"], "not_in_panel": ["COR 2030-01-02"]}
    out, info = FF.apply(tr, FF.load_values(tmp_path / "none"), days=LISTED)        # no file: missing, never the old value
    assert out.loc[[pd.Timestamp(d) for d in LISTED], "COR"].isna().all() and info["replaced"] == 0
    assert "0.012" not in repr(info)


def test_the_listed_days_are_the_coresite_ex_dates_from_2019_to_2021():
    assert len(FF.DAYS) == 12 and FF.DAYS[0] == "2019-03-28" and FF.DAYS[-1] == "2021-12-01"
    assert FF.IN_CALIBRATION == ("2020-09-29", "2020-12-30", "2021-03-30", "2021-06-29", "2021-09-29", "2021-12-01")
    assert all(pd.Timestamp(d).month in (3, 6, 9, 12) for d in FF.DAYS)
