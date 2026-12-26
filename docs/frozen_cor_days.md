# COR in the frozen Yahoo panel: CoreSite Realty's dividends on Cencora's history

This note was written on 2026-12-26, after the calibration of the adjustment check found six of these
days ([alpaca_adjustment_check.md](alpaca_adjustment_check.md), "Calibration") and after Yahoo's own
dividend records showed six more. It was committed before the correction was applied. Rule id:
`frozen-cor-dividends-v1`. Code: `hfd.frozenfix`.

## What is wrong

COR is Cencora, which was AmerisourceBergen (ABC) until 2023. Before that, COR was the ticker of
CoreSite Realty, which American Tower acquired in December 2021.

The frozen panel is statarb's Yahoo panel. It books a day as (close + dividend) / previous close - 1,
with the dividends from Yahoo's records for the ticker. From 2019 to 2021, Yahoo's records for COR hold
two quarterly series:

- Cencora's own dividends, in February, May, August and November;
- CoreSite's, near the end of each quarter, from 2019-03-28 to 2021-12-01.

So on 12 days the panel adds a CoreSite dividend of about 1% to 1.5% of the previous close to
Cencora's return:

2019-03-28, 2019-06-27, 2019-09-27, 2019-12-30, 2020-03-30, 2020-06-29, 2020-09-29, 2020-12-30,
2021-03-30, 2021-06-29, 2021-09-29 and 2021-12-01.

The calibration found the last six, the ones inside Alpaca's IEX history. Alpaca lists these dividends
under COR with CoreSite's CUSIP and applies them too, and on each of the six days the frozen panel
matches Alpaca's adjusted return. The first six are before Alpaca's history starts and show only in
Yahoo's records.

## Correction

On each of the 12 days the panel takes Cencora's own return under the panel's definition: (close +
Cencora's dividends that day) / previous close - 1. Cencora paid no dividend on any of these days, so
this is the close-to-close price return. It is the check's own handling of an adjustment with no
dividend listed (the price return, with `E` = 0), with the panel's closes instead of Alpaca's.

- **Closes.** The closes are Yahoo's, from the cache the panel was built from (statarb's, read locally;
  nothing is downloaded). The corrected days keep the panel's basis, the official close.
- **Checks before writing.** `scripts/fix_frozen_cor.py` reads the cache and stops unless all of these
  hold:
  - on each of the 12 days, the cache lists exactly one dividend;
  - on each of them, the panel's value equals (close + that dividend) / previous close - 1;
  - from 2019 to 2021, the 12 days fall in March, June, September or December, and every other
    dividend falls in Cencora's months.
- **Values stay local.** The script writes the 12 values to `data/raw/local/frozen_fixes/`. They are
  never committed. The build and the corrected copy of the research vintage replace the 12 days from
  that file. Without it, the 12 days are set missing; the old values are never used again.
- **Where it applies.**
  - `scripts/correct_vintage.py` writes a new corrected copy of the research vintage,
    `research-2026-11-28-corrected-2026-12-26`. It holds the corrections of 2026-12-24 plus these 12
    days, with the GICS sector factors recomputed. C1 is rerun on it.
  - The weekly build applies the same 12 days.
  - The copy of 2026-12-24 is left as it was.
- **Cross-check, not used.** On the six days inside Alpaca's history, the corrected value is compared
  with Alpaca's split-adjusted return. The result gives the largest gap.

## Limits

- Only COR is corrected. Before mid-2020 Yahoo's records cannot be checked against Alpaca, so the same
  kind of error in another ticker before then would not have been found by the calibration.
- The correction trusts Yahoo's closes on these days, as on every other day of the panel.

## Result, 2026-12-26

- **Script.** `scripts/fix_frozen_cor.py` ran on 2026-12-26 after this note was committed (`2959481`).
  Every check passed, and it wrote the 12 values.
- **Cross-check.** On the six days inside Alpaca's history, the corrected value and Alpaca's
  split-adjusted return differ by at most 0.18 percentage points. That is inside the overlap test's
  50 bp tolerance for ordinary days.
- **Applied.** The build of 2026-12-26 and the copy `research-2026-11-28-corrected-2026-12-26` replace
  all 12 days and set none missing. G:Health Care changes on those days, and no other factor does: no
  theme basket holds COR.
- **Reruns.** C1's verdict is unchanged, and so is every number shown in its report and in
  `reports/REPORT.md` at the precision shown. The web bundle changes from its fourth decimal on:
  `reports/REPORT.md`, "Corrections", lists each value. The
  public-proxy tests give the same values. The overlap test's back-history check B1 stays at 0.018 pp.
  Alpaca's dividend-adjusted series carries the same CoreSite dividends (above), so the fix widens
  COR's own B1 difference, but it does not move the median.
