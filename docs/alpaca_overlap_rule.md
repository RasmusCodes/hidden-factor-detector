# Alpaca overlap rule: when Alpaca may continue the frozen Yahoo prices

The S&P 500 stock panel and the SPY, IWF and IWD series come from Yahoo and stop on 2026-11-12: Yahoo's
robots.txt disallows scripts, so they cannot be refreshed. Alpaca Market Data (Basic plan, free with a
paper account, consolidated SIP feed) is the candidate to continue them. This note fixes, before any
Alpaca data was downloaded (written 2026-12-16, before an Alpaca key existed), the test that decides
whether Alpaca continues the series and how the two sources are joined. The thresholds are not
changed after the numbers are seen. Rule id: `alpaca-overlap-v1`.

## Data compared

- **Window:** return days 2026-01-02 to 2026-11-12 (about 218 NYSE days).
- **Yahoo side:** the frozen series exactly as the build uses them. Stocks: statarb's `panel_tr.parquet`,
  simple total returns, (close + dividend) / previous close - 1 on split-adjusted closes, with spin-off
  days replaced by the open-to-close return. SPY, IWF, IWD: contagion-lab's `returns.parquet`, log
  returns of Yahoo's adjusted close.
- **Alpaca side:** daily bars (`timeframe=1Day`, `feed=sip`) from 2025-12-01, downloaded three times:
  `adjustment=raw`, `adjustment=split` and `adjustment=all`, with `asof=2026-11-12` (the tickers as the
  frozen panel names them). BRK-B and BF-B are queried as BRK.B and BF.B. The Alpaca return is
  close / previous close - 1 from the `adjustment=all` bars, between consecutive NYSE trading days; for
  SPY, IWF and IWD it is converted to a log return, log(1 + r), to match the frozen definition.
- **Universe:** every frozen-panel name the build uses (the S&P 500 members of 2026-11-12, the AI_INFRA
  and POWER basket names and the 20-stock local sample) plus SPY, IWF and IWD, restricted to names
  with at least one Yahoo return in the window.
- **Compared days:** a day counts for a name only when both sources have a return on that day and on
  the previous NYSE day, so no return spans a gap. The difference is d = Alpaca return - Yahoo return.
  1 bp = 0.01%.

## How split, dividend and spin-off days are treated

Days are classified from Alpaca's three downloads; the Yahoo side is not used to classify.

| Class | Definition | Treatment |
|---|---|---|
| Split day | the split-adjusted return differs from the raw return by more than 1 bp | tested on its own (S4) |
| Large distribution | the all-adjusted return differs from the split-adjusted return by more than 5% (spin-offs, special dividends); FDX 2026-06-01, HON 2026-06-29 and CTVA 2026-10-01 count as large in any case | excluded from every test; listed with both returns |
| Small distribution | that difference is above 1 bp and at most 5% (ordinary dividends) | pooled test P5 and the per-name sum S5 |
| Ordinary day | every other day | per-name tests S1-S3, pooled test P4 |

The three named days are the 2026 spin-offs (FedEx Freight, Honeywell, Corteva). The frozen Yahoo series
books them as open-to-close returns, which Alpaca's close-to-close adjusted return cannot match.

## Tests per name

A name is tested when it has at least 100 compared ordinary days. Names with fewer (for example listings
from mid-2026) are listed as too short and are not counted in P2.

- **S1:** median |d| on ordinary days ≤ 1.0 bp.
- **S2:** at least 98% of ordinary days with |d| ≤ 10 bp.
- **S3:** correlation of the two return series on ordinary days ≥ 0.999.
- **S4:** |d| ≤ 10 bp on every split day.
- **S5:** |sum of d| over ordinary and small-distribution days ≤ 50 bp (catches a dividend that one
  source books and the other does not).

## What fails the switch

Alpaca replaces the frozen series only if all five conditions hold:

- **P1 coverage:** Alpaca returns bars in the window for at least 99% of the universe.
- **P2:** at least 98% of the tested stocks pass S1-S5.
- **P3:** SPY, IWF and IWD are each tested and each pass S1-S5.
- **P4:** pooled over every name's ordinary days, median |d| ≤ 0.5 bp and at least 99% of days with
  |d| ≤ 10 bp.
- **P5:** pooled over small-distribution days, median |d| ≤ 5 bp and at least 95% of days with
  |d| ≤ 25 bp.

If any condition fails, the series stay frozen at 2026-11-12, the build manifest says that the overlap test
failed and which condition, and the numbers are reported.

## Joining the two sources (only if the switch passes)

- Every name switches, including the stocks that fail individually (there is no other allowed source);
  those are listed in the result with the test they failed.
- Each series is Yahoo through 2026-11-12 and Alpaca from 2026-11-13. Days through 2026-11-12 are never
  replaced for a name that has Yahoo data.
- Names without Yahoo data (the index joiners since the cache: SN and RKT, and LNG and ROIV from
  2026-12-21) take Alpaca's history: from 2016-01-04 if B1 holds, otherwise from 2026-01-02, the
  window tested here.
- **B1 (back-history check, run with the test):** for the tested stocks, the annualised total return
  from 2016-01-04 to 2025-12-31 is computed from Alpaca (`adjustment=all`) and from Yahoo on the same
  compared days. B1 holds if the median absolute difference across stocks is at most 0.25 percentage
  points a year.
- The stored Alpaca return is the one tested here: `adjustment=all`, close to close. Each weekly refresh
  downloads the last 10 NYSE days again, replaces them and records the largest change per name.

`scripts/alpaca_overlap_test.py` runs the test once and saves the result, with the rule id, to
`data/raw/local/alpaca/overlap_result.json`. The build joins the sources only when that file says the
test passed under rule `alpaca-overlap-v1`.
