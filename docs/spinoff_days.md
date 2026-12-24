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

## What is committed, and what stays local

The repository holds the date, ticker and reason of each replaced day (`hfd.spinoffs.DAYS` and the table
below). Alpaca's values stay in `data/raw/local/alpaca` and are never committed, like all Alpaca data.
The build replaces each listed day from that local file. Without the file, the day's return is set to
missing: the unadjusted value is never used again.

`scripts/find_spinoff_days.py` downloads the bars, applies the rule, asks the corporate-actions
endpoint for the reasons, writes the local values and prints the list.
