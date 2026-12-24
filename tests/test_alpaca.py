"""Alpaca client, store and splice with mocked HTTP responses: no keys, no network."""
import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from hfd import alpaca as AL
from hfd import overlap as OV
from hfd import sources as S

KEY, SECRET = "PKFAKEKEYID0001", "fAkEsEcReT-for-tests-only"
NOW = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)          # 10:00 in New York


class Resp:
    def __init__(self, status=200, payload=None, text=None, headers=None):
        self.status_code, self._payload, self.headers = status, payload, headers or {}
        self.text = text if text is not None else json.dumps(payload or {})

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class Session:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": dict(params or {}), "headers": dict(headers or {})})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def make_client(session, feed="iex", **kw):
    sleeps = []
    c = AL.Client((KEY, SECRET), feed, session=session, sleep=sleeps.append, clock=lambda: 0.0, now=lambda: NOW, **kw)
    return c, sleeps


def bar(day: str, close: float, hour: int = 5) -> dict:
    return {"t": f"{day}T{hour:02d}:00:00Z", "o": close, "h": close, "l": close, "c": close, "v": 100}


# ---- keys ----------------------------------------------------------------------------------------

def test_keys_come_from_the_process_first_then_the_user_registry():
    env = {AL.KEY_ID: "a1", AL.KEY_SECRET: "b2"}
    assert AL.load_keys(env, reg=lambda n: "zz") == ("a1", "b2")
    assert set(AL.key_status(env, reg=lambda n: None).values()) == {"process environment"}
    reg = {AL.KEY_ID: "c3", AL.KEY_SECRET: "d4"}.get
    assert AL.load_keys({}, reg=reg) == ("c3", "d4")
    assert set(AL.key_status({}, reg=reg).values()) == {"user environment (registry)"}


def test_one_missing_key_means_no_keys_and_status_never_shows_values():
    env = {AL.KEY_ID: KEY}
    assert AL.load_keys(env, reg=lambda n: None) is None
    st = AL.key_status(env, reg=lambda n: None)
    assert st == {AL.KEY_ID: "process environment", AL.KEY_SECRET: "not set"}
    assert KEY not in json.dumps(st)


def write_keys_file(folder, text, encoding="utf-8"):
    dotenv = folder / "keys.dotenv"
    dotenv.write_text(text, encoding=encoding)
    setting = folder / "alpaca_keys_path.txt"
    setting.write_text(f'# the keys file\n\n"{dotenv}"\n', encoding="utf-8")
    return dotenv, setting


def test_keys_file_is_looked_up_last_and_only_for_the_two_names(tmp_path, monkeypatch):
    dotenv, setting = write_keys_file(tmp_path, (
        "# other projects' settings\n"
        f"{AL.KEY_ID}=old-id\n"
        "OTHER_SECRET=never-read\n"
        f'export {AL.KEY_ID}="{KEY}"\n'
        f"{AL.KEY_SECRET} = '{SECRET}'   # paper account\n"))
    assert AL.keys_file_path(setting) == dotenv
    assert AL.read_keys_file(dotenv) == {AL.KEY_ID: KEY, AL.KEY_SECRET: SECRET}   # the last definition wins
    monkeypatch.setattr(AL, "KEYS_PATH_FILE", setting)
    none = lambda n: None                                                          # noqa: E731
    assert AL.load_keys({}, reg=none) == (KEY, SECRET)
    st, fs = AL.key_status({}, reg=none), AL.keys_file_status()
    assert st == {AL.KEY_ID: "keys file", AL.KEY_SECRET: "keys file"}
    assert fs == {"configured": True, "found": True, "names": [AL.KEY_ID, AL.KEY_SECRET]}
    shown = json.dumps([st, fs])
    assert KEY not in shown and SECRET not in shown and str(tmp_path) not in shown and "never-read" not in shown
    # the process environment and the user environment come first, name by name
    assert AL.load_keys({AL.KEY_ID: "a1"}, reg={AL.KEY_SECRET: "b2"}.get) == ("a1", "b2")
    assert AL.key_status({AL.KEY_ID: "a1"}, reg=none) == {AL.KEY_ID: "process environment", AL.KEY_SECRET: "keys file"}
    # an explicit lookup replaces the file (as the tests do)
    assert AL.load_keys({}, reg=none, kf=none) is None


def test_a_missing_or_partial_keys_file_means_no_keys(tmp_path, monkeypatch):
    none = lambda n: None                                                          # noqa: E731
    assert AL.keys_file_status() == {"configured": False, "found": False, "names": []}
    assert AL.key_status({}, reg=none) == {AL.KEY_ID: "not set", AL.KEY_SECRET: "not set"}
    setting = tmp_path / "alpaca_keys_path.txt"
    setting.write_text(str(tmp_path / "missing.dotenv"), encoding="utf-8")
    monkeypatch.setattr(AL, "KEYS_PATH_FILE", setting)
    assert AL.keys_file_status() == {"configured": True, "found": False, "names": []}
    assert AL.load_keys({}, reg=none) is None
    dotenv, setting = write_keys_file(tmp_path, f"{AL.KEY_ID}={KEY}\n")
    monkeypatch.setattr(AL, "KEYS_PATH_FILE", setting)
    assert AL.keys_file_status()["names"] == [AL.KEY_ID]
    assert AL.load_keys({}, reg=none) is None
    assert AL.key_status({}, reg=none) == {AL.KEY_ID: "keys file", AL.KEY_SECRET: "not set"}
    # a file saved as UTF-16 (Windows PowerShell 5.1's default) and a relative path in the setting
    write_keys_file(tmp_path, f"{AL.KEY_ID}={KEY}\r\n{AL.KEY_SECRET}={SECRET}\r\n", encoding="utf-16")
    assert AL.load_keys({}, reg=none) == (KEY, SECRET)
    setting.write_text("keys.dotenv\n", encoding="utf-8")
    assert AL.keys_file_path(setting) == AL.ROOT / "keys.dotenv"


# ---- feed ----------------------------------------------------------------------------------------

def test_feed_defaults_to_iex_and_any_other_value_stops_instead_of_falling_back():
    assert AL.feed_setting({}, reg=lambda n: None) == ("iex", "default")
    assert AL.feed_setting({AL.FEED_VAR: " SIP "}, reg=lambda n: "iex") == ("sip", "process environment")
    assert AL.feed_setting({}, reg={AL.FEED_VAR: "iex"}.get) == ("iex", "user environment (registry)")
    with pytest.raises(ValueError, match="must be 'iex'"):
        AL.feed_setting({AL.FEED_VAR: "consolidated"}, reg=lambda n: None)
    with pytest.raises(ValueError, match="unknown Alpaca feed"):
        AL.Client((KEY, SECRET), "otc")
    assert AL.returns_file("iex") != AL.returns_file("sip") and AL.result_file("iex") != AL.result_file("sip")


# ---- requests ------------------------------------------------------------------------------------

def test_bars_batches_symbols_follows_pages_and_maps_share_classes():
    s = Session([
        Resp(payload={"bars": {"AAPL": [bar("2026-12-01", 10.0)], "BRK.B": [bar("2026-12-01", 20.0)]},
                      "next_page_token": "tok1"}),
        Resp(payload={"bars": {"BRK.B": [bar("2026-12-02", 21.0, hour=5)]}, "next_page_token": None}),
        Resp(payload={"bars": {"MSFT": [bar("2026-12-01", 30.0)]}, "next_page_token": None}),
    ])
    c, _ = make_client(s, feed="sip", batch=2)
    out = c.bars(["MSFT", "BRK-B", "AAPL"], "2026-12-01", "2026-12-02", adjustment="all", asof="2026-12-16")
    p = [x["params"] for x in s.calls]
    assert [x["symbols"] for x in p] == ["AAPL,BRK.B", "AAPL,BRK.B", "MSFT"]
    assert "page_token" not in p[0] and p[1]["page_token"] == "tok1"
    assert all(x["timeframe"] == "1Day" and x["adjustment"] == "all" and x["feed"] == "sip" and x["asof"] == "2026-12-16"
               for x in p)
    assert all(x["url"] == AL.BARS_URL for x in s.calls)
    assert sorted(out["symbol"].unique()) == ["AAPL", "BRK-B", "MSFT"]
    brk = out[out["symbol"] == "BRK-B"]
    assert list(brk["date"].dt.strftime("%Y-%m-%d")) == ["2026-12-01", "2026-12-02"] and list(brk["close"]) == [20.0, 21.0]
    assert c.calls == 3


def test_bars_can_keep_the_open():
    b = bar("2026-12-01", 10.0)
    b["o"] = 9.5
    s = Session([Resp(payload={"bars": {"AAPL": [b]}}), Resp(payload={"bars": {}})])
    c, _ = make_client(s)
    out = c.bars(["AAPL"], "2026-12-01", "2026-12-01", adjustment="split", with_open=True)
    assert list(out.columns) == ["symbol", "close", "open", "date"] and out["open"].iloc[0] == 9.5
    empty = c.bars(["AAPL"], "2026-12-02", "2026-12-02", with_open=True)
    assert empty.empty and "open" in empty.columns


def test_corporate_actions_name_spin_offs_and_special_dividends():
    s = Session([
        Resp(payload={"corporate_actions": {
            "spin_offs": [{"source_symbol": "DHR", "new_symbol": "VLTO", "ex_date": "2023-10-02", "new_rate": 1.0,
                           "source_rate": 3.0}],
            "cash_dividends": [{"symbol": "BRK.B", "rate": 5.0, "special": True, "ex_date": "2023-10-03"}]},
            "next_page_token": "p2"}),
        Resp(payload={"corporate_actions": {"cash_dividends": [
            {"symbol": "DHR", "rate": 0.27, "special": False, "ex_date": "2023-12-28"}]}, "next_page_token": None}),
    ])
    c, _ = make_client(s)
    out = c.corporate_actions(["DHR", "BRK-B"], "2023-09-01", "2023-12-31")
    assert all(x["url"] == AL.ACTIONS_URL for x in s.calls) and s.calls[1]["params"]["page_token"] == "p2"
    p = s.calls[0]["params"]
    assert p["symbols"] == "BRK.B,DHR" and p["types"] == "spin_off,cash_dividend" and p["start"] == "2023-09-01"
    spin = out[out["type"] == "spin_offs"].iloc[0]
    assert spin["symbol"] == "DHR" and spin["new_symbol"] == "VLTO" and spin["ex_date"] == pd.Timestamp("2023-10-02")
    assert spin["rate"] == 1.0 and spin["source_rate"] == 3.0          # one new share for three parent shares
    special = out[(out["type"] == "cash_dividends") & (out["special"] == True)]  # noqa: E712
    assert list(special["symbol"]) == ["BRK-B"] and len(out) == 3


def test_requests_go_only_to_the_two_endpoints():
    c, _ = make_client(Session([]))
    with pytest.raises(ValueError, match="not an endpoint"):
        c.get({"symbols": "SPY"}, url="https://example.com/elsewhere")


def test_every_request_names_the_clients_feed():
    s = Session([Resp(payload={"bars": {}}), Resp(payload={"bars": {}})])
    c, _ = make_client(s)                                                # iex, the default for paper-only accounts
    c.bars(["SPY"], "2026-12-01", "2026-12-02", adjustment="raw")
    c.bars(["SPY"], "2026-12-01", "2026-12-02", adjustment="all")
    assert [x["params"]["feed"] for x in s.calls] == ["iex", "iex"] and repr(c) == "alpaca.Client(feed='iex', calls=2)"


def test_end_is_never_inside_the_last_15_minutes():
    s = Session([Resp(payload={"bars": {}}), Resp(payload={"bars": {}})])
    c, _ = make_client(s)
    c.bars(["SPY"], "2026-12-01", "2026-12-16")
    assert s.calls[0]["params"]["end"] == "2026-12-16T14:44:00Z"            # NOW minus 16 minutes
    assert s.calls[0]["params"]["start"] == "2026-12-01T00:00:00Z"
    c.bars(["SPY"], "2026-12-01", "2026-12-10")
    assert s.calls[1]["params"]["end"] == "2026-12-10T23:59:59Z"


def test_rate_limit_spaces_calls():
    t, sleeps = [0.0], []

    def sleep(x):
        sleeps.append(x)
        t[0] += x
    s = Session([Resp(payload={"bars": {}}) for _ in range(3)])
    c = AL.Client((KEY, SECRET), "iex", session=s, sleep=sleep, clock=lambda: t[0], now=lambda: NOW)
    for _ in range(3):
        c.get({"symbols": "SPY"})
    assert sleeps == pytest.approx([AL.MIN_INTERVAL, AL.MIN_INTERVAL])
    assert 60.0 / AL.MIN_INTERVAL < 200                                    # under the Basic plan's limit


def test_429_is_retried_after_the_requested_wait():
    s = Session([Resp(429, text="rate limit", headers={"Retry-After": "3"}), Resp(payload={"bars": {}})])
    c, sleeps = make_client(s)
    assert c.get({"symbols": "SPY"}) == {"bars": {}}
    assert 3.0 in sleeps and c.calls == 2


def test_server_errors_back_off_then_give_up():
    s = Session([Resp(500, text="oops")] * 3)
    c, sleeps = make_client(s, max_retries=2)
    with pytest.raises(AL.AlpacaError, match="gave up after 3 attempts"):
        c.get({"symbols": "SPY"})
    assert 2.0 in sleeps and 4.0 in sleeps


def test_errors_and_repr_never_contain_the_keys():
    s = Session([Resp(403, text=f"forbidden for {KEY} / {SECRET}")])
    c, _ = make_client(s)
    with pytest.raises(AL.AlpacaError) as e:
        c.get({"symbols": "SPY"})
    assert KEY not in str(e.value) and SECRET not in str(e.value) and "[redacted]" in str(e.value)
    s2 = Session([ConnectionError(f"proxy said {SECRET}")] * 2)
    c2, _ = make_client(s2, max_retries=1)
    with pytest.raises(AL.AlpacaError) as e2:
        c2.get({"symbols": "SPY"})
    assert SECRET not in str(e2.value)
    assert KEY not in repr(c) and SECRET not in repr(c)


def test_keys_travel_only_in_the_request_headers():
    s = Session([Resp(payload={"bars": {}})])
    c, _ = make_client(s)
    c.bars(["SPY"], "2026-12-01", "2026-12-02")
    call = s.calls[0]
    assert call["headers"]["APCA-API-KEY-ID"] == KEY and call["headers"]["APCA-API-SECRET-KEY"] == SECRET
    assert KEY not in json.dumps(call["params"]) and SECRET not in json.dumps(call["params"])
    assert call["headers"]["User-Agent"] == S.USER_AGENT          # the generic one, no personal details


def test_bar_dates_must_fall_on_trading_days():
    days = ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"]
    s = Session([Resp(payload={"bars": {"SPY": [bar(d, 1.0, hour=0) for d in days]}})])  # 00:00 UTC = evening before
    c, _ = make_client(s)
    with pytest.raises(AL.AlpacaError, match="NYSE was closed"):
        c.bars(["SPY"], "2026-12-07", "2026-12-11")


def test_last_complete_session():
    assert AL.last_complete_session(NOW) == pd.Timestamp("2026-12-15")                         # Wed 10:00 ET
    assert AL.last_complete_session(datetime(2026, 12, 17, 1, 30, tzinfo=timezone.utc)) == pd.Timestamp("2026-12-16")
    assert AL.last_complete_session(datetime(2026, 12, 19, 18, 0, tzinfo=timezone.utc)) == pd.Timestamp("2026-12-18")


# ---- returns, store, plan ------------------------------------------------------------------------

def test_close_returns_carry_the_previous_close_over_a_missing_day():
    bars = pd.DataFrame({"symbol": ["X"] * 3, "date": pd.to_datetime(["2026-12-01", "2026-12-02", "2026-12-04"]),
                         "close": [100.0, 110.0, 99.0]})
    r = AL.close_returns(bars, pd.DatetimeIndex(pd.to_datetime(["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"])))
    assert r.loc["2026-12-02", "X"] == pytest.approx(0.10)
    assert np.isnan(r.loc["2026-12-03", "X"])
    assert r.loc["2026-12-04", "X"] == pytest.approx(99.0 / 110.0 - 1)


def test_merge_keeps_old_values_and_records_revisions():
    ix = pd.to_datetime(["2026-12-01", "2026-12-02", "2026-12-03"])
    old = pd.DataFrame({"A": [0.01, 0.02, np.nan]}, index=ix)
    new = pd.DataFrame({"A": [np.nan, 0.025, 0.03], "B": [0.0, 0.0, 0.0]}, index=ix)
    m, rev, added = AL.merge_returns(old, new)
    assert m.loc["2026-12-01", "A"] == 0.01 and m.loc["2026-12-02", "A"] == 0.025 and m.loc["2026-12-03", "A"] == 0.03
    assert rev == {"A": pytest.approx(0.005)} and added == 4


def test_plan_downloads_restarts_ten_days_back_and_backfills_joiners():
    ix = pd.bdate_range("2026-11-13", "2026-12-10")
    store = pd.DataFrame({"AAA": 0.0}, index=ix)
    plan = AL.plan_downloads(store, ["AAA", "BBB", "SN"], {"AAA", "BBB"})
    flat = {n: d for d, names in plan.items() for n in names}
    assert flat["BBB"] == AL.FROZEN_END and flat["SN"] == pd.Timestamp("2015-12-31")
    # the close of 11-25 starts the 10 re-downloaded returns 11-27 .. 12-10 (Thanksgiving 11-26 is closed)
    assert flat["AAA"] == pd.Timestamp("2026-11-25")


# ---- the refresh step ----------------------------------------------------------------------------

def passed_result(feed="iex", b1=True):
    return {"rule_id": OV.RULE_IDS[feed], "feed": feed, "passed": True, "run_utc": "2026-12-17T12:00:00+00:00",
            "conditions": {"P1": {"pass": True}}, "b1": {"pass": b1}}


def write_result(folder, result, feed="iex"):
    (folder / AL.result_file(feed)).write_text(json.dumps(result))


KEYS_ENV = {AL.KEY_ID: KEY, AL.KEY_SECRET: SECRET}


def test_refresh_without_keys_downloads_nothing_and_says_why(tmp_path):
    e = AL.refresh(tmp_path, ["SPY"], {"SPY"}, env={}, reg=lambda n: None, session=Session([]), log=lambda m: None)
    assert e["status"] == "skipped" and e["reason"] == AL.NO_KEYS and e["feed"] == "iex"
    log = json.loads((tmp_path / AL.LOG_FILE).read_text(encoding="utf-8"))["alpaca_bars"]
    assert log["keys"] == {AL.KEY_ID: "not set", AL.KEY_SECRET: "not set"} and log["feed_source"] == "default"


def test_refresh_waits_for_a_passed_overlap_test(tmp_path):
    env = KEYS_ENV
    e = AL.refresh(tmp_path, ["SPY"], {"SPY"}, env=env, reg=lambda n: None, session=Session([]), log=lambda m: None)
    assert e["status"] == "skipped" and "has not run yet for the IEX feed" in e["reason"]
    write_result(tmp_path, {"rule_id": OV.RULE_IDS["iex"], "feed": "iex", "passed": False,
                            "conditions": {"P1": {"pass": True}, "P6": {"pass": False}}})
    e = AL.refresh(tmp_path, ["SPY"], {"SPY"}, env=env, reg=lambda n: None, session=Session([]), log=lambda m: None)
    assert "overlap test failed for the IEX feed (P6)" in e["reason"]
    write_result(tmp_path, {**passed_result(), "rule_id": "alpaca-overlap-v1"})
    e = AL.refresh(tmp_path, ["SPY"], {"SPY"}, env=env, reg=lambda n: None, session=Session([]), log=lambda m: None)
    assert "not 'alpaca-overlap-iex-v1'" in e["reason"]
    assert KEY not in (tmp_path / AL.LOG_FILE).read_text(encoding="utf-8")
    # keys from a keys file count the same; the log names the source only
    e = AL.refresh(tmp_path, ["SPY"], {"SPY"}, env={}, reg=lambda n: None, kf=KEYS_ENV.get, session=Session([]),
                   log=lambda m: None)
    assert e["keys"] == {AL.KEY_ID: "keys file", AL.KEY_SECRET: "keys file"} and "not 'alpaca-overlap-iex-v1'" in e["reason"]
    text = (tmp_path / AL.LOG_FILE).read_text(encoding="utf-8")
    assert KEY not in text and SECRET not in text


def test_refresh_never_uses_another_feeds_result_or_a_bad_setting(tmp_path):
    write_result(tmp_path, passed_result("iex"))                         # IEX passed ...
    env = {**KEYS_ENV, AL.FEED_VAR: "sip"}                               # ... but the setting says SIP
    e = AL.refresh(tmp_path, ["SPY"], {"SPY"}, env=env, reg=lambda n: None, session=Session([]), log=lambda m: None)
    assert e["status"] == "skipped" and e["feed"] == "sip" and "has not run yet for the SIP feed" in e["reason"]
    (tmp_path / AL.result_file("sip")).write_text(json.dumps(passed_result("iex")))   # an IEX result under the SIP name
    e = AL.refresh(tmp_path, ["SPY"], {"SPY"}, env=env, reg=lambda n: None, session=Session([]), log=lambda m: None)
    assert e["status"] == "skipped" and "for the 'iex' feed, not 'sip'" in e["reason"]
    e = AL.refresh(tmp_path, ["SPY"], {"SPY"}, env={**KEYS_ENV, AL.FEED_VAR: "best"}, reg=lambda n: None,
                   session=Session([]), log=lambda m: None)                # Session([]) fails on any request
    assert e["status"] == "skipped" and e["feed"] is None and "'best'" in e["reason"]


def test_refresh_downloads_after_the_test_passed(tmp_path):
    write_result(tmp_path, passed_result())
    days = ["2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19"]
    s = Session([Resp(payload={"bars": {"AAPL": [bar(d, 100.0 + i) for i, d in enumerate(days)],
                                        "SPY": [bar(d, 600.0 + i) for i, d in enumerate(days)]}})])
    now = datetime(2026, 11, 20, 22, 0, tzinfo=timezone.utc)              # 17:00 New York: 11-19 is the last final day
    e = AL.refresh(tmp_path, ["SPY", "AAPL"], {"SPY", "AAPL"}, env=KEYS_ENV, reg=lambda n: None, session=s, now=now,
                   log=lambda m: None)
    assert e["status"] == "updated" and e["last_session"] == "2026-11-19" and e["spy_end"] == "2026-11-19"
    assert e["feed"] == "iex" and s.calls[0]["params"]["feed"] == "iex"
    assert s.calls[0]["params"]["start"] == "2026-11-12T00:00:00Z"
    store = AL.load_returns(tmp_path, "iex")
    assert store.index.min() == pd.Timestamp("2026-11-13") and store.loc["2026-11-13", "AAPL"] == pytest.approx(0.01)
    assert AL.load_returns(tmp_path, "sip").empty                         # nothing lands in the other feed's store
    text = (tmp_path / AL.LOG_FILE).read_text(encoding="utf-8")
    assert KEY not in text and SECRET not in text and json.loads(text)["alpaca_bars"]["last_success_utc"]


# ---- splice --------------------------------------------------------------------------------------

def splice_inputs():
    old = pd.bdate_range("2026-11-02", "2026-11-12")
    stocks = pd.DataFrame({"AAA": 0.01, "BBB": 0.02}, index=old)
    etfs = pd.DataFrame({"SPY": 0.001, "IWF": 0.002, "IWD": 0.0}, index=old)
    ix = pd.bdate_range("2015-12-31", "2026-11-20")
    alp = pd.DataFrame({"AAA": 0.5, "BBB": 0.5, "SN": 0.03, "SPY": 0.01, "IWF": 0.0, "IWD": 0.0}, index=ix)
    return stocks, etfs, alp


def test_splice_keeps_yahoo_through_the_cache_date_and_continues_with_alpaca():
    stocks, etfs, alp = splice_inputs()
    s, e, info = AL.splice(stocks, etfs, alp, passed_result(b1=True), "iex")
    assert info["switched"] and info["joiners"] == ["SN"] and info["joiner_start"] == "2016-01-04"
    assert info["feed"] == "iex" and "Alpaca IEX feed after 2026-11-12" in info["reason"]
    assert (s.loc[stocks.index, "AAA"] == 0.01).all()                      # never replaced
    assert s.loc[:"2026-11-12", "AAA"].dropna().eq(0.01).all()
    assert (s.loc["2026-11-13":, "AAA"] == 0.5).all()
    assert s["SN"].first_valid_index() == pd.Timestamp("2016-01-04") and s.loc["2016-01-04", "SN"] == 0.03
    assert e.loc["2026-11-12", "SPY"] == 0.001 and e.loc["2026-11-13", "SPY"] == pytest.approx(np.log1p(0.01))
    assert info["stocks_end"] == "2026-11-20" and info["etfs_end"] == "2026-11-20"


def test_splice_without_b1_starts_joiners_in_the_tested_window():
    stocks, etfs, alp = splice_inputs()
    s, _, info = AL.splice(stocks, etfs, alp, passed_result(b1=False), "iex")
    assert s["SN"].first_valid_index() == pd.Timestamp("2026-01-02") and info["joiner_start"] == "2026-01-02"


def test_no_splice_without_a_passed_result_of_the_same_feed():
    stocks, etfs, alp = splice_inputs()
    s, e, info = AL.splice(stocks, etfs, alp, None, "iex")
    assert not info["switched"] and "has not run yet for the IEX feed" in info["reason"]
    assert s is stocks and e is etfs
    s, e, info = AL.splice(stocks, etfs, pd.DataFrame(), passed_result(), "iex")
    assert not info["switched"] and "nothing has been downloaded" in info["reason"]
    s, e, info = AL.splice(stocks, etfs, alp, passed_result("sip"), "iex")
    assert not info["switched"] and s is stocks and "for the 'sip' feed, not 'iex'" in info["reason"]
