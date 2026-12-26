"""Check the replaced spin-off days of the frozen Yahoo panel against their listed terms
(docs/spinoff_days.md, rule spinoff-days-v1, Amendment 2).

    python -u scripts/value_spinoff_days.py      # needs the Alpaca keys (README, "Alpaca keys")

Reads Alpaca's all-adjusted returns on the days of hfd.spinoffs.DAYS (spinoff_returns_<feed>.parquet,
written by scripts/find_spinoff_days.py) and puts each day through the Alpaca adjustment check
(hfd.adjcheck, rule alpaca-adjustment-check-v1 with Addendum 2): the parent's split-adjusted and raw
bars as of 2026-11-12, its corporate actions, and the new company's raw close on the ex-date. A day
flagged as a spin-off off its listed terms takes the listed-terms return, a day within the tolerance
keeps Alpaca's value, and any other outcome sets the day missing.

Writes, locally only, the value the build puts on each day (spinoff_checked_<feed>.parquet in
data/raw/local/alpaca). Prints each day's date, ticker, kind and handling, never a value.

Exit code: 0 done, 1 download failed, 2 no Alpaca values stored (run scripts/find_spinoff_days.py
first), 3 keys not set, 4 invalid HFD_ALPACA_FEED.
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hfd import alpaca as AL                 # noqa: E402
from hfd import spinoffs as SP               # noqa: E402
from hfd.paths import ALPACA_DIR             # noqa: E402


def say(msg: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def main() -> int:
    try:
        feed, where = AL.feed_setting()
    except ValueError as exc:
        say(f"{exc}; nothing downloaded")
        return 4
    alpaca = SP.load_alpaca(ALPACA_DIR, feed)
    if alpaca is None:
        say(f"no Alpaca values stored for the {feed} feed (run scripts/find_spinoff_days.py first); nothing downloaded")
        return 2
    keys = AL.load_keys()
    if keys is None:
        say(f"Alpaca keys not set: {AL.key_status()} (README, 'Alpaca keys'); nothing downloaded")
        return 3
    say(f"rule {SP.RULE_ID}, {SP.AMENDMENT}; feed {feed} ({where}); keys found: {AL.key_status()}")
    say(f"check: {SP.AC.RULE_ID}, {SP.AC.ADDENDUM}; parent's bars as of {SP.ASOF}")
    client = AL.Client(keys, feed)
    try:
        checked, info = SP.check_days(client, alpaca)
    except AL.AlpacaError as exc:
        say(f"Alpaca download failed: {AL.scrub(str(exc), keys)}; nothing written")
        return 1
    p = SP.save_checked(ALPACA_DIR, feed, checked)
    say(f"{info['listed']} days checked with {info['calls']} requests: {info['replaced']} take the listed-terms "
        f"return, {info['kept']} keep Alpaca's value, {info['set_missing']} set missing; written {p.name} (local only)")
    for line in info["days"]:
        say("  " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
