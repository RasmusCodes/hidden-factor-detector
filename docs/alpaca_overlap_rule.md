# Alpaca overlap rule: when Alpaca may continue the frozen Yahoo prices

The S&P 500 stock panel and the SPY, IWF and IWD series come from Yahoo and stop on 2026-11-12: Yahoo's
robots.txt disallows scripts, so they cannot be refreshed. Alpaca Market Data (Basic plan, free with a
paper account, consolidated SIP feed) is the candidate to continue them. This note fixes, before any
Alpaca data was downloaded (written 2026-12-16, before an Alpaca key existed), the test that decides
whether Alpaca continues the series and how the two sources are joined. The thresholds are not
changed after the numbers are seen. Rule id: `alpaca-overlap-v1`.

**Amended on 2026-12-16, before any Alpaca data was downloaded** ([Amendment 1](#amendment-1-2026-12-16-the-iex-feed)
at the end): a paper-only Alpaca account is entitled to IEX data only, so the feed is a setting. With
the SIP feed (a full account) everything below holds unchanged; with the IEX feed the thresholds of
Amendment 1 apply.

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

## Amendment 1 (2026-12-16): the IEX feed

**Why the rule changed.** The rule above assumed that the Basic plan's SIP feed comes with a paper
account. Alpaca's Paper Trading page (docs.alpaca.markets/us/docs/paper-trading, read 2026-12-16)
says that a paper-only account holder is "only entitled to receive and make use of IEX market data";
the Basic plan's historical SIP data comes with a full (brokerage, identity-verified) account. This was
found before any Alpaca data was downloaded: no Alpaca key existed and nothing had been requested. The
SIP rule is kept unchanged for the full-account case; this amendment adds the rule for the IEX feed.
No number in it was chosen after seeing Alpaca data.

**The feed is a setting.** `HFD_ALPACA_FEED` is `iex` (the default, for a paper-only account) or
`sip` (a full account). Any other value stops the Alpaca step: the feed never falls back to the other
one. Every request names the feed. The test result and the stored returns are kept per feed
(`overlap_result_<feed>.json` and `returns_<feed>.parquet` in `data/raw/local/alpaca`; they replace
`overlap_result.json` above), and the build joins Alpaca data only with a passed result of the
configured feed under that feed's rule id, so data of one feed is never used under the other's result.
The feed is recorded in the result, the fetch log and the build manifest (the source notes read
"Alpaca IEX feed" or "Alpaca SIP feed").

| Feed | Account | Rule id | Thresholds |
|---|---|---|---|
| `sip` | full account | `alpaca-overlap-v1` | the rule above, unchanged |
| `iex` | paper-only account | `alpaca-overlap-iex-v1` | this amendment |

**What an IEX close is.** Alpaca's Market Data FAQ (read 2026-12-16): daily bars are aggregated from
trades; extended-hours trades and odd-lot trades do not set a daily bar's close; a day without an
eligible trade has no bar. With the IEX feed the trades are those of the IEX exchange alone, so the
close is the last round-lot IEX trade of the regular session, not the official close (the closing
auction of the listing exchange). The FAQ's example, Apple on 2023-09-29: IEX close 171.29 from a
trade at 15:59:59 New York time, SIP close 171.21, 4.7 bp apart, with IEX carrying 1.8% of the day's
volume (923,134 of 51,861,083 shares). If e(t) is a day's gap between the IEX close and the official
close, an IEX return differs from the official one by about e(t) - e(t-1): a few bp a day for actively
traded stocks, more for stocks with few IEX trades. These gaps do not accumulate (over any span the
difference is the gap at the end minus the gap at the start), and they do not change the day classes
(the raw, split-adjusted and all-adjusted bars share the same IEX closes).

**Calibration, from the frozen Yahoo series only** (2026-01-02 to 2026-11-12, computed before any
Alpaca data existed): daily volatility of the 503 stocks, median 2.10%, 5th percentile 1.23%, lowest
0.97% (BRK-B); SPY 0.89%, IWF 1.27%, IWD 0.74%, the IWF - IWD spread (GROWTH) 1.07%; the GICS sector
factors 0.80% (Industrials) to 1.87% (Energy); SEMIS 2.41%, AI_INFRA 2.66%, POWER 1.98%. A
disagreement that adds independent noise with q times a series' variance lowers its correlation with
the series to 1 / sqrt(1 + q): 0.995 for q = 1%, 0.98 for q = 4%.

**Data compared:** as above (window, universe, `asof`, the three downloads, compared days, day
classes), with `feed=iex`.

**Tests per name (IEX).** A name is tested when Yahoo has at least 100 returns in the window (missing
IEX bars must not make a stock "too short" and so untested); with fewer than 20 compared ordinary days,
S1-S3 fail. These tests look for gross errors (wrong dates, a wrong symbol, a wrong split factor, a
dividend stream booked by one source only, missing bars); the noise level is judged pooled (P4) and
where the data are used (P3, P6).

- **S1:** median |d| on ordinary days ≤ 25 bp (a misdated or wrong series disagrees by about a whole
  daily move, well over 100 bp at 2026 volatility).
- **S2:** at least 90% of ordinary days with |d| ≤ 50 bp.
- **S3:** correlation on ordinary days ≥ 0.98 (noise below 4% of the stock's variance); ≥ 0.997 for
  SPY, IWF and IWD (below 0.6%: they are MKT_SPY and GROWTH themselves).
- **S4:** |d| ≤ 100 bp on every split day (a missed or wrong split factor moves the return by several
  percent or more; a 2-for-1 split by 50%).
- **S5:** |sum of d| over ordinary and small-distribution days ≤ 100 bp (close gaps do not
  accumulate; a dividend stream booked by one source only does).
- **S6:** Alpaca has a bar on at least 98% of the window days on which Yahoo has a return.

**What fails the switch (IEX).** Alpaca's IEX feed replaces the frozen series only if all six
conditions hold:

- **P1 coverage:** as above, Alpaca bars in the window for at least 99% of the universe.
- **P2:** at least 95% of the tested stocks pass S1-S6 (a stock with few IEX trades can miss the
  per-name limits with nothing wrong in the data; the failures are listed).
- **P3:** SPY, IWF and IWD are each tested and pass S1-S6, and the IWF - IWD spread of log returns
  correlates ≥ 0.995 with Yahoo's on the days both ETFs are compared ordinary days (noise below 1% of
  GROWTH's variance).
- **P4:** pooled over every name's ordinary days, median |d| ≤ 8 bp and at least 95% of days with
  |d| ≤ 50 bp (for normally distributed noise, a median of 8 bp is a variance below 1% of that of 95%
  of the stocks).
- **P5:** pooled over small-distribution days, median |d| ≤ 10 bp and at least 90% of days with
  |d| ≤ 50 bp (a dividend booked by one source only moves its day by the dividend).
- **P6:** each GICS sector factor and the SEMIS, AI_INFRA and POWER baskets, rebuilt from the Alpaca
  returns, correlates ≥ 0.995 with the same factor built from the Yahoo returns over the window (noise
  below 1% of the factor's variance; for the least volatile, G:Industrials, about 8 bp a day). The
  factors are built as in the build: the equal-weighted mean of the members' simple returns on days
  with at least three of them, minus SPY's log return from the same source; members and GICS labels of
  2026-11-12; large-distribution days removed from both sources.
  *Note, 2026-12-24 (after the test ran):* the build's factors were corrected to subtract SPY's
  simple return (`reports/REPORT.md`, "Corrections"). P6 as written above is what the test computed;
  recomputed with the corrected definition it still holds (lowest correlation 0.998049, against
  0.998051), see [alpaca_overlap_result_iex.md](alpaca_overlap_result_iex.md). The thresholds are
  unchanged.

**Joining (IEX):** as above, B1 included and unchanged. A day without an IEX bar is treated like a gap
in the frozen panel: the previous close is carried over (at most five days) and the next return spans
the gap.

If the IEX test fails, the series stay frozen and the manifest says which condition failed; a full
account can then be tested on the SIP feed under the rule above.
