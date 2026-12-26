"""hfd.eia_api: the EIA API v2 source of the electricity series (docs/eia_api_rule.md). Offline: fake keys,
fake sessions and fake answers only; nothing here reaches the network or a real key."""
import importlib.util
import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from hfd import alpaca as AL
from hfd import eia_api as E
from hfd import membership
from hfd import sources as S

ROOT = Path(__file__).resolve().parents[1]
FAKE = "FAKEEIAKEY00000000000000000000000000000001"
MONTHS = pd.period_range(E.WINDOW[0], E.WINDOW[1], freq="M").strftime("%Y-%m")
QUIET = dict(today="2026-12-27", log=lambda m: None)


def file_side(months=MONTHS):
    """A stand-in for the stored file: US sales in MWh by month end and the Data Status marks."""
    idx = E._month_end(months)
    sales = pd.Series(3.0e8 + 1.0e6 * np.arange(len(months)), index=idx, name="ELEC_SALES_MWH")
    status = pd.Series(["Final" if m < "2026-01" else "Preliminary" for m in months], index=idx, dtype=object)
    return sales, status


def api_rows(sales, scale=None, units=E.UNITS, drop=(), us=True):
    """API-style rows that reproduce `sales`: each state 1/51 of the month, in million kWh; `scale` moves
    a month, `drop` leaves out (month, state) rows."""
    scale, recs = scale or {}, []
    for d, v in sales.items():
        m = d.strftime("%Y-%m")
        total = v * scale.get(m, 1.0) / E.MWH_PER_UNIT
        recs += [{"period": m, "stateid": s, "sectorid": "ALL", "sales": total / 51, "units": units}
                 for s in E.STATES if (m, s) not in drop]
        if us:
            recs.append({"period": m, "stateid": "US", "sectorid": "ALL", "sales": total, "units": units})
    return E.tidy(pd.DataFrame(recs))


class FakeAPI:
    """Answers block requests from a set of rows the way the API does: numbers as text, a total, and a
    request echo that carries the key."""

    def __init__(self, rows, total_extra=0):
        self.rows, self.total_extra, self.calls, self._key = rows, total_extra, 0, FAKE

    def get(self, params):
        self.calls += 1
        p = dict(params)
        sel = self.rows[(self.rows["period"] >= p["start"]) & (self.rows["period"] <= p["end"])]
        data = [{"period": r.period, "stateid": r.stateid, "stateDescription": "x", "sectorid": r.sectorid,
                 "sectorName": "all sectors", "sales": repr(float(r.sales)), "sales-units": r.units}
                for r in sel.itertuples()]
        return {"response": {"total": str(len(data) + self.total_extra), "data": data},
                "request": {"params": {"api_key": FAKE}}}


class Resp:
    def __init__(self, status=200, js=None, text="", headers=None):
        self.status_code, self._js, self.text, self.headers = status, js, text, headers or {}

    def json(self):
        if self._js is None:
            raise ValueError("not JSON")
        return self._js


class Session:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": list(params), "headers": dict(headers)})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class Clock:
    def __init__(self):
        self.t, self.sleeps = 0.0, []

    def now(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def test_constants_follow_the_rule():
    assert len(E.STATES) == 51 and "DC" in E.STATES and "US" not in E.STATES and "PR" not in E.STATES
    assert E.UNITS == "million kilowatt hours" and E.MWH_PER_UNIT == 1000.0
    assert E.WINDOW == ("2010-01", "2026-09") and (E.FINAL_TOL, E.PRELIM_TOL) == (0.001, 0.02)
    assert E.RULE_ID == "eia-api-match-v1" and E.API_URL.startswith("https://api.eia.gov/v2/electricity/retail-sales/")


def test_key_lookup_order_and_the_keys_file_gives_only_the_eia_name(tmp_path, monkeypatch):
    dotenv = tmp_path / "keys.env"
    dotenv.write_text(f'APCA_API_KEY_ID=AKFAKE\nAPCA_API_SECRET_KEY=SKFAKE\nexport EIA_API_KEY="{FAKE}"  # free key\n'
                      "OTHER=x\n", encoding="utf-8")
    setting = tmp_path / "alpaca_keys_path.txt"
    setting.write_text(str(dotenv), encoding="utf-8")
    monkeypatch.setattr(AL, "KEYS_PATH_FILE", setting)
    assert E.key_lookup() == (FAKE, "keys file")
    assert E.key_lookup(env={"EIA_API_KEY": "ENVKEY"}) == ("ENVKEY", "process environment")
    assert E.key_lookup(env={}, reg=lambda n: "REGKEY" if n == E.KEY_VAR else None) == ("REGKEY", "user environment (registry)")
    assert E.key_status() == "keys file"
    assert E.KEY_VAR not in AL.read_keys_file(dotenv)              # the Alpaca lookup never reads it
    assert AL.read_keys_file(dotenv, names=(E.KEY_VAR,)) == {E.KEY_VAR: FAKE}
    assert AL.load_keys(env={}, reg=lambda n: None) == ("AKFAKE", "SKFAKE")


def test_the_key_can_sit_in_its_own_file_named_by_eia_key_path(tmp_path, monkeypatch):
    own = tmp_path / "eia.env"
    own.write_text(f"EIA_API_KEY={FAKE}", encoding="utf-8")         # one line, no newline
    setting = tmp_path / "eia_key_path.txt"
    setting.write_text(f'"{own}"\n', encoding="utf-8")
    monkeypatch.setattr(E, "KEYS_PATH_FILE", setting)
    assert E.key_lookup() == (FAKE, "keys file")
    alp = tmp_path / "alpaca.env"                                    # the own file comes first
    alp.write_text("EIA_API_KEY=OTHERKEY\nAPCA_API_KEY_ID=AKFAKE\n", encoding="utf-8")
    alp_setting = tmp_path / "alpaca_keys_path.txt"
    alp_setting.write_text(str(alp), encoding="utf-8")
    monkeypatch.setattr(AL, "KEYS_PATH_FILE", alp_setting)
    assert E.load_key() == FAKE
    setting.write_text("# no file named\n", encoding="utf-8")
    assert E.load_key() == "OTHERKEY"


def test_no_key_reaches_the_tests(tmp_path):
    assert E.key_lookup() == (None, "not set")
    assert E.use_api(tmp_path) == (False, f"not used: {E.NO_KEY}")


def test_scrub_removes_the_key_from_urls_and_messages():
    url = f"https://api.eia.gov/v2/electricity/retail-sales/data/?api_key={FAKE}&frequency=monthly"
    for text in (url, f"ConnectionError: Max retries exceeded with url: /v2/x?api_key={FAKE}&a=1",
                 f"echo {{'api_key': '{FAKE}'}}"):
        assert FAKE not in E.scrub(text, FAKE)
    assert "?api_key=[redacted]&frequency=monthly" in E.scrub(url)      # even without the key in hand


def test_client_sends_the_key_only_as_api_key_with_the_generic_user_agent():
    ok = Resp(200, {"response": {"total": 0, "data": []}})
    sess, clock = Session([ok, ok]), Clock()
    c = E.Client(FAKE, session=sess, sleep=clock.sleep, clock=clock.now)
    c.get([("frequency", "monthly")])
    c.get([("frequency", "monthly")])
    call = sess.calls[0]
    assert call["url"] == E.API_URL and call["params"][0] == ("api_key", FAKE)
    assert [v for k, v in call["params"] if k == "api_key"] == [FAKE]
    assert call["headers"]["User-Agent"] == S.USER_AGENT and FAKE not in json.dumps(call["headers"])
    assert FAKE not in repr(c) and c.calls == 2
    assert clock.sleeps == [pytest.approx(E.MIN_INTERVAL)]               # the second call waited its turn
    with pytest.raises(ValueError):
        c.get([("api_key", "x")])
    with pytest.raises(ValueError):
        E.Client("")


def test_client_retries_rate_limits_and_server_errors_and_never_shows_the_key():
    clock = Clock()
    sess = Session([Resp(429, headers={"Retry-After": "7"}), Resp(503), Resp(200, {"response": {"data": []}})])
    c = E.Client(FAKE, session=sess, sleep=clock.sleep, clock=clock.now)
    assert c.get([])["response"] == {"data": []}
    assert clock.sleeps == [7.0, 4.0] and c.calls == 3
    sess = Session([Resp(403, text=f'{{"error": "invalid api_key {FAKE}"}}')])           # refused: no retry
    with pytest.raises(E.EIAError) as e:
        E.Client(FAKE, session=sess, sleep=clock.sleep, clock=clock.now).get([])
    assert "HTTP 403" in str(e.value) and FAKE not in str(e.value) and len(sess.calls) == 1
    err = ConnectionError(f"Max retries exceeded with url: /v2/electricity/retail-sales/data/?api_key={FAKE}&x=1")
    sess = Session([err, err, err])
    with pytest.raises(E.EIAError) as e:
        E.Client(FAKE, session=sess, sleep=clock.sleep, clock=clock.now, max_retries=2).get([])
    assert "gave up after 3 attempts" in str(e.value) and FAKE not in str(e.value)
    sess = Session([Resp(200, {"error": "invalid facet", "request": {"params": {"api_key": FAKE}}})])
    with pytest.raises(E.EIAError) as e:
        E.Client(FAKE, session=sess, sleep=clock.sleep, clock=clock.now).get([])
    assert "no data" in str(e.value) and FAKE not in str(e.value)


def test_blocks_stay_under_the_row_cap():
    assert E.blocks("2010-01", today="2026-12-27") == [("2010-01", "2014-12"), ("2015-01", "2019-12"),
                                                       ("2020-01", "2024-12"), ("2025-01", "2026-12")]
    assert E.blocks("2010-01", today="2027-01-05")[-1] == ("2025-01", "2027-12")
    p = E.block_params("2010-01", "2014-12")
    states = [v for k, v in p if k == "facets[stateid][]"]
    assert sorted(states) == sorted(E.STATES + ("US",)) and len(states) * 12 * E.BLOCK_YEARS <= E.ROW_CAP
    for item in (("facets[sectorid][]", "ALL"), ("data[0]", "sales"), ("frequency", "monthly"), ("length", "5000"),
                 ("sort[0][column]", "period")):
        assert item in p
    assert not any(k == "api_key" for k, _ in p)


def test_fetch_rows_reads_numbers_given_as_text_and_refuses_a_truncated_block():
    sales, _ = file_side(MONTHS[-30:])
    rows = api_rows(sales)
    api = FakeAPI(rows)
    pd.testing.assert_frame_equal(E.fetch_rows(api, first="2024-01", today="2026-12-27"), rows)
    assert api.calls == 1
    with pytest.raises(E.EIAError, match="reports"):
        E.fetch_rows(FakeAPI(rows, total_extra=5), first="2024-01", today="2026-12-27")


def test_us_total_is_the_51_state_sum_in_mwh_and_needs_every_state():
    sales, _ = file_side(MONTHS[:3])
    rows = api_rows(sales, drop={("2010-02", "WY")})
    tot = E.us_total_mwh(rows)
    assert tot.index.equals(sales.index) and tot.name == "ELEC_SALES_MWH"
    assert tot["2010-01-31"] == pytest.approx(sales["2010-01-31"], rel=1e-12)
    assert np.isnan(tot["2010-02-28"])                               # a state missing: no total
    assert E.us_row_mwh(rows)["2010-03-31"] == pytest.approx(sales["2010-03-31"], rel=1e-12)


def test_eia_861m_status_by_month_uses_the_file_dates():
    raw = pd.DataFrame([[None, None, None, None, "TOTAL"], [None, None, None, None, "Sales"],
                        ["Year", "Month", "State", "Data Status", "Megawatthours"],
                        [2026, 1, "AK", "Preliminary", 1.0], [2026, 1, "AL", "Preliminary", 2.0],
                        [2025, 12, "AK", "Final", 1.0], [2025, 12, "AL", "Preliminary", 1.0],
                        ["a footnote", None, None, None, None]])
    st = S.eia_861m_status(raw)
    assert st.to_dict() == {pd.Timestamp("2025-12-31"): "mixed", pd.Timestamp("2026-01-31"): "Preliminary"}
    assert st.index.equals(E._month_end(["2025-12", "2026-01"]))


def test_units_label_is_compared_without_case_spaces_or_hyphens():
    for label in ("million kilowatt hours", "Million Kilowatt-Hours", "million kilowatthours", "million kWh", "GWh"):
        assert E.units_ok([label]), label
    for label in ("kilowatt hours", "thousand megawatthours", "megawatthours", "million dollars", ""):
        assert not E.units_ok([label]), label
    assert not E.units_ok([]) and not E.units_ok(["million kilowatt hours", "megawatthours"])


def test_check_rows_names_what_is_wrong():
    sales, _ = file_side(MONTHS[:3])
    good = api_rows(sales)
    assert E.check_rows(good) == []
    assert any("units" in p for p in E.check_rows(api_rows(sales, units="thousand megawatthours")))
    assert any("51 states" in p for p in E.check_rows(api_rows(sales, drop={("2010-02", "TX")})))
    assert any("51 states" in p for p in E.check_rows(good[good["period"] != "2010-02"]))     # a month missing
    assert any("more than one row" in p for p in E.check_rows(E.tidy(pd.concat([good, good.iloc[:1]]))))
    neg = good.copy()
    neg.loc[0, "sales"] = -1.0
    assert "negative sales" in E.check_rows(neg)
    assert E.check_rows(good.iloc[:0]) == ["no rows"]


def test_match_passes_inside_the_bands_and_fails_outside():
    sales, status = file_side()
    assert int((status == "Final").sum()) == 192 and int((status == "Preliminary").sum()) == 9
    ok = E.match(sales, status, api_rows(sales, scale={"2026-03": 1.015, "2025-12": 1.0009}))
    assert ok["passed"] and ok["M1"]["months"] == 201 and ok["M2"]["months"] == 192 and ok["M3"]["months"] == 9
    assert ok["M3"]["by_month"]["2026-03"] == pytest.approx(0.015, abs=1e-9) and ok["M2"]["month_of_max"] == "2025-12"
    assert ok["info"]["us_row_vs_state_sum_max_abs_rel_diff"] == pytest.approx(0.0, abs=1e-12)
    m2 = E.match(sales, status, api_rows(sales, scale={"2015-06": 1.0015}))
    assert not m2["passed"] and m2["M2"]["months_outside"] == ["2015-06"] and m2["M1"]["passed"] and m2["M3"]["passed"]
    m3 = E.match(sales, status, api_rows(sales, scale={"2026-09": 0.975}))
    assert not m3["passed"] and m3["M3"]["months_outside"] == ["2026-09"] and m3["M2"]["passed"]
    m1 = E.match(sales, status, api_rows(sales, drop={("2012-07", "CA")}))
    assert not m1["passed"] and not m1["M1"]["passed"] and m1["M1"]["months_missing_in_api"] == ["2012-07"]
    assert not E.match(sales, status, api_rows(sales, units="thousand megawatthours"))["M1"]["passed"]
    later = pd.Series([3.5e8], index=E._month_end(["2026-10"]))
    r = E.match(sales, status, E.tidy(pd.concat([api_rows(sales), api_rows(later)])))
    assert r["passed"] and r["info"]["api_last_month"] == "2026-10" and r["info"]["api_months_after_window"] == ["2026-10"]
    assert any("PASSED" in line for line in E.summary({**r, "run_utc": "2026-12-28T10:00:00+00:00"}))


def test_run_match_runs_once_and_stores_only_the_parsed_rows(tmp_path, monkeypatch):
    sales, status = file_side()
    ref = tmp_path / "eia" / "sales_revenue.xlsx"
    ref.parent.mkdir(parents=True)
    ref.write_bytes(b"PK stand-in for the stored file")
    sha = S.sha256(ref)
    monkeypatch.setattr(S, "parse_eia_861m", lambda p: sales)
    monkeypatch.setattr(S, "parse_eia_861m_status", lambda p: status)
    api = FakeAPI(api_rows(sales))
    res = E.run_match(tmp_path, api, sha=sha, **QUIET)
    assert res["passed"] and res["requests"] == api.calls == 4 and res["download_problems"] == []
    stored = E.store_path(tmp_path).read_text(encoding="utf-8")
    assert stored.splitlines()[0] == "period,stateid,sectorid,sales,units"
    assert FAKE not in stored and FAKE not in E.result_path(tmp_path).read_text(encoding="utf-8")
    assert E.load_result(tmp_path)["passed"]
    pd.testing.assert_frame_equal(E.load_rows(E.store_path(tmp_path)), api_rows(sales))     # exact round trip
    with pytest.raises(FileExistsError):
        E.run_match(tmp_path, FakeAPI(api_rows(sales)), sha=sha, **QUIET)
    copy = tmp_path / "eia" / "reference" / "sales_revenue_2026-12-10.xlsx"   # found by its hash
    copy.parent.mkdir()
    copy.write_bytes(ref.read_bytes())
    ref.write_bytes(b"PK a newer download")
    assert E.reference_file(tmp_path, sha) == copy
    with pytest.raises(FileNotFoundError):
        E.reference_file(tmp_path, "0" * 64)


def test_the_api_is_used_only_with_a_key_and_after_a_pass(tmp_path):
    env = {E.KEY_VAR: FAKE}
    on, why = E.use_api(tmp_path, env=env)
    assert not on and "has not run" in why
    p = E.result_path(tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"passed": False, "run_utc": "2026-12-28T10:00:00+00:00"}), encoding="utf-8")
    on, why = E.use_api(tmp_path, env=env)
    assert not on and "2026-12-28 failed" in why
    p.write_text(json.dumps({"passed": True, "run_utc": "2026-12-28T10:00:00+00:00"}), encoding="utf-8")
    on, why = E.use_api(tmp_path, env=env)
    assert on and "process environment" in why and FAKE not in why
    assert not E.api_copy_in_use(tmp_path)                           # passed, but nothing stored yet


def test_the_build_takes_the_api_copy_only_after_a_pass(tmp_path, monkeypatch):
    sales, _ = file_side(MONTHS[-24:])
    marker = pd.Series([1.0], index=E._month_end(["2026-09"]), name="ELEC_SALES_MWH")
    monkeypatch.setattr(S, "parse_eia_861m", lambda p: marker)
    s, info = E.electricity_sales(tmp_path)
    assert s is marker and info["via"] == E.VIA_FILE and info["fetch_key"] == "eia_861m" and "has not run" in info["note"]
    E.save_rows(api_rows(sales), E.store_path(tmp_path))
    E.result_path(tmp_path).write_text(json.dumps({"passed": False, "run_utc": "2026-12-28T10:00:00+00:00"}), encoding="utf-8")
    s, info = E.electricity_sales(tmp_path)
    assert s is marker and "failed" in info["note"]
    E.result_path(tmp_path).write_text(json.dumps({"passed": True, "run_utc": "2026-12-28T10:00:00+00:00"}), encoding="utf-8")
    s, info = E.electricity_sales(tmp_path)
    assert info["via"] == E.VIA_API and info["fetch_key"] == E.FETCH_KEY and E.api_copy_in_use(tmp_path)
    assert s.index.equals(sales.index) and np.allclose(s.to_numpy(), sales.to_numpy(), rtol=1e-12)


def test_refresh_replaces_the_copy_only_with_a_good_download(tmp_path):
    sales, _ = file_side(MONTHS[-24:])
    good = api_rows(sales)
    e = E.refresh(tmp_path, client=FakeAPI(good), **QUIET)[E.FETCH_KEY]
    assert e["status"] == "updated" and e["url"] == E.API_URL and e["last"] == "2026-09" and e["requests"] == 4
    before = E.store_path(tmp_path).read_bytes()
    assert E.refresh(tmp_path, client=FakeAPI(good), **QUIET)[E.FETCH_KEY]["status"] == "unchanged"
    e = E.refresh(tmp_path, client=FakeAPI(api_rows(sales, units="kilowatt hours")), **QUIET)[E.FETCH_KEY]
    assert e["status"] == "failed" and e["kept_previous"] and "units" in e["error"]
    assert E.store_path(tmp_path).read_bytes() == before

    class Broken(FakeAPI):
        def get(self, params):
            raise ConnectionError(f"url: /v2/electricity/retail-sales/data/?api_key={FAKE}&x=1")

    e = E.refresh(tmp_path, client=Broken(good), **QUIET)[E.FETCH_KEY]
    assert e["status"] == "failed" and FAKE not in json.dumps(e) and "api_key=[redacted]" in e["error"]
    e = E.refresh(tmp_path, **QUIET)[E.FETCH_KEY]                    # no client and no key
    assert e["status"] == "failed" and E.KEY_VAR in e["error"] and e["kept_previous"]
    n = E.not_refreshed(tmp_path, "not used: no key")[E.FETCH_KEY]
    assert n["status"] == "failed" and n["kept_previous"] and n["url"] == E.API_URL


def test_fetch_all_skips_the_file_when_the_api_is_used(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(S, "fetch", lambda url, dest, kind, **kw: seen.append(url) or {"status": "unchanged"})
    monkeypatch.setattr(membership, "fetch_pages", lambda *a, **k: {})
    out = S.fetch_all(tmp_path, today=date(2026, 12, 27), fred=False, log=lambda m: None, eia_861m=False)
    assert S.EIA_861M_URL not in seen and S.EIA_WTI_URL in seen and "eia_861m" not in out
    seen.clear()
    S.fetch_all(tmp_path, today=date(2026, 12, 27), fred=False, log=lambda m: None)
    assert S.EIA_861M_URL in seen


def test_match_script_runs_once(tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("eia_api_match_test", ROOT / "scripts" / "eia_api_match_test.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "PUBLIC_RAW", tmp_path)
    assert mod.main() == 3                                           # no key
    monkeypatch.setattr(E, "Client", lambda *a, **k: pytest.fail("no download once a result exists"))
    sales, status = file_side()
    res = {**E.match(sales, status, api_rows(sales)), "run_utc": "2026-12-28T10:00:00+00:00"}
    E.result_path(tmp_path).parent.mkdir(parents=True)
    E.result_path(tmp_path).write_text(json.dumps(res), encoding="utf-8")
    assert mod.main() == 0 and "runs once" in capsys.readouterr().out
    E.result_path(tmp_path).write_text(json.dumps({**res, "passed": False}), encoding="utf-8")
    assert mod.main() == 1
