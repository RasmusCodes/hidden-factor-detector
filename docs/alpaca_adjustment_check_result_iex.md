# Alpaca adjustment check: first run, IEX feed

Rule `alpaca-adjustment-check-v1` ([alpaca_adjustment_check.md](alpaca_adjustment_check.md)) was
committed in `3c4e808` before this run. The run was on 2026-12-26, right after the weekly Alpaca
download step had added the session of 2026-12-24. It used the same keys and the free plan's
endpoints.

| | |
|---|---|
| Window | 2026-11-13 to 2026-12-24 (29 sessions) |
| Names | 507: the panel's stocks, the index joiners, SPY, IWF and IWD |
| Name-days checked | 14,685 |
| Dividend days checked | 251, two of them special dividends (COST 2026-11-24, WRB 2026-12-14) |
| Corporate-action records | 2,537; on the window's days the cleaning dropped none |
| Requests | 19 |
| **Flagged days** | **none** |

- **The 120-day look-ahead was needed.** About 40% of the dividends checked had process dates after
  the run. The endpoint listed them, and Alpaca's bars already carried them: Alpaca applies a dividend
  from its ex-date, before the dividend is processed.
- **Not checked, value kept:** IP 2026-12-07, the spin-off of SMDS. Alpaca applied an adjustment. The
  size of an applied spin-off adjustment is outside the rule ("Limits" in the rule note).
- **Also in the window:**
  - SNDK's split of 2026-11-20 came with no dividend, so the day was checked like any other. It was
    not flagged.
  - SYY changed CUSIP under the same ticker on 2026-12-17. A change under the same ticker drops no
    records by itself, and no SYY day was flagged.

## What changes

Nothing is replaced or set missing. The build uses Alpaca's days through 2026-12-24.

No published number changes:

- The check changes only Alpaca days from 2026-11-13 on.
- The reports and results tables were computed on the frozen research vintage and its corrected copy,
  which a refresh never touches.
- The public web bundle uses no Alpaca data. Its sources are the Ken French library, the Fed GSW
  curve, Treasury yields, EIA WTI and EIA-861M, plus the results files.
- A bundle exported from the build made before the check and one exported from the build made after
  it differ only in their build date.

## Next runs

The check runs every week as step 3 of `scripts/refresh_data.py`, in the task "hfd data refresh"; the
next run is on 2026-12-31. Each run checks the whole span from 2026-11-13 again. Flagged days, if any,
are listed in `data/raw/local/alpaca/fetch_log.json` and in the manifest, by date, ticker, kind and
reason.
