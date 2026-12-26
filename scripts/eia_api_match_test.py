"""Run the EIA API match test of docs/eia_api_rule.md (rule eia-api-match-v1) once.

    python -u scripts/eia_api_match_test.py

Downloads US retail electricity sales from EIA's API v2 (route electricity/retail-sales, all sectors,
the 50 states and DC plus the US row, monthly from 2010-01). It compares them with the stored EIA-861M
file the rule names and saves the rows (data/raw/public/eia/retail_sales_api.csv) and the result
(data/raw/public/eia/api_match_result.json). Once a result exists, the script reports it and downloads
nothing: the test runs once.

The key is EIA_API_KEY: from the process environment, the user environment in the registry, or a keys
file named by eia_key_path.txt or alpaca_keys_path.txt (README, "EIA key"). It is never printed; the
script says only where it was found.

Exit codes: 0 pass, 1 fail, 2 download or parse error (no result written, so it can be run again),
3 no key.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hfd import eia_api as E                         # noqa: E402
from hfd.paths import PUBLIC_RAW                     # noqa: E402


def main() -> int:
    res = E.load_result(PUBLIC_RAW)
    if res is not None:
        print(f"the match test has run already ({E.RESULT_FILE}); it runs once. Its result:")
        for line in E.summary(res):
            print(line)
        return 0 if res.get("passed") else 1
    key, where = E.key_lookup()
    if key is None:
        print(f"no key: {E.NO_KEY}")
        return 3
    print(f"key: found in the {where}")
    try:
        res = E.run_match(PUBLIC_RAW, E.Client(key), log=print)
    except Exception as exc:                          # nothing written: the test can run again
        print("download or parse error, no result written: " + E.scrub(f"{type(exc).__name__}: {exc}", key)[:400])
        return 2
    for line in E.summary(res):
        print(line)
    print("the refresh uses the EIA API from now on (python -u scripts/refresh_data.py)" if res["passed"]
          else "the refresh keeps the EIA-861M file (docs/eia_api_rule.md, 'What happens on a fail')")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
