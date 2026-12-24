"""Run the Alpaca overlap test once for the configured feed (docs/alpaca_overlap_rule.md).

    python -u scripts/alpaca_overlap_test.py          # needs APCA_API_KEY_ID and APCA_API_SECRET_KEY

Feed: HFD_ALPACA_FEED, 'iex' (the default: a paper-only account is entitled to IEX data only; rule
alpaca-overlap-iex-v1) or 'sip' (a full account; rule alpaca-overlap-v1). Any other value stops the
script; it never falls back to the other feed.

Downloads Alpaca daily bars of that feed (symbols as of 2026-11-12) for the frozen panel's names and
SPY, IWF, IWD: adjustment=raw, split and all from 2025-12-01 to 2026-11-12, and adjustment=all from
2015-12-31 to 2025-12-31 for the back-history check B1. Compares them with the frozen Yahoo returns
(hfd.overlap), writes data/raw/local/alpaca/overlap_result_<feed>.json and prints the numbers. The
thresholds are the rule's; this script never changes them. The build joins the two sources only when
that file says the test passed under the feed's rule id.

Exit code: 0 passed, 1 failed, 3 keys not set, 4 invalid HFD_ALPACA_FEED. The keys are read from the
environment, the user's environment in the registry, or the keys file named in alpaca_keys_path.txt
(README, "Alpaca keys"), and never printed: the script names where each was found, nothing more.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hfd import alpaca as AL                 # noqa: E402
from hfd import factors as fl                # noqa: E402
from hfd import frozen                       # noqa: E402
from hfd import overlap as OV                # noqa: E402
from hfd import sources as S                 # noqa: E402
from hfd.build import LOCAL_SAMPLE_NAMES     # noqa: E402
from hfd.paths import ALPACA_DIR             # noqa: E402


def say(msg: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def returns(client: AL.Client, names, start, end, adjustment: str) -> pd.DataFrame:
    bars = client.bars(names, start, end, adjustment=adjustment, asof=OV.ASOF)
    say(f"  {adjustment}: {len(bars)} bars for {bars['symbol'].nunique()} of {len(names)} names "
        f"({client.calls} calls so far)")
    return AL.close_returns(bars, S.nyse_days(start, end))


def main() -> int:
    try:
        feed, where = AL.feed_setting()
    except ValueError as exc:
        say(f"{exc}; nothing downloaded")
        return 4
    say(f"feed: {feed} ({where}); rule {OV.RULE_IDS[feed]}"
        + ("; IEX = trades of one exchange (what a paper-only account is entitled to)" if feed == "iex" else
           "; SIP = consolidated tape (needs a full account)"))
    keys, status, kfile = AL.load_keys(), AL.key_status(), AL.keys_file_status()
    file_note = (f"keys file: {'found' if kfile['found'] else 'NOT FOUND'}, names in it: {kfile['names'] or 'none'}"
                 if kfile["configured"] else "no keys file set up")
    if keys is None:
        say(f"Alpaca keys not set: {status}; {file_note} (README, 'Alpaca keys'); nothing downloaded")
        return 3
    say(f"keys found: {status}; {file_note}")
    meta = frozen.ensure(log=say)
    if meta is None:
        say("no frozen Yahoo snapshot and no caches to copy it from: nothing to compare")
        return 1
    tr, sec, etf = frozen.load()
    lo, hi = OV.WINDOW
    members = sec.loc[sec["is_current_member"] == True, "sid"].tolist()  # noqa: E712
    names = list(dict.fromkeys(members + fl.AI_INFRA_NAMES + fl.POWER_NAMES + LOCAL_SAMPLE_NAMES))
    window = tr.loc[lo:hi]
    stocks = [c for c in names if c in window.columns and window[c].notna().any()]
    universe = stocks + list(OV.ETFS)
    yahoo = pd.concat([tr[stocks], etf[list(OV.ETFS)]], axis=1)
    groups = OV.factor_groups(sec, stocks)
    say(f"universe: {len(stocks)} stocks + SPY, IWF, IWD; window {lo.date()} .. {hi.date()}; "
        f"{len(groups)} sector and basket factors")

    client = AL.Client(keys, feed)
    try:
        r = {adj: returns(client, universe, OV.DOWNLOAD_FROM, hi, adj) for adj in ("raw", "split", "all")}
        res = OV.evaluate(yahoo, r["raw"], r["split"], r["all"], universe, feed=feed, groups=groups)
        tested = [c for c, v in res["names"].items() if v.get("tested") and c not in OV.ETFS]
        say(f"B1: back history of {len(tested)} tested stocks, {OV.B1_FROM.date()} .. {OV.B1_SPAN[1].date()}")
        back = returns(client, tested, OV.B1_FROM, OV.B1_SPAN[1], "all")
        res["b1"] = OV.back_history(tr, back, tested)
    except AL.AlpacaError as exc:
        say(f"Alpaca download failed: {AL.scrub(str(exc), keys)}; no result written")
        return 1
    res.update(run_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"), calls=client.calls,
               feed_source=where, frozen_snapshot={"created_utc": meta["created_utc"],
                                                   "panel_sha256": meta["files"]["panel_tr.parquet"]["sha256"]},
               precedence=list(OV.PRECEDENCE), b1_min_days=OV.B1_MIN_DAYS)
    ALPACA_DIR.mkdir(parents=True, exist_ok=True)
    out = ALPACA_DIR / AL.result_file(feed)
    tmp = out.with_name(out.name + ".part")
    tmp.write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    tmp.replace(out)

    say(f"result: {'PASSED' if res['passed'] else 'FAILED'} (feed {feed}, rule {res['rule_id']}; {client.calls} calls)")
    for k, v in res["conditions"].items():
        detail = {kk: vv for kk, vv in v.items() if kk not in ("value", "threshold", "pass")}
        say(f"  {k} {'pass' if v['pass'] else 'FAIL'}: {v['value']} (needs {v['threshold']}) {detail if detail else ''}")
    say(f"  day classes in the window: {res['day_classes']}")
    say(f"  stocks failing their tests: {len(res['failures'])}; too short to test: {res['too_short']}")
    for f in res["failures"][:15]:
        say(f"    {f['name']}: {f['failed']} median {f.get('s1_median_bp')} bp, within tolerance "
            f"{f.get('s2_share_within_tol')}, corr {f.get('s3_corr')}, split max {f.get('s4_max_split_bp')} bp, "
            f"sum {f.get('s5_abs_sum_bp')} bp" + (f", day cover {f['s6_day_cover']}" if "s6_day_cover" in f else ""))
    for x in res["large_distributions"]:
        say(f"  large distribution {x['name']} {x['date']}: Yahoo {x['yahoo']}, Alpaca {x['alpaca']}")
    b1 = res["b1"]
    say(f"  B1 {'holds' if b1['pass'] else 'fails'}: median |annualised difference| {b1['median_abs_diff_pp']} pp "
        f"over {b1['stocks']} stocks (needs <= {b1['threshold_pp']} pp)")
    say(f"written: {out}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
