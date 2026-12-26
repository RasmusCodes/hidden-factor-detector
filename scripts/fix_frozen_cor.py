"""Write the corrected values of COR's CoreSite days in the frozen Yahoo panel (docs/frozen_cor_days.md).

    python -u scripts/fix_frozen_cor.py [--yahoo-json PATH]

Reads the Yahoo cache the frozen panel was built from (statarb's data/raw/yahoo/COR.json, read only;
nothing is downloaded) and checks each listed day (hfd.frozenfix.corrected_values): one dividend in the
cache that day, the panel's value equal to (close + that dividend) / previous close - 1, and Cencora's own
dividends on other days. Only then does it write the values to data/raw/local/frozen_fixes (local only,
never committed). When the bars of the spin-off comparison are present (data/raw/local/alpaca/
history_iex), it also prints the largest gap between the corrected value and Alpaca's split-adjusted
return on the days inside Alpaca's history: a cross-check, not used. It prints dates and gaps, never a
value. Exit 0 written, 2 a check failed, 3 no cache.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hfd import alpaca as AL               # noqa: E402
from hfd import frozen, frozenfix          # noqa: E402
from hfd import sources as S               # noqa: E402
from hfd.paths import ALPACA_DIR, FIXES_DIR, FROZEN_DIR, SRC  # noqa: E402


def alpaca_gap(values: pd.DataFrame) -> str:
    """Largest |corrected - Alpaca split-adjusted return| on the calibration days, in points."""
    p = ALPACA_DIR / "history_iex" / "bars_split.parquet"
    if not p.exists():
        return "no Alpaca history file: cross-check skipped"
    bars = pd.read_parquet(p)
    bars = bars[bars["symbol"] == frozenfix.TICKER]
    days = pd.DatetimeIndex([pd.Timestamp(d) for d in frozenfix.IN_CALIBRATION])
    cal = S.nyse_days(days.min() - pd.Timedelta(days=10), days.max())
    r = AL.close_returns(bars, cal).reindex(days)
    v = values.set_index("date")["value"].reindex(days)
    if frozenfix.TICKER not in r.columns:
        return "no COR bars in the Alpaca history file: cross-check skipped"
    gap = (v - r[frozenfix.TICKER]).abs()
    return (f"largest gap to Alpaca's split-adjusted return on the {int(gap.notna().sum())} days inside its "
            f"history: {gap.max() * 100:.3f} points")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--yahoo-json", type=Path, default=SRC["yahoo_raw_dir"] / f"{frozenfix.TICKER}.json")
    a = ap.parse_args()
    if not a.yahoo_json.exists():
        print(f"no Yahoo cache for {frozenfix.TICKER} ({a.yahoo_json.name}); nothing written")
        return 3
    chart = json.loads(a.yahoo_json.read_text(encoding="utf-8"))
    tr, _, _ = frozen.load(FROZEN_DIR)
    vals, problems = frozenfix.corrected_values(chart, tr[frozenfix.TICKER])
    if problems:
        print("checks failed; nothing written:")
        for p in problems:
            print("  " + p)
        return 2
    path = frozenfix.save_values(FIXES_DIR, vals)
    print(f"{len(vals)} days checked and written ({path.name}, local only): "
          + ", ".join(str(d.date()) for d in vals["date"]))
    print(alpaca_gap(vals))
    return 0


if __name__ == "__main__":
    sys.exit(main())
