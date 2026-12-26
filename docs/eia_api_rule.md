# EIA API match rule: when the API may replace the EIA-861M file

The electricity-demand series is US retail electricity sales, monthly, from EIA-861M. The refresh
downloaded it as the file `sales_revenue.xlsx` from www.eia.gov. Since the run of 2026-12-24 that
download is refused (HTTP 403; the last download that worked was on 2026-12-17, and it was unchanged
from the copy of 2026-12-10), so the series stays at 2026-09. EIA's API v2 (api.eia.gov) serves the same
survey data with a free key. This note fixes, before this project made any request to the API (written
2026-12-26, before a key existed), the test that decides whether the API replaces the file. The
thresholds are not changed after the numbers are seen. Rule id: `eia-api-match-v1`.

## Data compared

- **Window:** the months 2010-01 to 2026-09 (201 months), the whole span of the stored file.
- **File side:** the stored copy `data/raw/public/eia/sales_revenue.xlsx` (SHA-256 `ac60d38a...3ed6`,
  in full `ac60d38ab6d0ab28093b123e11a696f3f62ecb8d68d3adcba000f797ef6a3ed6`), read exactly as the
  build reads it (`hfd.sources.parse_eia_861m`): sheet Monthly-States, column TOTAL / Sales in
  megawatthours (MWh), summed over the 50 states and DC. A month counts only when all 51 report.
- **Data status:** the file's Data Status column marks 2010-01 to 2025-12 as Final (192 months) and
  2026-01 to 2026-09 as Preliminary (9 months). The test uses these marks as they stand in the stored
  file.
- **API side:** route `electricity/retail-sales`, `frequency=monthly`, `data[0]=sales`, sector `ALL`
  (all sectors), the 50 states and DC as `stateid` facets, plus the US row (for information only, see
  below), from `start=2010-01`. It is requested in 5-year blocks of at most 3,120 rows, under EIA's cap
  of 5,000 rows per request, and sorted by month and state. A block that reports more rows than it
  returned is an error, not a partial answer.
- **Units:** the API gives sales in million kilowatt hours; 1 million kWh = 1,000 MWh, so the API
  values are multiplied by 1,000. Every row must carry the units `million kilowatt hours`.
  *Clarified on 2026-12-27, still before any request to the API:* the label is compared without case,
  spaces, hyphens or underscores. Other names of the same unit also count (`million kWh`,
  `gigawatt hours`, `GWh`), so a change of spelling cannot fail M1. Any other unit fails it.
- **API series:** the sum over the 51 state rows in each month, in MWh. A month counts only when all
  51 have a number. This is the file side's definition, so the test compares like with like.
- **Difference:** for each month, the relative difference API / file - 1.

The API's own US row is downloaded too. Its largest relative difference from the 51-state sum is
reported for information. It is not a criterion, and the series uses the state sum.

## Criteria (all three must hold)

- **M1, coverage and units:** every month from 2010-01 to 2026-09 has all 51 state rows with a
  numeric sales value, and every row is in million kilowatt hours (as clarified above).
- **M2, final months:** in each of the 192 months marked Final (2010-01 to 2025-12),
  |API / file - 1| ≤ 0.1%.
- **M3, preliminary months:** in each of the 9 months marked Preliminary (2026-01 to 2026-09),
  |API / file - 1| ≤ 2%.

## Why these tolerances

- **Rounding:** the units differ by a factor of 1,000, and the API may round. Even if every state were
  rounded to a whole million kWh, the US total would move by at most 25,500 MWh, under 0.01% of a
  month's sales (roughly 300 to 420 million MWh). M2's 0.1% leaves a wide margin for rounding.
- **Final months:** these should not move. 0.1% is still tight enough to catch a different series:
  - Puerto Rico and the territories are about 0.4% of US sales;
  - the transportation sector is about 0.2%;
  - any other sector is 25% to 40%;
  - a units error is a factor of 1,000.
  Over 192 final months, none of these could hide.
- **Preliminary months:** EIA revises recent months as more utilities report. The stored file is from
  2026-12-10, and EIA published newer estimates after it, so these months are expected to differ. 2%
  allows for that without letting a different series through, because each kind of difference above
  would also show in the final months, where M2 allows 0.1%. The difference in each preliminary month
  is listed in the result.

## What happens on a pass

From then on, whenever a key is present, the refresh downloads the series from the API instead of the
file. Every week it downloads all months from 2010-01. The build uses the API copy for every month,
including the revised preliminary months and any month after 2026-09.

Each download is checked before it replaces the stored copy: the units, all 51 states in every month,
and numeric values. A failed or rejected download keeps the previous copy and is logged. If the key is
later missing, the stored API copy stays in use and the log says that it was not refreshed.

## What happens on a fail

The refresh keeps the file source. While www.eia.gov refuses the download, the series stays at
2026-09; if the file download works again, the refresh uses it as before. The result is kept and
reported: each criterion with its numbers, and every month outside its band. The thresholds are not
changed after the numbers are seen. Any change of rule is a dated amendment, written before the API is
used for this series.

## Running it

- **Script:** `python -u scripts/eia_api_match_test.py` runs the test once. It downloads the API rows,
  saves them, and writes the result to `data/raw/public/eia/api_match_result.json` (local, like all of
  `data/`).
- **Once only:** while a result exists, the script reports it and downloads nothing.
- **Exit codes:**

  | Code | Meaning |
  |---|---|
  | 0 | pass |
  | 1 | fail |
  | 2 | download or parse error (no result written, so it can be run again) |
  | 3 | no key |

## Weekly retry (added 2026-12-27, before the second attempt)

The first attempt, run by hand on 2026-12-27 (local time; 22:21 UTC on 2026-12-26), got nothing to
compare. api.eia.gov refused its first request with HTTP 403, so the script stopped with exit code 2
and wrote no result. From the next run
on, the weekly refresh runs the test itself until it has a result. This changes when the test runs,
not what it tests: the data compared, the criteria and the tolerances above stay as they are.

- **When:** in each refresh that downloads, before the other downloads, while no result exists and a
  key is set. Without a key there is no attempt, and the log says so.
- **One attempt per run:** each request of an attempt is sent once, with no retries inside the run.
  The first refusal or error ends the attempt. An attempt makes at most four requests, at least a
  second apart. A run of the script by hand makes the same single attempt.
- **Outcomes:**

  | Exit code | Outcome | What the refresh does |
  |---|---|---|
  | 2 | no result: the requests were refused, or the download or its parsing failed | Keeps the file source: the file download runs as before, and a failed download keeps the previous copy. Logs the attempt, writes no result, and tries again in the next week's run. |
  | 0 | pass | Switches to the API in the same run. The rows the attempt downloaded become the stored API copy, the file is not downloaded, and that run's build uses the API copy. |
  | 1 | fail | Records the result and keeps the file source. The test is never run again (see "What happens on a fail"). |

- **Record:** each attempt is added to `data/raw/public/eia/api_match_attempts.json` (local, like all
  of `data/`) with its time (UTC), how it ran (weekly refresh or by hand), its outcome and exit code,
  the number of requests, and a short reason. The reason never holds the key or a URL. The refresh
  log has one line per attempt, the fetch log keeps the last attempt (`eia_api_match`), and the
  build's manifest lists them all (`electricity_source.match_attempts`).

## Key and requests

- **Variable:** the key is `EIA_API_KEY`. It is looked up in the process environment first, then in
  the user environment in the registry (for a process started before it was set), then in a keys
  file: the one named by the git-ignored `eia_key_path.txt`, else the one named by the git-ignored
  `alpaca_keys_path.txt`. Only that one name is read from the file, when the code runs. (The
  `eia_key_path.txt` setting was added on 2026-12-27, before any request, when the key arrived in a
  file of its own.)
- **Where the key goes:** EIA's API takes the key only as the `api_key` query parameter, so the key
  goes only into the URLs of requests to api.eia.gov.
- **Never stored or shown:** URLs and error messages are scrubbed of the key before anything is logged.
  The fetch log names only the route. The stored copy keeps only month, state, sector, sales and units,
  and nothing else from the response is written. The key is never printed, logged, written or
  committed.
- **Rate:** EIA asks API users to stay under about 9,000 requests an hour and 5 a second. A run makes
  about four requests, at least one second apart. It backs off on HTTP 429 and server errors, following
  Retry-After when given. Requests carry the generic User-Agent of `hfd.sources`.
