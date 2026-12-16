"""Public-source parsers, the download guard, calendar alignment and the factor-set constants (all offline)."""
import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from hfd import factors as fl
from hfd import sources as S
from hfd.build import OIL_RETIRED, series_end_summary, zero_coupon_return

FRENCH_TEXT = """This file was created by CMPT_ME_BEME_RETS_DAILY using the 202610 CRSP database.

,Mkt-RF,SMB,HML,RF
19260701,    0.09,   -0.25,   -0.27,    0.01
19260702,    0.45,   -0.33,   -0.06,    0.01

  Equal Weighted Returns -- Daily
,Agric,Food
19260701,  -99.99,    1.00
19260702,    0.50,  -999
"""


def test_parse_french_text_tables_percent_and_missing():
    a = S.parse_french_text(FRENCH_TEXT, 0)
    assert list(a.columns) == ["Mkt-RF", "SMB", "HML", "RF"]
    assert list(a.index) == [pd.Timestamp("1926-07-01"), pd.Timestamp("1926-07-02")]
    assert a.loc["1926-07-02", "Mkt-RF"] == pytest.approx(0.0045)
    b = S.parse_french_text(FRENCH_TEXT, 1)
    assert np.isnan(b.loc["1926-07-01", "Agric"]) and np.isnan(b.loc["1926-07-02", "Food"])
    assert b.loc["1926-07-01", "Food"] == pytest.approx(0.01)
    with pytest.raises(ValueError):
        S.parse_french_text(FRENCH_TEXT, 2)


def test_parse_gsw_columns_and_missing():
    text = "Series: zero yields\n\nDate,BETA0,SVENY01,SVENY10\n2026-12-02,1.0,4.20,NA\n2026-12-01,1.0,4.10,4.50\n"
    g = S.parse_gsw(text)
    assert list(g.columns) == ["1.0", "10.0"]
    assert g.index.is_monotonic_increasing
    assert g.loc["2026-12-01", "10.0"] == pytest.approx(4.5) and np.isnan(g.loc["2026-12-02", "10.0"])


def test_parse_treasury_concatenates_years_and_keeps_last_duplicate(tmp_path):
    (tmp_path / "2025.csv").write_text("Date,10 Yr,3 Mo\n12/31/2025,4.10,3.90\n12/30/2025,4.00,3.95\n")
    (tmp_path / "2026.csv").write_text("Date,10 Yr,3 Mo\n01/02/2026,4.20,3.85\n12/31/2025,4.11,3.91\n")
    t = S.parse_treasury(tmp_path)
    assert list(t.index) == [pd.Timestamp("2025-12-30"), pd.Timestamp("2025-12-31"), pd.Timestamp("2026-01-02")]
    assert t.loc["2025-12-31", "10 Yr"] == pytest.approx(4.11)


def test_price_returns_skip_non_positive_prices():
    p = pd.Series([10.0, 11.0, -5.0, 12.1], index=pd.to_datetime(["2020-04-16", "2020-04-17", "2020-04-20", "2020-04-21"]))
    r = S.price_returns(p)
    assert list(r.index) == [pd.Timestamp("2020-04-17"), pd.Timestamp("2020-04-21")]
    assert r.to_numpy() == pytest.approx([0.1, 0.1])


def test_on_calendar_carries_moves_and_fills_inside_span_only():
    cal = pd.to_datetime(["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08", "2026-01-09"])
    # a move on Saturday 01-03 lands on Monday 01-05 together with Monday's own move; 01-06 is missing
    r = pd.Series([0.01, 0.02, 0.03], index=pd.to_datetime(["2026-01-03", "2026-01-05", "2026-01-07"]))
    out, n = S.on_calendar(r, cal)
    assert out["2026-01-05"] == pytest.approx(1.01 * 1.02 - 1)
    assert out["2026-01-06"] == 0.0 and n == 1
    assert out["2026-01-07"] == pytest.approx(0.03)
    assert out[["2026-01-08", "2026-01-09"]].isna().all()          # after the series ends
    d, n2 = S.on_calendar_changes(r, cal)
    assert d["2026-01-05"] == pytest.approx(0.03) and n2 == 1


def test_yoy_growth():
    lv = pd.Series(np.r_[np.full(12, 100.0), np.full(12, 200.0)], index=pd.date_range("2020-01-31", periods=24, freq="ME"))
    g = S.yoy_growth(lv)
    assert g.iloc[:12].isna().all() and g.iloc[12:].to_numpy() == pytest.approx(np.log(2.0))


def test_nyse_holidays_and_days():
    assert S.nyse_holidays(2026) == {date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3),
                                     date(2026, 5, 25), date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7),
                                     date(2026, 11, 26), date(2026, 12, 25)}
    h27 = S.nyse_holidays(2027)                    # Jan 1 Friday, July 4 Sunday, Dec 25 Saturday
    assert {date(2027, 1, 1), date(2027, 7, 5), date(2027, 12, 24)} <= h27
    assert date(2021, 12, 31) not in S.nyse_holidays(2021)   # New Year on a Saturday is not observed
    assert date(2021, 6, 18) not in S.nyse_holidays(2021)    # Juneteenth only from 2022
    days = S.nyse_days("2026-11-25", "2026-11-30")
    assert [d.strftime("%m-%d") for d in days] == ["11-25", "11-27", "11-30"]


def test_download_guard_detects_wrong_payloads():
    assert S._looks_right(b"<html><body>error</body></html>" + b" " * 64, "csv", "Date") is not None
    assert S._looks_right(b"Date,10 Yr\n" + b"0" * 80, "csv", "Date") is None
    assert S._looks_right(b"not a zip" * 20, "zip", None) == "not a zip file"
    assert S._looks_right(b"\xd0\xcf\x11\xe0" + b"\0" * 80, "xls", None) is None
    assert S._looks_right(b"tiny", "csv", None) == "only 4 bytes"


class _Resp:
    def __init__(self, status, content):
        self.status_code, self.content, self.headers = status, content, {"Last-Modified": "Tue, 08 Dec 2026 10:00:00 GMT"}


class _Session:
    def __init__(self, responses):
        self.responses = list(responses)

    def get(self, url, headers=None, timeout=None):
        assert headers and "User-Agent" in headers
        return self.responses.pop(0)


def test_fetch_replaces_only_good_downloads_and_logs(tmp_path):
    dest = tmp_path / "x.csv"
    good = b"Date,10 Yr\n" + b"1" * 80
    e1 = S.fetch("https://example.invalid/x.csv", dest, "csv", expect="Date", session=_Session([_Resp(200, good)]))
    assert e1["status"] == "updated" and dest.read_bytes() == good
    e2 = S.fetch("https://example.invalid/x.csv", dest, "csv", expect="Date", session=_Session([_Resp(200, good)]))
    assert e2["status"] == "unchanged"
    bad = [_Resp(200, b"<html>maintenance</html>" + b" " * 80), _Resp(503, b"")]
    e3 = S.fetch("https://example.invalid/x.csv", dest, "csv", expect="Date", retries=1, session=_Session(bad))
    assert e3["status"] == "failed" and e3["kept_previous"] and dest.read_bytes() == good
    S.write_fetch_log(tmp_path, {"x": e1})
    S.write_fetch_log(tmp_path, {"x": e3})
    log = json.loads((tmp_path / "fetch_log.json").read_text())
    assert log["x"]["status"] == "failed" and log["x"]["last_success_utc"] == e1["fetched_utc"]


def test_user_agent_carries_no_personal_details():
    ua = S.USER_AGENT.lower()
    assert "@" not in ua and "github" not in ua and "rasmus" not in ua


def test_zero_coupon_return_on_a_flat_curve_is_carry():
    y = pd.DataFrame({"9.0": [4.0, 4.0], "10.0": [4.0, 4.0]}, index=pd.to_datetime(["2026-12-01", "2026-12-02"]))
    r = zero_coupon_return(y, 10.0)
    assert r.iloc[0] == pytest.approx(np.exp(0.04 / 365.25) - 1, rel=1e-12)


def test_series_end_summary_rows():
    man = {"sources": {
        "french_ff3": {"end": "2026-10-30", "fetch_status": "updated", "fetched_utc": "2026-12-12T03:00:00+00:00"},
        "french_ff5": {"end": "2026-10-30", "fetch_status": "unchanged", "fetched_utc": "2026-12-12T03:00:00+00:00"},
        "fed_gsw": {"end": "2026-12-04", "fetch_status": "failed", "fetched_utc": "2026-12-12T03:01:00+00:00"},
        "etf_prices": {"end": "2026-11-12", "fetch_status": "not fetched by this project", "refreshable": False,
                       "note": "not refreshed: the Alpaca keys are not set (APCA_API_KEY_ID, APCA_API_SECRET_KEY)"},
        "sp500_panel": {"end": "2026-12-15", "fetch_status": "updated", "refreshable": True,
                        "fetched_utc": "2026-12-17T11:40:00+00:00"},
        "yahoo_wti_futures": {"end": "2026-11-12", "fetch_status": "retired", "note": OIL_RETIRED, "retired": True,
                              "refreshable": False}}}
    rows = {r["source"]: r for r in series_end_summary(man)}
    assert rows["Ken French data library"]["end"] == "2026-10-30" and rows["Ken French data library"]["status"] == "fetched"
    assert rows["Federal Reserve GSW zero curve"]["status"].startswith("failed")
    e = rows["SPY, IWF, IWD (Yahoo to 2026-11-12, then Alpaca)"]
    assert not e["refreshable"] and "keys are not set" in e["status"] and not e["retired"]
    p = rows["S&P 500 stock panel (Yahoo to 2026-11-12, then Alpaca)"]
    assert p["refreshable"] and p["status"] == "fetched" and p["end"] == "2026-12-15"
    w = rows["WTI front-month futures (Yahoo CL=F)"]
    assert w["retired"] and not w["refreshable"] and w["status"].startswith("retired") and "2024-04-05" in w["status"]


def test_oil_is_the_eia_spot_series_and_keeps_the_series_the_proxy_test_used():
    oil = fl.FACTOR_INFO["OIL"]
    assert "EIA" in oil["source"] and oil["start"] == "1986-01" and "futures" in oil["tested_as"]
    assert not oil["redistributable"]                       # shipped in the terminal under OIL_EIA only


def test_web_factor_set_is_public_and_labelled():
    assert fl.WEB_FACTORS[0] == "MKT"                          # the terminal uses the first factor as the market
    for f in fl.WEB_FACTORS:
        assert fl.FACTOR_INFO[f]["redistributable"], f
    proxies = [f for f in fl.WEB_FACTORS if fl.FACTOR_INFO[f].get("proxy_for")]
    assert sorted(proxies) == ["GROWTH_BM", "INFL_TSY", "OIL_EIA"]
    for f in proxies:
        assert not fl.FACTOR_INFO[fl.FACTOR_INFO[f]["proxy_for"]]["redistributable"]
    assert set(fl.WEB_DEFAULT) <= set(fl.WEB_FACTORS) and "GROWTH_BM" not in fl.WEB_DEFAULT
    local = {d["local"] for d in fl.LOCAL_ONLY}
    assert local == {"SEMIS", "AI_INFRA", "POWER", "CREDIT"} and not local & set(fl.WEB_FACTORS)
