"""Alpaca adjustment check (hfd.adjcheck) on synthetic records, returns and mocked HTTP: no keys, no network."""
import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from hfd import adjcheck as AC
from hfd import alpaca as AL
from hfd import overlap as OV

KEY, SECRET = "PKFAKEKEYID0002", "fAkEsEcReT-adjcheck-tests"
KEYS_ENV = {AL.KEY_ID: KEY, AL.KEY_SECRET: SECRET}


class Resp:
    def __init__(self, payload, status=200):
        self.status_code, self._payload, self.headers, self.text = status, payload, {}, json.dumps(payload)

    def json(self):
        return self._payload


class Session:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": dict(params or {})})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def bar(day, close):
    return {"t": f"{day}T05:00:00Z", "o": close, "h": close, "l": close, "c": close, "v": 100}


def div(symbol, ex, rate, cusip="111111111", special=False, rid=None, process=None):
    return {"kind": "cash_dividends", "id": rid or f"{symbol}-{ex}-{rate}-{cusip}-{special}", "symbol": symbol,
            "cusip": cusip, "ex_date": ex, "rate": rate, "special": special, "process_date": process or ex}


def rename(old, new, date, old_cusip, new_cusip):
    return {"kind": "name_changes", "id": f"n-{old}-{new}-{date}", "old_symbol": old, "new_symbol": new,
            "old_cusip": old_cusip, "new_cusip": new_cusip, "process_date": date}


def spin(src, new, ex):
    return {"kind": "spin_offs", "id": f"s-{src}-{ex}", "source_symbol": src, "new_symbol": new, "ex_date": ex,
            "new_rate": 0.5, "source_rate": 1}


def split(symbol, ex):
    return {"kind": "forward_splits", "id": f"p-{symbol}-{ex}", "symbol": symbol, "ex_date": ex, "new_rate": 2,
            "old_rate": 1}


def counted(records, ticker):
    fr = AC.records_frames(records)
    acc, drop = AC.clean_dividends(fr["dividends"], fr["renames"], ticker)
    return acc, drop


# ---- records and cleaning ------------------------------------------------------------------------

def test_records_frames_map_symbols_and_count_a_record_once():
    fr = AC.records_frames([div("BRK.B", "2026-11-20", 1.0), div("BRK.B", "2026-11-20", 1.0),
                            rename("OLD", "NEW", "2026-12-01", "A", "B"), spin("XYZ", "XYZ.WS", "2026-11-25"),
                            split("NVDA", "2026-11-30"), {"kind": "cash_mergers", "id": "m1"}])
    assert len(fr["dividends"]) == 1 and fr["dividends"]["symbol"].iloc[0] == "BRK-B"
    assert fr["spinoffs"]["new_symbol"].iloc[0] == "XYZ-WS" and len(fr["renames"]) == 1 and len(fr["splits"]) == 1


def test_the_same_dividend_under_two_cusips_counts_once():                       # FRT, BG
    acc, drop = counted([div("FRT", "2026-12-01", 1.1, "313747206"), div("FRT", "2026-12-01", 1.1, "313745101")], "FRT")
    assert len(acc) == 1 and drop["why"].tolist() == [AC.WHY_CUSIP]


def test_a_record_listed_twice_counts_once():                                     # XEL
    acc, drop = counted([div("XEL", "2026-12-01", 0.55, rid="a", process="2026-12-20"),
                         div("XEL", "2026-12-01", 0.55, rid="b", process="2027-01-22")], "XEL")
    assert len(acc) == 1 and drop["why"].tolist() == [AC.WHY_TWICE]


def test_a_special_listed_again_as_ordinary_counts_once_unless_the_ticker_pays_regularly():
    recs = [div("TDG", "2026-12-01", 90.0, special=True), div("TDG", "2026-12-01", 90.0, special=False)]
    acc, drop = counted(recs, "TDG")                                              # no ordinary dividend before
    assert len(acc) == 1 and bool(acc["special"].iloc[0]) and drop["why"].tolist() == [AC.WHY_SPECIAL]
    regular = [div("F", "2026-09-01", 0.15), div("F", "2026-12-01", 0.15, special=True), div("F", "2026-12-01", 0.15)]
    acc, drop = counted(regular, "F")                                             # regular + supplemental both count
    assert len(acc[acc["ex_date"] == "2026-12-01"]) == 2 and drop.empty


def test_another_securitys_dividends_before_a_rename_are_dropped():              # DOC, BNY, COR
    recs = [div("BNY", "2026-02-06", 0.05, "09248L106"),              # the muni fund that held BNY before
            div("BK", "2026-02-03", 0.53, "064058100"),               # the renamed bank's own, under its old symbol
            rename("BK", "BNY", "2026-05-21", "064058100", "064058100"),
            div("BNY", "2026-07-27", 0.63, "064058100")]
    acc, drop = counted(recs, "BNY")
    assert sorted(acc["rate"]) == [0.53, 0.63]
    assert drop["rate"].tolist() == [0.05] and "before BK became BNY" in drop["why"].iloc[0]


def test_a_merger_rename_keeps_the_old_symbols_dividends_whatever_their_cusip():  # WRK into SW
    recs = [div("WRK", "2024-05-01", 0.3, "96145D105"), rename("WRK", "SW", "2024-07-08", "G8267P108", "G8267P108")]
    acc, drop = counted(recs, "SW")
    assert acc["rate"].tolist() == [0.3] and drop.empty


def test_a_same_ticker_cusip_change_counts_only_when_it_continues_the_tickers_records():
    # CCL: Carnival Corp's own CUSIP changed the day before Carnival plc's symbol became CCL
    ccl = [div("CCL", "2026-02-13", 0.15, "143658300"), rename("CCL", "CCL", "2026-05-07", "143658300", "G2004J103"),
           rename("CUK", "CCL", "2026-05-08", "14365C103", "G2004J103")]
    acc, drop = counted(ccl, "CCL")
    assert acc["rate"].tolist() == [0.15] and drop.empty
    # DOC: a later same-ticker record names the old company's CUSIP, which DOC no longer had
    doc = [div("DOC", "2023-10-02", 0.23, "71943U104"), div("PEAK", "2023-11-08", 0.30, "42250P103"),
           rename("PEAK", "DOC", "2024-03-04", "42250P103", "42250P103"), div("DOC", "2025-11-10", 0.305, "42250P103"),
           rename("DOC", "DOC", "2026-01-30", "71943U104", "42250P103")]
    acc, drop = counted(doc, "DOC")
    assert sorted(acc["rate"]) == [0.30, 0.305] and drop["rate"].tolist() == [0.23]


# ---- the check -----------------------------------------------------------------------------------

DAYS = pd.DatetimeIndex(["2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19"])


def frames_for_check():
    recs = [div("AAA", "2026-11-16", 1.0), div("CCC", "2026-11-16", 1.0), div("DDD", "2026-11-16", 1.0),
            div("GGG", "2026-11-16", 1.0), div("HHH", "2026-11-14", 1.0),             # a Saturday: counts on Monday
            spin("EEE", "EEE2", "2026-11-17"), spin("FFF", "FFF2", "2026-11-17"),
            split("GGG", "2026-11-16"), split("III", "2026-11-18")]
    return AC.records_frames(recs)


def test_check_flags_each_kind_and_computes_the_replacement():
    names = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH", "III", "JJJ"]
    r_split = pd.DataFrame(0.001, index=DAYS, columns=names)
    prev = pd.DataFrame(101.0, index=DAYS, columns=names)
    E = 1.0 / 100.0                                                    # C / (P - C)
    r_all = r_split.copy()
    d = pd.Timestamp("2026-11-16")
    r_all.at[d, "AAA"] = (1.001) * (1 + 2 * E) - 1                    # the dividend applied twice
    r_all.at[d, "BBB"] = (1.001) * 1.01 - 1                            # an adjustment with nothing listed
    r_all.at[d, "CCC"] = 0.001                                         # the listed dividend not applied
    r_all.at[d, "DDD"] = (1.001) * (1 + E + 0.002) - 1                 # inside the tolerance
    r_all.at[d, "GGG"] = 0.5                                           # split and dividend: not checked
    r_all.at[d, "HHH"] = (1.001) * (1 + E) - 1                         # Saturday ex-date, applied on Monday
    r_all.loc["2026-11-17", "FFF"] = (1.001) * 1.2 - 1                 # spin-off adjusted, within a point of
    new_close = {("FFF2", pd.Timestamp("2026-11-17")): 40.0}           # its listed terms (Addendum 2)
    r_all.at[pd.Timestamp("2026-11-18"), "III"] = (1.001) * 1.01 - 1   # flag on a split day: set missing
    r_split.at[d, "JJJ"] = np.nan                                      # no split-adjusted return
    flags, info = AC.check(r_all, r_split, prev, frames_for_check(), new_close=new_close)
    got = {(r.ticker, str(r.date.date())): r for r in flags.itertuples()}
    assert set(got) == {("AAA", "2026-11-16"), ("BBB", "2026-11-16"), ("CCC", "2026-11-16"), ("EEE", "2026-11-17"),
                        ("III", "2026-11-18")}
    assert got[("AAA", "2026-11-16")].kind == AC.LARGER and got[("AAA", "2026-11-16")].value == pytest.approx(1.001 * (1 + E) - 1)
    assert got[("BBB", "2026-11-16")].kind == AC.UNLISTED and got[("BBB", "2026-11-16")].value == pytest.approx(0.001)
    assert got[("CCC", "2026-11-16")].kind == AC.SMALLER and got[("CCC", "2026-11-16")].handling == AC.REPLACED
    assert got[("EEE", "2026-11-17")].kind == AC.SPIN_UNAPPLIED and got[("EEE", "2026-11-17")].handling == AC.SET_MISSING
    assert got[("III", "2026-11-18")].handling == AC.SET_MISSING and np.isnan(got[("III", "2026-11-18")].value)
    assert info["not_checked"] == {AC.NC_SPLIT: 1, AC.NC_BAR: 1}
    assert info["dividend_days"] == 4 and info["spinoff_days"] == 1    # AAA, CCC, DDD, HHH; FFF


def test_the_tolerance_is_a_quarter_point():
    r_split = pd.DataFrame(0.0, index=DAYS, columns=["AAA"])
    prev = pd.DataFrame(101.0, index=DAYS, columns=["AAA"])
    fr = AC.records_frames([div("AAA", "2026-11-16", 1.0)])
    for extra, flagged in ((AC.TOL * 0.98, False), (AC.TOL * 1.02, True)):
        r_all = r_split.copy()
        r_all.at[pd.Timestamp("2026-11-16"), "AAA"] = 0.01 + extra
        flags, _ = AC.check(r_all, r_split, prev, fr)
        assert (len(flags) == 1) is flagged


# ---- applied spin-offs (Addendum 2) ------------------------------------------------------------------

EX = pd.Timestamp("2026-11-17")


def spin_on(rate=0.5, source=1, rid=None, new="NEW", src="AAA", ex="2026-11-17"):
    return {"kind": "spin_offs", "id": rid or f"s-{src}-{new}-{ex}", "source_symbol": src, "new_symbol": new,
            "ex_date": ex, "new_rate": rate, "source_rate": source}


def spin_check(gap, recs, close=60.0, more=()):
    """AAA's previous raw close is 100. On 2026-11-17 its price falls 30% as it distributes half a share
    of NEW, which closes at 60: the listed-terms return is -0.30 + 0.5 * 60 / 100 = 0. Alpaca's
    all-adjusted return that day is that plus `gap`."""
    r_split = pd.DataFrame(0.0, index=DAYS, columns=["AAA"])
    r_split.at[EX, "AAA"] = -0.30
    prev = pd.DataFrame(100.0, index=DAYS, columns=["AAA"])
    r_all = r_split.copy()
    r_all.at[EX, "AAA"] = gap
    closes = {("NEW", EX): close} if close is not None else {}
    return AC.check(r_all, r_split, prev, AC.records_frames(list(recs) + list(more)), new_close=closes)


def test_an_applied_spin_off_a_point_off_its_listed_terms_takes_the_listed_terms_return():
    flags, info = spin_check(AC.SPIN_TOL * 0.98, [spin_on()])
    assert flags.empty and info["spinoff_days"] == 1 and info["name_days"] == 5
    flags, info = spin_check(-AC.SPIN_TOL * 1.02, [spin_on()])
    r = flags.iloc[0]
    assert (r.kind, r.reason, r.handling) == (AC.SPIN_OFF_TERMS, "spin-off of NEW", AC.REPLACED)
    assert r.value == pytest.approx(0.0) and r.E == pytest.approx(30.0 / 70.0)


def test_a_spin_off_listed_twice_counts_once_with_its_share_ratio_and_the_days_cash():
    recs = [spin_on(rate=1, source=2, rid="a"), spin_on(rate=1, source=2, rid="b"),     # listed twice
            div("AAA", "2026-11-17", 1.0)]                                                # and a dividend that day
    flags, info = spin_check(0.03, recs)                    # listed terms: -0.30 + (30 + 1) / 100 = 0.01
    r = flags.iloc[0]
    assert r.kind == AC.SPIN_OFF_TERMS and r.value == pytest.approx(0.01)
    assert r.reason == f"spin-off of NEW; {AC.WHY_SPIN_TWICE}" and info["records_dropped"] == {AC.WHY_SPIN_TWICE: 1}


@pytest.mark.parametrize("recs, close, more, why", [
    ([spin_on()], None, [], "no close of NEW on the ex-date"),
    ([spin_on(rate=None)], 60.0, [], "no share ratio listed for NEW"),
    ([spin_on(rid="a"), spin_on(rate=0.6, rid="b")], 60.0, [], "different terms listed for NEW"),
    ([spin_on()], 60.0, [split("AAA", "2026-11-17")], AC.NV_SPLIT),
    ([spin_on(new=None)], 60.0, [], AC.NV_NEW),
])
def test_an_applied_spin_off_that_cannot_be_valued_is_set_missing(recs, close, more, why):
    flags, info = spin_check(0.0, recs, close=close, more=more)
    r = flags.iloc[0]
    assert (r.kind, r.handling) == (AC.SPIN_NO_VALUE, AC.SET_MISSING) and np.isnan(r.value)
    assert r.reason.endswith(why) and info["spinoff_days"] == 0 and len(flags) == 1


def test_describe_and_apply_never_show_values():
    flags = pd.DataFrame([{"date": pd.Timestamp("2026-11-16"), "ticker": "AAA", "kind": AC.LARGER,
                           "reason": AC.WHY_TWICE, "D": 0.0212345, "E": 0.0101234, "r_all": 0.0213456,
                           "r_split": 0.0010123, "value": 0.0111234, "handling": AC.REPLACED}])
    text = json.dumps(AC.describe(flags))
    assert "AAA" in text and "0.01" not in text and "0.02" not in text


# ---- apply (the build) ---------------------------------------------------------------------------

def store():
    """AAA has Yahoo data (stored from 2026-11-13); SN is a joiner with history before 2026-11-13."""
    ix = pd.DatetimeIndex(["2016-01-04", "2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18"])
    return pd.DataFrame({"AAA": [np.nan, np.nan, 0.02, 0.03, 0.04, 0.05], "SN": [0.1, 0.01, 0.02, 0.03, 0.04, 0.05]}, index=ix)


def test_apply_holds_back_every_day_after_the_cache_date_until_a_check_ran():
    out, info = AC.apply(store(), None, {}, "iex")
    assert out.index.max() == pd.Timestamp("2026-11-12") and out["SN"].isna().all()     # the joiner's history too
    assert info["status"] == "not run" and info["held_back_days"] == 4 and info["joiner_returns_held_back"] == 2
    other_feed = {"last_success": {"rule_id": AC.RULE_ID, "feed": "sip", "checked_through": "2026-11-18"}}
    assert AC.apply(store(), None, other_feed, "iex")[1]["status"] == "not run"
    old_rule = {"last_success": {"rule_id": "alpaca-adjustment-check-v0", "feed": "iex", "checked_through": "2026-11-18"}}
    assert AC.apply(store(), None, old_rule, "iex")[1]["status"] == "not run"


def test_apply_uses_days_through_the_last_check_and_its_flags():
    flags = pd.DataFrame([
        {"date": pd.Timestamp("2026-11-13"), "ticker": "AAA", "kind": AC.LARGER, "reason": "", "D": 0.02, "E": 0.01,
         "r_all": 0.02, "r_split": 0.0, "value": 0.0123, "handling": AC.REPLACED},
        {"date": pd.Timestamp("2026-11-16"), "ticker": "SN", "kind": AC.SPIN_UNAPPLIED, "reason": "", "D": 0.0,
         "E": np.nan, "r_all": 0.03, "r_split": 0.03, "value": np.nan, "handling": AC.SET_MISSING},
        {"date": pd.Timestamp("2026-11-18"), "ticker": "AAA", "kind": AC.UNLISTED, "reason": "", "D": 0.01, "E": 0.0,
         "r_all": 0.05, "r_split": 0.04, "value": 0.04, "handling": AC.REPLACED}])           # after the checked day
    log = {"last_success": {"rule_id": AC.RULE_ID, "feed": "iex", "checked_through": "2026-11-17",
                            "window": ["2026-11-13", "2026-11-17"], "run_utc": "2026-11-18T23:00:00+00:00"}}
    out, info = AC.apply(store(), flags, log, "iex")
    assert out.index.max() == pd.Timestamp("2026-11-17")
    assert out.at[pd.Timestamp("2026-11-13"), "AAA"] == 0.0123 and np.isnan(out.at[pd.Timestamp("2026-11-16"), "SN"])
    assert out.at[pd.Timestamp("2026-11-17"), "AAA"] == 0.04                              # unflagged: unchanged
    assert info["replaced"] == 1 and info["set_missing"] == 1 and info["held_back_days"] == 1
    assert info["days"] == [f"2026-11-13 AAA: {AC.LARGER} (replaced)", f"2026-11-16 SN: {AC.SPIN_UNAPPLIED} (set missing)"]
    # a check from before Addendum 1 did not cover SN's history before 2026-11-13: held back
    assert out.loc[:"2026-11-12", "SN"].isna().all() and info["joiner_returns_held_back"] == 2
    assert info["joiners_covered"] == []


# ---- the joiners' history (Addendum 1) ---------------------------------------------------------------

def test_listing_cut_leaves_out_bars_before_the_first_trading_day():
    ix = pd.DatetimeIndex(["2020-12-10", "2021-09-30", "2021-10-01", "2021-10-04", "2026-11-12", "2026-11-13"])
    alp = pd.DataFrame({"ROIV": [0.01, 0.02, 0.03, 0.04, 0.05, 0.06],          # a SPAC's bars before 2021-10-01
                        "LNG": [0.01, 0.02, 0.03, 0.04, 0.05, 0.06],
                        "NEWCO": [0.01, np.nan, np.nan, np.nan, np.nan, 0.06],      # no first trading day recorded
                        "SPY": [0.01, 0.02, 0.03, 0.04, 0.05, 0.06],
                        "AAA": [np.nan] * 5 + [0.06]}, index=ix)                    # Yahoo data: from 2026-11-13
    out, info = AL.listing_cut(alp, {"ROIV": "2021-10-01", "LNG": None})
    assert out.loc[:"2021-10-01", "ROIV"].isna().all() and out.at[pd.Timestamp("2021-10-04"), "ROIV"] == 0.04
    assert out["LNG"].equals(alp["LNG"]) and out["SPY"].equals(alp["SPY"]) and out["AAA"].equals(alp["AAA"])
    assert out.loc[:"2026-11-12", "NEWCO"].isna().all() and out.at[pd.Timestamp("2026-11-13"), "NEWCO"] == 0.06
    assert info["joiners"]["ROIV"] == {"first_trading_day": "2021-10-01", "returns_left_out": 3,
                                       "first_return": "2021-10-04"}
    assert info["joiners"]["LNG"] == {"first_trading_day": "before 2016", "returns_left_out": 0,
                                      "first_return": "2020-12-10"}
    assert len(info["held_back"]) == 1 and info["held_back"][0].startswith("NEWCO: 1 returns")
    assert alp.at[pd.Timestamp("2020-12-10"), "ROIV"] == 0.01                      # the store is not changed
    assert AL.LISTED == {"LNG": None, "RKT": "2020-08-06", "ROIV": "2021-10-01", "SN": "2023-07-31"}


def test_apply_uses_a_joiners_history_only_when_the_check_covered_it_from_its_first_day():
    flags = pd.DataFrame([{"date": pd.Timestamp("2016-01-04"), "ticker": "SN", "kind": AC.UNLISTED, "reason": "",
                           "D": 0.01, "E": 0.0, "r_all": 0.1, "r_split": 0.09, "value": 0.09, "handling": AC.REPLACED}])
    last = {"rule_id": AC.RULE_ID, "feed": "iex", "checked_through": "2026-11-18", "window": ["2026-11-13", "2026-11-18"],
            "joiners_window": ["2016-01-04", "2026-11-12"], "joiners": {"SN": ["2016-01-04", "2026-11-12"]}}
    out, info = AC.apply(store(), flags, {"last_success": last}, "iex")
    assert out.at[pd.Timestamp("2016-01-04"), "SN"] == 0.09 and out.at[pd.Timestamp("2026-11-12"), "SN"] == 0.01
    assert info["joiners_covered"] == ["SN"] and info["joiner_returns_held_back"] == 0 and info["replaced"] == 1
    assert info["days"] == [f"2016-01-04 SN: {AC.UNLISTED} (replaced)"]
    late = {**last, "joiners": {"SN": ["2026-11-12", "2026-11-12"]}}             # did not start at its first day
    out, info = AC.apply(store(), flags, {"last_success": late}, "iex")
    assert out.loc[:"2026-11-12", "SN"].isna().all() and info["joiner_returns_held_back"] == 2
    assert info["replaced"] == 0 and info["joiners_covered"] == []
    assert out.at[pd.Timestamp("2026-11-13"), "SN"] == 0.02                       # its checked days after 2026-11-12 stay


# ---- the client and the refresh step -------------------------------------------------------------

def passed_result(feed="iex"):
    return {"rule_id": OV.RULE_IDS[feed], "feed": feed, "passed": True, "run_utc": "2026-12-17T12:00:00+00:00",
            "conditions": {"P1": {"pass": True}}, "b1": {"pass": True}}


def test_action_records_follow_pages_and_keep_the_list_name():
    s = Session([Resp({"corporate_actions": {"cash_dividends": [div("BRK.B", "2026-11-20", 1.0)]}, "next_page_token": "p2"}),
                 Resp({"corporate_actions": {"name_changes": [rename("OLD", "NEW", "2026-12-01", "A", "B")]}})])
    c = AL.Client((KEY, SECRET), "iex", session=s, sleep=lambda x: None, clock=lambda: 0.0)
    recs = c.action_records(["BRK-B"], "2026-11-01", "2027-03-31")
    assert [r["kind"] for r in recs] == ["cash_dividends", "name_changes"]
    assert all(call["url"] == AL.ACTIONS_URL for call in s.calls) and s.calls[0]["params"]["symbols"] == "BRK.B"
    assert s.calls[0]["params"]["end"] == "2027-03-31" and s.calls[1]["params"]["page_token"] == "p2"


def test_refresh_without_keys_or_overlap_result_runs_nothing_and_says_why(tmp_path):
    e = AC.refresh(tmp_path, env={}, reg=lambda n: None, kf=lambda n: None, session=Session([]), log=lambda m: None)
    assert e["status"] == "skipped" and "keys are not set" in e["reason"]
    e = AC.refresh(tmp_path, env=KEYS_ENV, reg=lambda n: None, session=Session([]), log=lambda m: None)
    assert e["status"] == "skipped" and "has not run yet for the IEX feed" in e["reason"]
    assert AC.read_log(tmp_path)["status"] == "skipped" and "last_success" not in AC.read_log(tmp_path)


def check_session():
    days, closes = ["2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17"], [100.0, 101.0, 100.0, 102.0]
    bars = {"bars": {"AAA": [bar(d, c) for d, c in zip(days, closes)],
                     "SPY": [bar(d, 600.0 + i) for i, d in enumerate(days)]}}
    actions = {"corporate_actions": {"cash_dividends": [div("AAA", "2026-11-16", 1.0, process="2026-12-01")]}}
    return Session([Resp(bars), Resp(bars), Resp(actions)])            # split bars, raw bars, actions


def test_refresh_checks_the_stored_days_and_logs_dates_and_tickers_only(tmp_path):
    (tmp_path / AL.result_file("iex")).write_text(json.dumps(passed_result()))
    ix = pd.DatetimeIndex(["2026-11-13", "2026-11-16", "2026-11-17"])
    E = 1.0 / (101.0 - 1.0)
    r_split = pd.Series([0.01, 100.0 / 101.0 - 1, 0.02], index=ix)
    AL.save_returns(tmp_path, pd.DataFrame({"AAA": [0.01, (1 + r_split.iloc[1]) * (1 + 2 * E) - 1, 0.02],
                                            "SPY": [1 / 600, 1 / 601, 1 / 602]}, index=ix), "iex")
    s = check_session()
    now = datetime(2026, 11, 18, 23, 0, tzinfo=timezone.utc)
    e = AC.refresh(tmp_path, env=KEYS_ENV, reg=lambda n: None, session=s, now=now, log=lambda m: None)
    assert e["status"] == "checked" and e["window"] == ["2026-11-13", "2026-11-17"] and e["flags"] == 1
    assert e["flagged_days"] == [f"2026-11-16 AAA: {AC.LARGER} (replaced)"] and e["name_days"] == 6
    adj = [c["params"].get("adjustment") for c in s.calls]
    assert adj == ["split", "raw", None] and s.calls[2]["url"] == AL.ACTIONS_URL
    assert s.calls[2]["params"]["end"] == "2027-03-17" and s.calls[2]["params"]["start"] == "2025-09-09"
    flags = AC.load_flags(tmp_path, "iex")
    assert flags["value"].iloc[0] == pytest.approx((1 + r_split.iloc[1]) * (1 + E) - 1)
    text = (tmp_path / AL.LOG_FILE).read_text(encoding="utf-8")
    assert KEY not in text and SECRET not in text and json.loads(text)[AC.LOG_KEY]["last_success"]["checked_through"] == "2026-11-17"
    # a later failure keeps the previous success for the build
    e = AC.refresh(tmp_path, env=KEYS_ENV, reg=lambda n: None, session=Session([Resp({"message": f"forbidden {KEY}"}, 403)]),
                   now=now, log=lambda m: None)
    assert e["status"] == "failed" and KEY not in e["error"]
    log = AC.read_log(tmp_path)
    assert log["status"] == "failed" and log["last_success"]["checked_through"] == "2026-11-17"


def test_refresh_also_checks_a_joiners_history_from_its_first_trading_day(tmp_path):
    (tmp_path / AL.result_file("iex")).write_text(json.dumps(passed_result()))
    ix = pd.DatetimeIndex(["2023-07-28", "2023-08-01", "2023-08-02", "2026-11-13", "2026-11-16"])
    # SN: one bar of the earlier ticker holder (left out), then SharkNinja; on 2023-08-02 Alpaca's
    # adjusted return carries a 1% step with no dividend listed
    AL.save_returns(tmp_path, pd.DataFrame({"AAA": [np.nan, np.nan, np.nan, 0.01, 102.0 / 101.0 - 1],
                                            "SN": [0.5, 0.02, 0.01, 0.0, 0.0]}, index=ix), "iex")
    days_a = ["2026-11-12", "2026-11-13", "2026-11-16"]
    bars_a = {"bars": {"AAA": [bar(d, c) for d, c in zip(days_a, [100.0, 101.0, 102.0])],
                       "SN": [bar(d, 50.0) for d in days_a]}}
    days_b = ["2023-07-31", "2023-08-01", "2023-08-02"]
    bars_b = {"bars": {"SN": [bar(d, c) for d, c in zip(days_b, [50.0, 51.0, 51.0])]}}
    none = {"corporate_actions": {}}
    s = Session([Resp(bars_a), Resp(bars_a), Resp(none), Resp(bars_b), Resp(bars_b), Resp(none)])
    now = datetime(2026, 11, 18, 23, 0, tzinfo=timezone.utc)
    e = AC.refresh(tmp_path, env=KEYS_ENV, reg=lambda n: None, session=s, now=now, log=lambda m: None)
    assert e["status"] == "checked" and e["window"] == ["2026-11-13", "2026-11-16"]
    assert e["joiners_window"] == ["2023-08-01", "2023-08-02"] and e["joiners"] == {"SN": ["2023-08-01", "2023-08-02"]}
    assert e["listing"]["joiners"]["SN"]["returns_left_out"] == 1 and e["name_days"] == 6 and e["names"] == 2
    assert e["flagged_days"] == [f"2023-08-02 SN: {AC.UNLISTED} (replaced)"]
    adj = [c["params"].get("adjustment") for c in s.calls]
    assert adj == ["split", "raw", None, "split", "raw", None]
    assert s.calls[3]["params"]["symbols"] == "SN" and s.calls[3]["params"]["start"].startswith("2023-07-22")
    assert s.calls[5]["params"]["start"] == "2022-05-28" and s.calls[5]["params"]["end"] == "2023-11-30"
    last = AC.read_log(tmp_path)["last_success"]
    assert last["joiners"] == {"SN": ["2023-08-01", "2023-08-02"]} and last["checked_through"] == "2026-11-16"
    # the build: SN's history is covered, its flagged day takes Alpaca's split-adjusted return
    cut, _ = AL.listing_cut(AL.load_returns(tmp_path, "iex"))
    out, info = AC.apply(cut, AC.load_flags(tmp_path, "iex"), AC.read_log(tmp_path), "iex")
    assert info["joiners_covered"] == ["SN"] and out.at[pd.Timestamp("2023-08-02"), "SN"] == pytest.approx(0.0)
    assert np.isnan(out.at[pd.Timestamp("2023-07-28"), "SN"]) and out.at[pd.Timestamp("2023-08-01"), "SN"] == 0.02


def test_refresh_values_a_spin_off_from_the_new_companys_close_on_the_ex_date(tmp_path):
    (tmp_path / AL.result_file("iex")).write_text(json.dumps(passed_result()))
    ix = pd.DatetimeIndex(["2026-11-13", "2026-11-16", "2026-11-17"])
    # AAA distributes half a share of NEW.A (close 60) on 2026-11-17 and falls from 100 to 70: the
    # listed-terms return is 0, while Alpaca's adjusted return says 5%
    AL.save_returns(tmp_path, pd.DataFrame({"AAA": [0.01, 100.0 / 101.0 - 1, 0.05]}, index=ix), "iex")
    days = ["2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17"]
    bars = {"bars": {"AAA": [bar(d, c) for d, c in zip(days, [100.0, 101.0, 100.0, 70.0])]}}
    actions = {"corporate_actions": {"spin_offs": [{**spin_on(new="NEW.A"), "process_date": "2026-11-20"}]}}
    new = {"bars": {"NEW.A": [bar("2026-11-17", 60.0)]}}
    s = Session([Resp(bars), Resp(bars), Resp(actions), Resp(new)])
    now = datetime(2026, 11, 18, 23, 0, tzinfo=timezone.utc)
    e = AC.refresh(tmp_path, env=KEYS_ENV, reg=lambda n: None, session=s, now=now, log=lambda m: None)
    assert e["status"] == "checked" and e["spinoff_days"] == 1 and e["name_days"] == 3
    assert e["flagged_days"] == [f"2026-11-17 AAA: {AC.SPIN_OFF_TERMS}; spin-off of NEW-A (replaced)"]
    p = s.calls[3]["params"]
    assert (p["adjustment"], p["asof"], p["symbols"]) == ("raw", "2026-11-17", "NEW.A")
    assert p["start"].startswith("2026-11-17") and len(s.calls) == 4
    assert AC.load_flags(tmp_path, "iex")["value"].iloc[0] == pytest.approx(0.0)
    text = (tmp_path / AL.LOG_FILE).read_text(encoding="utf-8")
    assert KEY not in text and SECRET not in text and "0.05" not in text
    # the build: the flagged day takes the listed-terms return
    cut, _ = AL.listing_cut(AL.load_returns(tmp_path, "iex"))
    out, info = AC.apply(cut, AC.load_flags(tmp_path, "iex"), AC.read_log(tmp_path), "iex")
    assert out.at[pd.Timestamp("2026-11-17"), "AAA"] == pytest.approx(0.0) and info["check_addendum"] == AC.ADDENDUM
