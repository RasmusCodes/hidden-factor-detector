# Alpaca adjustment check

After 2026-11-12, the S&P 500 stock panel and SPY, IWF and IWD continue with Alpaca's daily returns
(`docs/alpaca_overlap_rule.md`). Those returns come from bars with `adjustment=all`, which carry each
dividend and spin-off as a step in the price history. The 2016-2026 comparison with the frozen Yahoo
panel (`docs/spinoff_days.md`, Amendment 1) found days where that step is wrong:

- the same dividend counted twice: FRT 2020-12-31 and 2021-09-21, XEL 2024-06-14, and TDG's special
  dividend of 2025-09-02;
- another security's dividends applied after a ticker changed hands: DOC, 14 quarterly days from
  2020-10-01 to 2024-01-02;
- an adjustment far larger than the listed dividend: WTW 2021-12-30;
- a spurious second dividend record: LMT 2021-03-09;
- a listed spin-off left out: PFE 2020-11-17.

This note fixes a weekly check for such days among the Alpaca days after 2026-11-12, and what the
build does with a flagged day. It was written on 2026-12-26, before the check was run on any Alpaca
data after 2026-11-12, and its thresholds are not changed after that data is seen. The tolerances were
set on Alpaca data up to 2026-11-12 only ("Calibration" below). Rule id:
`alpaca-adjustment-check-v1`. Code: `hfd.adjcheck`. Addendum 1 (2026-12-26, at the end) extends the
check to the joiners' history before 2026-11-13.

## What is checked

- **Days and names:** every name in the Alpaca store (`data/raw/local/alpaca/returns_<feed>.parquet`)
  on every NYSE day from 2026-11-13 to the last stored day; SPY, IWF and IWD included. Each weekly run
  checks the whole span again, so a record listed late still counts.
- **Alpaca's distribution:** `D = (1 + r_all) / (1 + r_split) - 1`. `r_all` is the stored return;
  `r_split` is the return of the same name and day from `adjustment=split` bars, downloaded at the
  check with `asof` = the check date. A day needs both.
- **The listed distribution:** `E = C / (P - C)`. `C` is the cash per share of the day's listed cash
  dividends after the cleaning below; `P` is the previous session's raw close (`adjustment=raw`, carried
  over at most five missing days, as in the store). This is the dividend factor Alpaca applies: on the
  9,416 days of 2020-2026 with a single listed dividend, `D` and `E` differed by 0.003 percentage points
  at the median and 0.07 points at the 99th percentile (with `C / P` instead: 0.004 and 0.13). An
  ex-date on a closed day counts on the next session.
- **Records:** the corporate-actions endpoint, all types, for every checked name and for the old symbol
  of every rename into one. The endpoint's `start` and `end` filter on the process date, not the
  ex-date. For a dividend, the process date is about the payment date: 18 days after the ex-date at the
  median in 2020-2026, and at most 68. So records are asked for with process dates from 430 days before
  the first checked day (renames, and the regular-payer test below) to 120 days after the last one.

### Cleaning the dividend records

1. A ticker's records are the ones listed under it, plus those listed under the old symbol of a rename
   into it (from a different symbol) with an ex-date before the rename. The ticker's price history
   continues the old symbol's. Old-symbol records count whatever their CUSIP: WestRock's dividends
   listed under WRK carry WestRock's CUSIP, not the one in Alpaca's WRK-to-SW rename record.
2. **Another security's dividend:** a record listed under the ticker with an ex-date before such a
   rename is dropped when its CUSIP is none of the renamed security's. Those CUSIPs are the rename's
   two, the CUSIPs of the old symbol's records before the rename and of the ticker's records after it,
   and the two CUSIPs of a same-ticker CUSIP change whose old CUSIP was that of the ticker's latest
   record before it. That last condition keeps Carnival's own 2026 dividend under CCL. It also ignores
   a 2026 record that names the earlier DOC's CUSIP although DOC had carried Healthpeak's since 2024.
3. **Duplicates:** records with the same ex-date and rate count once when their CUSIPs differ. FRT and
   BG list one dividend under an old and a new CUSIP. They also count once when they agree in CUSIP and
   special flag: XEL lists one dividend twice, with two process dates.
4. **A special dividend listed again as ordinary:** a special and an ordinary record with the same
   ex-date, rate and CUSIP count once, as the special one. The exception is a regular payer, a ticker
   with another ordinary dividend in the 400 days before. TDG pays no ordinary dividend, and its
   special dividend of 2025-09-02 is listed both ways. Ford's regular and supplemental dividends of
   2025-02-18 had the same size and both count.

## Flags

A day is flagged when `|D - E|` is at least **0.25 percentage points**, or when a listed spin-off of
the name shows no adjustment (`|D|` under **0.1%**).

| Kind | Condition | In the build |
|---|---|---|
| adjustment larger than the listed dividends | `D - E` ≥ 0.25 points, `E` above 0 | replaced by `(1 + r_split)(1 + E) - 1` |
| adjustment with no dividend listed | `|D|` ≥ 0.25 points, `E` = 0 | replaced by `r_split` |
| adjustment smaller than the listed dividends | `E - D` ≥ 0.25 points | replaced by `(1 + r_split)(1 + E) - 1` |
| listed spin-off not applied | a spin-off listed for the day, `|D|` under 0.1% | set missing |

- One of the first three kinds on a day with a listed split, reverse split or stock dividend is set
  missing instead: nothing tells which of the two adjusted series has the split right.
- The replacement uses Alpaca's own split-adjusted bars and listed records. The value keeps the feed's
  provenance.
- A flagged spin-off day is set missing, not replaced. Its value would need the new company's price,
  which the check does not download.
- A flag's reason names the dropped records of that day, if any. For example: same dividend listed
  under two CUSIPs; same dividend listed twice; special dividend listed again as ordinary; another
  security's dividend.

**Not checked, value kept** (counted in the log):

- a day with a listed spin-off and an adjustment of 0.1% or more, whose size is not checked;
- a listed split and a listed dividend on the same day: `C` may be in pre- or post-split units;
- a dividend day without a previous raw close;
- a day without a split-adjusted return.

## What the build does

- Alpaca days after 2026-11-12 are used only through the last day that the latest successful check of
  the configured feed covered (`checked_through`). Until a check has run, none are used. Days after
  `checked_through` are held back until a later check covers them.
- On the days used, each flagged day takes its replacement value or is set missing, as in the table.
  For SPY, IWF and IWD the replaced simple return is converted to a log return like every Alpaca ETF
  value.
- The store itself is never changed. The build applies the flags of the latest successful check, so
  a day whose flag clears in a later check goes back to the stored value.
- A failed or skipped check leaves the previous successful one in use (its flags and its
  `checked_through`).
- The joiners' Alpaca history before 2026-11-13 (spliced from 2016-01-04) and the frozen Yahoo values
  are not touched.

## What the weekly log and the manifest record

- **Weekly log:** `data/raw/local/alpaca/fetch_log.json`, key `alpaca_adjustment_check`. It records:
  - the rule id, the run time and the status (checked, skipped or failed), with the reason or the
    error, keys removed;
  - the feed, the window and `checked_through`;
  - the number of names, name-days, dividend days, requests and records;
  - the dropped records by reason, and the days not checked by category;
  - the flags: the number by kind, how many were replaced and how many set missing;
  - one line per flagged day (date, ticker, kind, reason, handling), plus the lines new since the
    previous run and those that cleared;
  - `last_success`: the rule id, feed, run time, window, `checked_through` and number of flags of the
    latest successful check. The build reads this.
- **Flags file:** `data/raw/local/alpaca/adjustment_flags_<feed>.parquet` holds every flagged day with
  D, E, `r_all`, `r_split`, the value used and the handling. It holds Alpaca values, so it stays local.
- **Manifest:** `data/processed/manifest.json`, under `alpaca` / `adjustment_check`. It records:
  - the rule id and status: applied, not run, or nothing stored;
  - the check's run time, window and `checked_through`;
  - the number of flags, replaced days and days set missing;
  - the number of Alpaca days held back;
  - one line per flagged day (date, ticker, kind, reason, handling).

  It holds no Alpaca value. When no check has run, `alpaca` / `reason` adds that Alpaca days after
  2026-11-12 are held back.
- The log and the manifest never contain a key, and the public repository never holds an Alpaca or
  Yahoo value. A result note lists flagged days by date, ticker, kind and reason only.

## When it runs

- Step 3 of `scripts/refresh_data.py`, right after the Alpaca download. The weekly Windows task "hfd
  data refresh" runs it unattended (`scripts/run_refresh.ps1`).
- It runs under the same conditions as the download: a valid `HFD_ALPACA_FEED`, both keys set, and the
  overlap test passed for that feed. The keys are found the same way, including the keys file named in
  `alpaca_keys_path.txt`.
- It uses only the free plan's endpoints with the existing keys: bars with `adjustment=split` and
  `adjustment=raw`, and corporate actions. That comes to about two bar requests and one actions request
  per 100 names, plus extra pages.
- `--offline` skips it, and the build uses the previous check.
- The offline tests (`tests/test_adjcheck.py`) mock every request and need no keys.

## Calibration (Alpaca data up to 2026-11-12 only)

The check was run over the Alpaca IEX history the spin-off comparison had downloaded: 2020-07-28 to
2026-11-12, 502 stocks plus SPY, IWF and IWD, asof 2026-11-12. It used raw bars and corporate actions
for the same names over that span.

- **Late records:** one more query, for records with later process dates, kept only records with
  ex-dates up to 2026-11-12: 75 dividends with ex-dates 2026-10-01 to 2026-11-12, processed
  2026-11-13 to 2026-12-17. Without them, 56 real dividends of October and November 2026 were flagged
  as having no dividend listed. Hence the 120-day look-ahead.
- **Scale:** 785,272 name-days and 9,715 dividend days were checked. 24 adjusted spin-off days were
  not checked.
- **Result: 105 flags.** Yahoo's return in the frozen panel was compared with each flagged day:
  - **13 adjustments larger than the listed dividends:** FRT on five days (2020-12-31, 2021-03-15,
    2021-06-21, 2021-09-21, 2021-12-31), BG twice, LIN, STX and TPL (each one dividend under two
    CUSIPs), XEL (listed twice), TDG (special listed again as ordinary) and WTW. On all 13 the
    replacement is closer to Yahoo than Alpaca's value.
  - **87 adjustments with no dividend listed:** BNY 67, DOC 14 and COR 6, all another security's
    dividends.
    - BNY: a New York municipal fund's monthly dividends, listed under BNY before BK became BNY in May
      2026.
    - COR: CoreSite Realty's dividends, listed under COR before ABC became COR.
    - The replacement is closer to Yahoo on 80 (BNY 66, DOC 14) and as close on one BNY day.
    - On COR's six days Yahoo matches Alpaca. The frozen Yahoo panel carries the same CoreSite
      dividends on Cencora's history.
  - **5 listed spin-offs not applied:** PFE 2020-11-17, IP 2021-10-01, O 2021-11-15, ZBH 2022-03-01
    and BDX 2022-04-01. On each, Yahoo's return is about two points or more from Alpaca's unadjusted
    one.
  - **No smaller adjustments:** no adjustment smaller than the listed dividends in six years.
- **The 21 target days** of the 2016-2026 comparison: 20 are flagged. LMT 2021-03-09 is not (see
  "Limits").
- **Tolerance:**
  - At 0.10 points there are 116 flags. The 11 extra are three doubled dividends worth under 0.15
    points (APA twice, MRVL) and eight days of 0.10 to 0.22 points with no dividend listed, six of them
    in the long split-adjusted histories of NVDA and IBKR.
  - At 0.15 and 0.20 points there are 106 flags, and at 0.25 there are 105.
  - At 0.50 points only 45 remain: most of BNY's days are between 0.3 and 0.6 points.
  - 0.25 points sits above that noise and below the errors found.

## Limits

- **A spurious record that Alpaca applies as listed passes,** because `D = E`. LMT 2021-03-09 is an
  ordinary $5.00 record 11 days after the regular dividend. CME's, PGR's and WY's real annual or
  variable dividends look the same in the records.
- **Spin-offs that Alpaca neither lists nor applies pass:** MRK 2021-06-03 and IBM 2021-11-04 in the
  comparison, where `D = E = 0`.
- **The size of an applied spin-off adjustment is not checked.**
- **A ticker that changed hands passes** when Alpaca lists no rename for it.
- **Errors under 0.25 points pass,** for example a doubled dividend of a stock that yields under 0.25%
  a quarter.
- **Days with both a listed split and a listed dividend are not checked.**
- **Listed records are trusted over the applied adjustment.** A wrong rate in a record moves `E`, and
  the replacement carries it. In the calibration, the replacement was never further from Yahoo, except
  on COR's days where Yahoo shares the error.
- **The window is 2026-11-13 onward.** The joiners' Alpaca history before that (LNG, RKT, ROIV and SN,
  spliced from 2016-01-04) is not checked, and neither was it in the calibration.
- **`P` is IEX's last trade, not the official close.** The calibration shows the effect is negligible.
- **A refresh re-downloads only the last 10 sessions.** If Alpaca later corrects an older day, the store
  keeps the old value. The check keeps flagging and replacing it as long as the records disagree with
  it.

The first run, on 2026-11-13 through the latest stored day, is recorded in
`docs/alpaca_adjustment_check_result_iex.md`.

## Addendum 1 (2026-12-26): the joiners' history before 2026-11-13

This addendum was written on 2026-12-26, after the first run and before the check was run on any of
this history. Of that history, only the stored dates were looked at, to find the first trading days
below; no return was. The calibration did not cover it (see "Limits").

**Why.** LNG, RKT, ROIV and SN have no Yahoo data: they joined the S&P 500 after 2026-11-12. The splice
takes their history from Alpaca from 2016-01-04 (`docs/alpaca_overlap_rule.md`, B1). On the IEX feed
that history starts in mid-2020 at the earliest. Until now, the check covered only their days after
2026-11-12. Two kinds of error can sit in this history:

- the adjustment errors this note is about;
- bars from before the current company listed, which belong to an earlier holder of the ticker or to a
  company it merged with.

**First trading days.** A joiner's history counts from the first session after the current company's
first trading day under its ticker. Bars before that day are left out of the build; the store keeps
them. The recorded days are in `hfd.alpaca.LISTED`:

| Ticker | Company | First trading day | Source |
|---|---|---|---|
| LNG | Cheniere Energy | before 2016 | traded as LNG throughout |
| RKT | Rocket Companies | 2020-08-06 | its IPO on the NYSE ([Fortune](https://fortune.com/2020/08/06/rocket-companies-ipo-rkt-stock-shares-quicken-loans-rocket-mortgage-dan-gilbert-initial-public-offering-ticker-stock-market/)); RockTenn's RKT ended in 2015 |
| ROIV | Roivant Sciences | 2021-10-01 | Nasdaq, after its merger with Montes Archimedes Acquisition Corp closed on 2021-09-30 ([Roivant's 10-K](https://www.sec.gov/Archives/edgar/data/1635088/000119312522183362/d307489d10k.htm)) |
| SN | SharkNinja | 2023-07-31 | NYSE, on its separation from JS Global ([announcement](https://www.businesswire.com/news/home/20230731843517/en/SharkNinja-Becomes-Independent-Publicly-Traded-Company-and-Begins-Trading-on-New-York-Stock-Exchange)); Sanchez Energy's SN ended in 2019 |

A joiner without a recorded day keeps its days after 2026-11-12. Its history before 2026-11-13 is held
back until a day is recorded, and the log and the manifest name it.

**Scope.** The check also covers each joiner's history before 2026-11-13: every stored day after its
first trading day, through 2026-11-12. It uses the same returns, records, cleaning, tolerance and flags
as above. The joiners' history is a second span with its own requests. Its records are asked for with
process dates from 430 days before its first day to 120 days after its last day, for the joiners and
the old symbols of renames into them. Every weekly run checks this history again, together with the
days after 2026-11-12.

**In the build.** A joiner's history before 2026-11-13 is used only when the latest successful check
covered it from its first day to its last. Otherwise it is held back, as unchecked days after
2026-11-12 are. Flagged days take the handling in the table above.

**Log and manifest.** Dates, tickers and counts only:

- The log entry adds the joiners' window and each joiner's first and last checked day. `last_success`
  keeps them.
- Under `alpaca` / `listing`, the manifest gives each joiner's first trading day and the number of
  stored returns left out before it. It also names any joiner held back for want of a recorded day.
- Under `alpaca` / `adjustment_check`, the manifest adds the joiners covered and the number of joiner
  returns held back.

**Limits.** Nothing before Alpaca's IEX history (mid-2020) is spliced or checked. The limits above apply
to this history too.
