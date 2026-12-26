"""Spin-off days (docs/spinoff_days.md, rule spinoff-days-v1 with Amendments 1 and 2): detection,
selection, reasons, the local values files, the check against listed terms (mocked HTTP) and the
replacement in the panel. Synthetic data only: no keys, no network."""
import json
import re

import numpy as np
import pandas as pd
import pytest

from hfd import adjcheck as AC
from hfd import alpaca as AL
from hfd import sources as S
from hfd import spinoffs as SP

DAYS = S.nyse_days("2020-03-02", "2020-03-09")          # Mon 2 .. Mon 9 March 2020
KEY, SECRET = "PKFAKEKEYID0003", "fAkEsEcReT-spinoff-tests"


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
        return self.responses.pop(0)


def test_one_day_returns_never_span_a_missing_bar():
    b = pd.DataFrame({"symbol": ["A"] * 4, "close": [10.0, 11.0, 12.0, 12.6],
                      "date": pd.to_datetime(["2020-03-02", "2020-03-03", "2020-03-05", "2020-03-06"])})
    r = SP.one_day_returns(b, DAYS)
    assert np.isclose(r.at[pd.Timestamp("2020-03-03"), "A"], 0.1)
    assert np.isnan(r.at[pd.Timestamp("2020-03-04"), "A"]) and np.isnan(r.at[pd.Timestamp("2020-03-05"), "A"])
    assert np.isclose(r.at[pd.Timestamp("2020-03-06"), "A"], 0.05)
    b["open"] = [10.0, 10.0, 12.5, 12.0]
    assert np.isclose(SP.open_to_close(b, DAYS).at[pd.Timestamp("2020-03-06"), "A"], 0.05)


def frames():
    idx = DAYS[1:]
    cols = ["SPIN", "OTC", "SPECIAL", "NOISE", "QUIET"]
    A = pd.DataFrame(0.01, index=idx, columns=cols)
    P, Y = A.copy(), A.copy()
    OC = pd.DataFrame(np.nan, index=idx, columns=cols)
    d = idx[1]
    # SPIN: a spin-off worth 19% of the previous close; Yahoo booked the unadjusted drop
    A.at[d, "SPIN"] = 0.0125
    P.at[d, "SPIN"] = 0.81 * 1.0125 - 1.0
    Y.at[d, "SPIN"] = P.at[d, "SPIN"]
    # OTC: a spin-off worth 20%; Yahoo booked the open-to-close return, 2.5% away from close-to-close
    A.at[d, "OTC"] = 0.005
    P.at[d, "OTC"] = 0.80 * 1.005 - 1.0
    OC.at[d, "OTC"] = 0.03
    Y.at[d, "OTC"] = 0.03
    # SPECIAL: a 2% special dividend that Yahoo booked correctly
    A.at[d, "SPECIAL"] = 0.02
    P.at[d, "SPECIAL"] = 0.0                                               # the price fell by the dividend
    Y.at[d, "SPECIAL"] = 0.02
    # NOISE: a 3% gap without any distribution (not a corporate action)
    Y.at[d, "NOISE"] = A.at[d, "NOISE"] + 0.03
    return Y, P, A, OC, d


def test_detect_replaces_distribution_days_with_a_gap_only():
    Y, P, A, OC, d = frames()
    cand = SP.detect(Y, P, A, OC, window=(DAYS[0], DAYS[-1]))
    by = {r["ticker"]: r for _, r in cand.iterrows()}
    assert set(by) == {"SPIN", "OTC", "SPECIAL", "NOISE"}                  # QUIET is never flagged
    assert set(cand.loc[cand["replace"], "ticker"]) == {"SPIN", "OTC"}
    assert by["SPIN"]["booking"] == "unadjusted" and by["OTC"]["booking"] == "open-to-close"
    assert by["SPECIAL"]["booking"] == "adjusted" and not by["SPECIAL"]["replace"]
    assert by["NOISE"]["booking"] == "other" and not by["NOISE"]["replace"]
    assert np.isclose(by["SPIN"]["distribution"], 1 / 0.81 - 1) and np.isclose(by["SPIN"]["alpaca"], 0.0125)
    assert (cand["date"] == d).all()
    # outside the window nothing is flagged
    assert SP.detect(Y, P, A, OC, window=(DAYS[3], DAYS[-1])).empty


def test_reasons_name_the_corporate_action_and_yahoos_booking():
    Y, P, A, OC, d = frames()
    cand = SP.detect(Y, P, A, OC, window=(DAYS[0], DAYS[-1]))
    cand = cand[cand["replace"]].reset_index(drop=True)
    acts = pd.DataFrame({"type": ["spin_offs", "cash_dividends"], "symbol": ["SPIN", "OTC"],
                         "ex_date": [d + pd.Timedelta(days=1), d], "new_symbol": ["NEWCO", None],
                         "special": [None, True], "rate": [0.5, 3.0]})
    why = dict(zip(cand["ticker"], SP.reasons(cand, acts)))
    assert why["SPIN"] == "spin-off of NEWCO; Yahoo booked the unadjusted price drop"
    assert why["OTC"] == "special cash dividend; Yahoo booked the open-to-close return"
    far = acts.assign(ex_date=d + pd.Timedelta(days=10))
    assert all(r.startswith("distribution in Alpaca's adjustment") for r in SP.reasons(cand, far))
    assert all(r.startswith("distribution in Alpaca's adjustment") for r in SP.reasons(cand, None))


def test_amendment_1_replaces_only_listed_actions_that_yahoo_left_unadjusted():
    Y, P, A, OC, d = frames()
    # ORDINARY: a distribution that exists only in Alpaca's adjustment (a duplicated dividend record);
    # Yahoo shows the plain price move, so v1 flags it as unadjusted
    for f in (Y, P, A, OC):
        f["ORDINARY"] = 0.01
    A.at[d, "ORDINARY"], P.at[d, "ORDINARY"], Y.at[d, "ORDINARY"] = 0.02, 0.0, 0.0
    cand = SP.detect(Y, P, A, OC, window=(DAYS[0], DAYS[-1]))
    assert set(cand.loc[cand["replace"], "ticker"]) == {"SPIN", "OTC", "ORDINARY"}
    acts = pd.DataFrame({"type": ["spin_offs", "spin_offs", "cash_dividends", "cash_dividends"],
                         "symbol": ["SPIN", "OTC", "ORDINARY", "ORDINARY"], "ex_date": [d, d, d, d],
                         "new_symbol": ["NEWCO", "OTHERCO", None, None], "special": [None, None, False, False],
                         "rate": [1.0, 0.5, 0.2, 0.2]})
    keep = SP.select(cand, acts)
    assert set(cand.loc[keep, "ticker"]) == {"SPIN"}         # OTC was booked open-to-close; ORDINARY is not listed
    assert not SP.select(cand, None).any()                    # no corporate-action list: nothing is replaced
    special = acts.assign(special=[None, None, True, False])
    assert set(cand.loc[SP.select(cand, special), "ticker"]) == {"SPIN", "ORDINARY"}
    late = acts.assign(ex_date=d + pd.Timedelta(days=SP.REASON_DAYS + 1))
    assert not SP.select(cand, late).any()
    assert SP.select(cand.iloc[0:0], acts).empty


def test_holding_return_is_close_plus_distribution_over_previous_close():
    # a 1-for-3 spin-off of a 30.0 company from a 100.0 parent that closes at 92.0: (92 + 10) / 100 - 1
    assert np.isclose(SP.holding_return(100.0, 92.0, 30.0 / 3), 0.02)
    assert np.isclose(SP.holding_return(50.0, 49.0, 1.0), 0.0)          # a dividend paid out of the price


def test_values_file_round_trip_and_feed_guard(tmp_path):
    Y, P, A, OC, d = frames()
    cand = SP.detect(Y, P, A, OC, window=(DAYS[0], DAYS[-1]))
    SP.save_values(tmp_path, "iex", cand[cand["replace"]])
    v = SP.load_alpaca(tmp_path, "iex")
    assert np.isclose(v[(d, "SPIN")], 0.0125) and len(v) == 2
    assert SP.load_alpaca(tmp_path, "sip") is None and SP.load_alpaca(tmp_path, None) is None
    # Amendment 2: Alpaca's values alone are not what the build uses; the days stay missing until checked
    assert SP.load_values(tmp_path, "iex") is None


def bar(day, close):
    return {"t": f"{day}T04:00:00Z", "o": close, "h": close, "l": close, "c": close, "v": 100}


def parent_bars(t):
    # previous raw close 100 on 2026-03-31; on 2026-04-01 the price falls 30% as the spin-off goes ex
    return Resp({"bars": {t: [bar(d, c) for d, c in (("2026-03-30", 101.0), ("2026-03-31", 100.0), ("2026-04-01", 70.0))]}})


def spin_record(src, new):
    return {"id": f"s-{src}-{new}", "source_symbol": src, "new_symbol": new, "ex_date": "2026-04-01",
            "new_rate": 0.5, "source_rate": 1, "process_date": "2026-04-03"}


def test_amendment_2_checks_each_day_against_its_listed_terms(tmp_path):
    """Each parent distributes half a share of a new company that closes at 60 on 2026-04-01: the
    listed-terms return is -0.30 + 0.5 * 60 / 100 = 0. AAA's stored Alpaca value is 5 points off it, BBB's
    half a point; CCC has no spin-off listed that day; DDD has no Alpaca value."""
    ex = pd.Timestamp("2026-04-01")
    days = (("2026-04-01", "AAA", "r"), ("2026-04-01", "BBB", "r"), ("2026-04-01", "CCC", "r"), ("2026-04-01", "DDD", "r"))
    alpaca = pd.DataFrame({"date": [ex] * 3, "ticker": ["AAA", "BBB", "CCC"], "alpaca": [0.05, 0.005, 0.05]})
    SP.save_values(tmp_path, "iex", alpaca)
    responses = []
    for t, new in (("AAA", "NEW.A"), ("BBB", "NEW.B")):
        responses += [parent_bars(t), parent_bars(t), Resp({"corporate_actions": {"spin_offs": [spin_record(t, new)]}}),
                      Resp({"bars": {new: [bar("2026-04-01", 60.0)]}})]
    responses += [parent_bars("CCC"), parent_bars("CCC"), Resp({"corporate_actions": {}})]
    s = Session(responses)
    client = AL.Client((KEY, SECRET), "iex", session=s, sleep=lambda x: None, clock=lambda: 0.0)
    out, info = SP.check_days(client, SP.load_alpaca(tmp_path, "iex"), days)

    by = out.set_index("ticker")
    assert by.at["AAA", "kind"] == AC.SPIN_OFF_TERMS and by.at["AAA", "handling"] == AC.REPLACED
    assert by.at["AAA", "value"] == pytest.approx(0.0) and by.at["AAA", "reason"] == "spin-off of NEW-A"
    assert by.at["BBB", "kind"] == SP.WITHIN and by.at["BBB", "handling"] == SP.KEPT and by.at["BBB", "value"] == 0.005
    assert by.at["CCC", "kind"] == SP.NOT_SPIN and by.at["CCC", "reason"] == AC.UNLISTED and np.isnan(by.at["CCC", "value"])
    assert by.at["DDD", "kind"] == SP.NO_ALPACA and by.at["DDD", "handling"] == AC.SET_MISSING
    assert (info["replaced"], info["kept"], info["set_missing"], info["calls"]) == (1, 1, 2, 11) and len(s.calls) == 11
    assert info["days"][0] == f"2026-04-01 AAA: {AC.SPIN_OFF_TERMS}; spin-off of NEW-A (replaced)"
    text = json.dumps(info)
    assert "0.05" not in text and "0.005" not in text and KEY not in text and SECRET not in text
    # the parent's bars as of the rule's date, the new company's close as of the ex-date
    adj = [(c["params"].get("adjustment"), c["params"].get("asof")) for c in s.calls[:4]]
    assert adj == [("split", SP.ASOF), ("raw", SP.ASOF), (None, None), ("raw", "2026-04-01")]
    assert s.calls[3]["params"]["symbols"] == "NEW.A"

    # the build: the checked values, the unadjusted Yahoo value never
    SP.save_checked(tmp_path, "iex", out)
    tr = pd.DataFrame(-0.30, index=pd.DatetimeIndex(["2026-03-31", "2026-04-01"]), columns=["AAA", "BBB", "CCC", "DDD"])
    panel, done = SP.apply(tr, SP.load_values(tmp_path, "iex"), days)
    assert panel.at[ex, "AAA"] == pytest.approx(0.0) and panel.at[ex, "BBB"] == 0.005
    assert np.isnan(panel.at[ex, "CCC"]) and np.isnan(panel.at[ex, "DDD"])
    assert done["replaced"] == 2 and done["set_missing"] == ["CCC 2026-04-01", "DDD 2026-04-01"]
    # a day checked with another Alpaca value than the one stored now is set missing until checked again
    SP.save_values(tmp_path, "iex", alpaca.assign(alpaca=[0.06, 0.005, 0.05]))
    v = SP.load_values(tmp_path, "iex")
    assert (ex, "AAA") not in v.index and v[(ex, "BBB")] == 0.005
    panel, done = SP.apply(tr, v, days)
    assert np.isnan(panel.at[ex, "AAA"]) and done["set_missing"][0] == "AAA 2026-04-01"


def test_apply_puts_alpaca_values_on_listed_days_or_sets_them_missing():
    tr = pd.DataFrame(-0.15, index=DAYS, columns=["A", "B"])
    days = (("2020-03-03", "A", "r"), ("2020-03-04", "B", "r"), ("2020-03-05", "ZZZ", "r"), ("1990-01-02", "A", "r"))
    values = pd.Series([0.0125], index=pd.MultiIndex.from_tuples([(pd.Timestamp("2020-03-03"), "A")]))
    out, info = SP.apply(tr, values, days)
    assert out.at[pd.Timestamp("2020-03-03"), "A"] == 0.0125
    assert np.isnan(out.at[pd.Timestamp("2020-03-04"), "B"])               # no value: missing, never Yahoo's
    assert info["replaced"] == 1 and info["set_missing"] == ["B 2020-03-04"]
    assert info["not_in_panel"] == ["ZZZ 2020-03-05", "A 1990-01-02"]
    assert (tr == -0.15).all().all()                                       # the input is not changed
    out2, info2 = SP.apply(tr, None, days)
    assert np.isnan(out2.at[pd.Timestamp("2020-03-03"), "A"]) and info2["replaced"] == 0
    assert (out2.drop(index=[pd.Timestamp("2020-03-03"), pd.Timestamp("2020-03-04")]) == -0.15).all().all()


def test_the_committed_list_holds_dates_tickers_and_reasons_only():
    days = SP.days_frame()
    assert not days.duplicated(["date", "ticker"]).any()
    nyse = S.nyse_days(*SP.WINDOW)
    assert len(days) > 0
    for _, r in days.iterrows():
        assert pd.Timestamp(r["date"]) in nyse and r["ticker"] and r["ticker"] == r["ticker"].strip()
        assert r["reason"] and not re.search(r"\d+\.\d|%", r["reason"])      # no Alpaca values in the repo
        # Amendment 1: a listed spin-off or special dividend that Yahoo left unadjusted
        assert r["reason"].startswith(("spin-off", "special cash dividend")) and r["reason"].endswith("unadjusted price drop")
