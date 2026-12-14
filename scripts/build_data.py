"""Build the processed data from the files already in data/raw/public (no network access).

Usually run through scripts/refresh_data.py, which downloads the public sources first, builds into a
staging folder, checks it and swaps it in. This entry point builds directly into --out (default
data/processed). See hfd/build.py for what goes where.

    python scripts/build_data.py [--out DIR]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hfd.build import build            # noqa: E402
from hfd.paths import DATA             # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=DATA / "processed")
    a = ap.parse_args()
    man = build(a.out)
    for row in man["series_end"]:
        print(f"  {row['source']}: {row['end']} ({row['status']})")


if __name__ == "__main__":
    main()
