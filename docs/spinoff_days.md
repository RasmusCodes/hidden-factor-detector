# Spin-off days in the frozen Yahoo panel

The S&P 500 stock panel up to 2026-11-12 is statarb's Yahoo panel, copied once into
`data/raw/local/yahoo_frozen`. That panel books a spin-off day by the open-to-close return when Yahoo
encoded the spin-off as a split with an odd ratio. When Yahoo did not, the panel books the unadjusted
price drop as if it were a loss. The overlap test of 2026-12-24 showed three such days in 2026 alone
(SKYD 2026-10-14, APTV 2026-04-01 and CTVA 2026-10-01; `docs/alpaca_overlap_result_iex.md`).

This note fixes how such days are found and replaced over the whole overlap of Yahoo and Alpaca. It
was written on 2026-12-24, before the comparison over 2016-2025 was run, and its thresholds are not
changed after the numbers are seen. Rule id: `spinoff-days-v1`.

## Rule

- **Window:** return days 2016-01-04 to 2026-11-12. Alpaca has no history before 2016, so earlier
  days are not covered.
- **Names:** every stock of the frozen panel that a local series uses: the S&P 500 members of
  2026-11-12, the members in the research vintage's `gics.csv`, the current members, the AI_INFRA and
  POWER basket names and the 20-stock sample, restricted to names with Yahoo returns in the window.
  SPY, IWF and IWD are not included: their Yahoo series are Yahoo's adjusted closes, and ETFs pay
  ordinary distributions only.
- **Alpaca side:** the configured feed (`HFD_ALPACA_FEED`, IEX for a paper-only account), daily bars
  with `adjustment=split` and with `adjustment=all`, `asof=2026-11-12`, from 2015-12-31. A day has an
  Alpaca return only when it and the previous NYSE day both have a bar.
- **Distribution:** D = (1 + r_all) / (1 + r_split) - 1, the part of the previous close that Alpaca's
  adjustment says was paid out that day (a spin-off's value, a special or ordinary cash dividend).
- **Replaced day:** D ≥ 1% and |r_Yahoo - r_all| ≥ 1%. The Yahoo return is replaced by Alpaca's
  all-adjusted return r_all. 1% is twice the 50 bp tolerance within which 99.88% of the 2026 overlap
  test's ordinary days agreed, and above most ordinary quarterly dividends.
- **Not replaced:** a day with a gap of 1% or more but no distribution of 1% (a data error or an IEX
  close far from the official close, not a corporate action). The count of such days is reported.
- **Reason:** the corporate action that Alpaca's corporate-actions endpoint lists for the ticker within
  three days of the date (a spin-off with the new company's ticker, or a special cash dividend), else
  "distribution in Alpaca's adjustment". Yahoo's booking is noted as *unadjusted* when
  |r_Yahoo - r_split| ≤ 0.5%, *open-to-close* when |r_Yahoo - r_oc| ≤ 0.5% (r_oc = the session's
  close / open - 1), otherwise *other*.

## Amendment 1 (2026-12-24, written after the v1 list was seen)

The v1 screen flagged 37 days. Each was checked against the corporate actions Alpaca lists for the
ticker. On most of them the screen's premise fails: the premise is that a distribution in Alpaca's
adjustment is one that Yahoo missed.

- **19 days have no spin-off or special dividend listed.** The distribution exists only in Alpaca's
  adjustment, and Yahoo's return is the right one:
  - FRT 2020-12-31, FRT 2021-09-21 and XEL 2024-06-14: Alpaca lists the same ordinary dividend twice
    and applies it twice.
  - LMT 2021-03-09: a second dividend record, larger than the regular dividend of 2021-02-26. Yahoo has
    no dividend that day.
  - WTW 2021-12-30: the adjustment is far larger than the ordinary dividend listed that day.
  - DOC, 14 quarterly days from 2020-10-01 to 2024-01-02: the dividends of the earlier DOC (Physicians
    Realty Trust, merged into Healthpeak in March 2024) are applied to Healthpeak's history, which now
    carries the DOC ticker in both sources.
- **16 days have a listed spin-off or special dividend that Yahoo did not leave unadjusted.**
  - 15 are spin-offs that Yahoo encoded as odd-ratio splits. The panel books them by the
    open-to-close return (statarb's rule).
  - TDG's special dividend of 2025-09-02: Yahoo booked it correctly, while Alpaca lists it twice and
    doubles it.
  - For the spin-offs, Alpaca's adjustment often does not match its own listed share ratio times the
    new company's closing price. Replacing the open-to-close return by Alpaca's value would only swap
    one approximation for another. These days are left as they are (see "Open-to-close days" below).

**Amended rule.** A v1 day is replaced only when both of these hold:

- Alpaca lists a spin-off or a special cash dividend for the ticker within three days of the date.
- Yahoo booked the unadjusted price move: |r_Yahoo - r_split| ≤ 0.5%.

This is the defect this note set out to fix. The rest of v1 is unchanged.

**Check that nothing is missed.** The script also takes every spin-off and special cash dividend that
Alpaca lists for these names in the window: 94, of which 89 have Alpaca returns. Each is valued from
its listed terms: the parent's closes, and the new company's close on the ex-date times the share
ratio. Three were booked by Yahoo as the unadjusted move, with a distribution of 1% or more of the
previous close:

- APTV 2026-04-01: replaced.
- SKYD 2026-10-14: replaced.
- J 2025-05-16, a small second distribution of Amentum shares: not replaced, since its gap to Alpaca's
  return is below 1%.

## Amendment 2 (2026-12-26, written after the adjustment check's calibration)

Under v1 and Amendment 1, a replaced day takes Alpaca's all-adjusted return. Addendum 2 of the Alpaca
adjustment check ([alpaca_adjustment_check.md](alpaca_adjustment_check.md)) values an applied spin-off
from its listed terms instead: the listed-terms return `h = r_split + V / P`, where `V` is the new
company's close on the ex-date times the share ratio and `P` the parent's previous close. Its
calibration lists APTV 2026-04-01 and SKYD 2026-10-14 among the spin-offs whose Alpaca value is 1 point
or more from `h`. That check covers only Alpaca days after 2026-11-12, so these two days kept Alpaca's
value.

This amendment was written on 2026-12-26, after that calibration and before the two days were put
through the check. Both are expected to be flagged. The rule is the check's own, unchanged; nothing in
it is chosen for these two days.

**Amended rule.** Each replaced day is put through the adjustment check (`alpaca-adjustment-check-v1`
with Addendum 2) as an Alpaca day that holds Alpaca's all-adjusted return:

- The check uses the parent's split-adjusted and raw bars of the configured feed, with `asof` =
  2026-11-12 as in v1, and its corporate actions. The new company's raw close on the ex-date is read
  with `asof` = the ex-date.
- If the day is flagged as a spin-off adjustment off its listed terms (1 point or more), it takes `h`.
- If it is valued within 1 point, it keeps Alpaca's value.
- If it cannot be valued, the spin-off counts as not applied, or the check does not treat the day as a
  listed spin-off, it is set missing. Such a day's value cannot be confirmed, and the unadjusted Yahoo
  value is never used again.

The checked values stay local, next to Alpaca's values. A day whose checked entry was made from another
Alpaca value than the one stored now is set missing until it is checked again.
`scripts/value_spinoff_days.py` runs the check and prints each day's date, ticker, kind and handling.

## Result

Two days are replaced (`hfd.spinoffs.DAYS`):

| Date | Ticker | Reason |
|---|---|---|
| 2026-04-01 | APTV | spin-off of VGNT; Yahoo booked the unadjusted price drop |
| 2026-10-14 | SKYD | spin-off of SKYD-WS (warrants); Yahoo booked the unadjusted price drop |

**Amendment 2, run of 2026-12-26** (commit `3127d54` holds the amendment; IEX feed, 9 requests). Both days
were flagged, as expected: on each, Alpaca's return is 1 point or more from the return the listed terms
give. Both now carry the listed-terms return instead of Alpaca's value:

| Date | Ticker | Check | In the build |
|---|---|---|---|
| 2026-04-01 | APTV | spin-off adjustment off its listed terms; spin-off of VGNT | listed-terms return |
| 2026-10-14 | SKYD | spin-off adjustment off its listed terms; spin-off of SKYD-WS | listed-terms return |

In the build and in the research vintage's corrected copy, only these two panel values change, and
through them two sector factors on those days: Consumer Discretionary on 2026-04-01 and Communication
Services on 2026-10-14. What that changes in the published results is listed in
[REPORT.md](../reports/REPORT.md), "Corrections".

The frozen panel also books CTVA 2026-10-01 (spin-off of VYLR) unadjusted. No local series uses CTVA:
it left the index before 2026-11-12, so the day is not replaced.

## Coverage

- Alpaca's IEX history starts on 2020-07-27 for most names; a few names start earlier, the earliest on
  2017-11-15. DOW returned no bars for this request (it has bars for the shorter 2026 window of the
  overlap test), so DOW is not covered. In all, 780,052 name-days were compared.
- Before mid-2020 the comparison covers almost nothing. Among these names, Alpaca's corporate-actions
  list holds only two events before mid-2020. So the rule is effectively a 2020-07-27 to 2026-11-12
  rule.
- Yahoo's own records list 59 odd-ratio splits among these names from 2016-01-04 to 2026-11-12; these
  records are the cache that statarb's panel was built from. They are the spin-off days the panel
  books by the open-to-close return, 28 of them before 2020-07-27. Those are approximations, not
  unadjusted drops.
- In the covered period, every listed spin-off before 2026 is either one of those days, booked as a
  dividend, or J's small distribution above. Unadjusted spin-off days before mid-2020 are therefore
  unlikely, but the data at hand cannot rule them out.
- 1,465 days with a gap of 1% or more but no distribution of 1% are not replaced. They are IEX closes
  far from the official close, or data errors, not corporate actions.

## Open-to-close days (not changed)

statarb books a spin-off that Yahoo encoded as an odd-ratio split by the session's open-to-close
return. On the 26 such days since mid-2020 that can be valued from Alpaca's listed terms, the
open-to-close return is typically about a percentage point away from that value. Yahoo's own
split-adjusted return is closer. These days are a different approximation, not an unadjusted drop,
so this rule leaves them unchanged.

## What is committed, and what stays local

The repository holds the date, ticker and reason of each replaced day (`hfd.spinoffs.DAYS` and the table
above). Alpaca's values and the checked values stay in `data/raw/local/alpaca` and are never committed,
like all Alpaca data. The build replaces each listed day from the checked values (Amendment 2). Without
them, the day's return is set to missing: the unadjusted value is never used again.

`scripts/find_spinoff_days.py` downloads the bars, applies the v1 screen and Amendment 1, and asks the
corporate-actions endpoint for every name's actions. It checks each listed event against its terms,
writes Alpaca's values and prints the list. `scripts/value_spinoff_days.py` then puts each listed day
through the adjustment check (Amendment 2) and writes the checked values.
