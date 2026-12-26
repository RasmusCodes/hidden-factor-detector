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
  size of an applied spin-off adjustment is outside the rule ("Limits" in the rule note). Addendum 2
  checks it (at the end).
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
next run is on 2026-12-31. Each run checks the whole span from 2026-11-13 again, and since Addendum 1
also the joiners' history (below). Since Addendum 2 it also values each applied spin-off from its
listed terms. Flagged days, if any, are listed in
`data/raw/local/alpaca/fetch_log.json` and in the manifest, by date, ticker, kind and reason.

## Addendum 1: the joiners' history, run of 2026-12-26

Addendum 1 ([rule note](alpaca_adjustment_check.md), at the end) was committed in `2959481` before this
run. The run was on 2026-12-26 with the same keys and endpoints. It checked the window above again and,
as a second span, the Alpaca history of the four index joiners before 2026-11-13.

| | |
|---|---|
| Joiners' history checked | LNG from 2020-07-28, RKT from 2020-08-07, ROIV from 2021-10-04, SN from 2023-08-01; each to 2026-11-12 |
| Left out before the first trading day | ROIV: 161 returns from 2020-12-10 to 2021-10-01, the bars of the SPAC that Roivant merged with. None for LNG, RKT or SN |
| Name-days checked | 19,953: 14,685 in the window, 5,268 in the joiners' history |
| Dividend days checked | 276 |
| Corporate-action records | 2,571; the cleaning dropped one, the same dividend listed twice (RKT 2025-03-20) |
| Requests | 23 |
| **Flagged days** | **one: RKT 2025-03-20** |

- **RKT 2025-03-20.** Rocket Companies' special dividend: Alpaca listed it twice and applied it twice.
  The day takes the rule's value for a flagged dividend day, rebuilt from the split-adjusted bars and
  the dividend counted once.
- **The window from 2026-11-13** still has no flagged day. IP 2026-12-07 is again not checked and keeps
  Alpaca's value, as above, until Addendum 2 (below).
- **First trading days.** RKT's and SN's first stored returns are on the session after their first
  trading day, whose close is their first. LNG listed long before its stored history starts. So only
  ROIV loses returns.

What changes:

- The build uses a joiner's history only if a successful check covered it from its first trading day
  to 2026-11-12. All four are covered.
- RKT 2025-03-20 is replaced, and ROIV's 161 returns before Roivant listed are left out.
- These days are in the weekly build's stock panel. Through it they reach two sector factors there:
  G:Health Care on ROIV's days, G:Financials on 2025-03-20.
- No published number changes. The reports use the research vintage and its corrected copies, which
  never hold the joiners, and the web bundle uses no stock data.

## Addendum 2: applied spin-offs, run of 2026-12-26

Addendum 2 ([rule note](alpaca_adjustment_check.md), at the end) was committed in `3be743d` before this
run. The run was on 2026-12-26 with the same keys and endpoints, over both spans above.

| | |
|---|---|
| Spans | 2026-11-13 to 2026-12-24, and the joiners' history to 2026-11-12, as above |
| Name-days checked | 19,954: the 19,953 above, plus IP 2026-12-07, which is now checked |
| Applied spin-offs valued from their listed terms | one: IP 2026-12-07, the spin-off of SMDS |
| Days not checked | none |
| Requests | 24: one more than above, for SMDS's close on the ex-date |
| **Flagged days** | **two: RKT 2025-03-20, as above, and IP 2026-12-07** |

- **IP 2026-12-07.** International Paper's spin-off of SMDS. Alpaca's return that day is 1 point or
  more from the return its listed terms give, so the day takes the listed-terms return.
- **The joiners' history** holds no listed spin-off.

What changes:

- IP 2026-12-07 is replaced in the weekly build's stock panel. Through it, the day reaches one sector
  factor there, G:Materials. A build before the run and one after it differ on that day only, in IP
  and G:Materials.
- No published number changes. The reports use the research vintage and its corrected copies, which
  end on 2026-11-12. The web bundle exported after the run is identical to the published one.

Later on 2026-12-26, the frozen panel's two replaced spin-off days, APTV 2026-04-01 and SKYD 2026-10-14,
were put through the same check under the spin-off rule's Amendment 2. Both were flagged and take the
listed-terms return ([spinoff_days.md](spinoff_days.md)). That run is recorded there, not here.
