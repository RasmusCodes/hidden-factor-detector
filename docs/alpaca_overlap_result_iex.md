# Alpaca overlap test: result for the IEX feed

Rule `alpaca-overlap-iex-v1` ([alpaca_overlap_rule.md](alpaca_overlap_rule.md), Amendment 1, committed in
f071876 before any Alpaca data was downloaded). The test ran once, on 2026-12-24 07:54 UTC, with code
b20db01: 119 requests to Alpaca's `iex` feed (setting: default), window 2026-01-02 to 2026-11-12, 506
names (S&P 500 members of 2026-11-12, basket and sample names, SPY, IWF, IWD).

**Result: PASSED.** Alpaca's IEX feed continues the frozen Yahoo series from 2026-11-13. B1 holds, so
index joiners without Yahoo data take Alpaca's history from 2016-01-04 (LNG, RKT, ROIV and SN in the
first build, 2026-12-24).

Differences d are Alpaca's return minus Yahoo's on days both sources have a return (and had one the day
before), in basis points (bp). Values are derived statistics; no prices or returns are stored here.

## Switch conditions

| Condition | Value | Needs | |
|---|---|---|---|
| P1 coverage | 100.00% of the universe has Alpaca bars | ≥ 99% | pass |
| P2 stocks passing S1-S6 | 500 of 502 (99.60%) | ≥ 95% | pass |
| P3 SPY, IWF, IWD | SPY pass, IWF pass, IWD pass; IWF − IWD spread corr 0.9990 | each passes S1-S6 (S3 ≥ 0.997), spread ≥ 0.995 | pass |
| P4 pooled ordinary days | median 3.12 bp, 99.88% within 50 bp (101,603 name-days) | median ≤ 8 bp, ≥ 95% within 50 bp | pass |
| P5 pooled small-distribution days | median 3.77 bp, 99.98% within 50 bp (8,183 name-days) | median ≤ 10 bp, ≥ 90% within 50 bp | pass |
| P6 sector and basket factors | lowest correlation 0.9981 (14 factors) | each ≥ 0.995 | pass |
| B1 back history (joiners only) | median abs. difference of annualised total returns 0.018 pp over 496 stocks, 2016-01-04 to 2025-12-31 | ≤ 0.25 pp | holds |

P6 by factor (Alpaca-built vs Yahoo-built, large-distribution days removed from both):

| Factor | Correlation |
|---|---|
| G:Industrials | 0.99805 |
| G:Communication Services | 0.99950 |
| G:Information Technology | 0.99954 |
| G:Financials | 0.99955 |
| G:Consumer Discretionary | 0.99960 |
| G:Health Care | 0.99961 |
| G:Materials | 0.99962 |
| G:Real Estate | 0.99967 |
| G:Utilities | 0.99970 |
| SEMIS | 0.99973 |
| G:Consumer Staples | 0.99978 |
| POWER | 0.99978 |
| G:Energy | 0.99987 |
| AI_INFRA | 0.99991 |

**Recheck, 2026-12-24 (after this result).** The build's sector and basket factors were corrected to
subtract SPY's simple return instead of its log return (`reports/REPORT.md`, "Corrections"). A
recheck first reproduced the table above exactly from the stored bars, then recomputed it with the
corrected definition, also with the two replaced spin-off days (`docs/spinoff_days.md`; both are
large-distribution days, removed from P6 either way): every correlation moved by at most 0.000002,
the lowest is still G:Industrials (0.998049), and P6 still holds. This is a check, not a new test;
the result above stands as run.

**Recheck, 2026-12-26 (after this result).** Yahoo's records gave COR the dividends of CoreSite Realty
on 12 days from 2019-03-28 to 2021-12-01. The frozen panel now carries Cencora's own price return on
those days ([frozen_cor_days.md](frozen_cor_days.md)). None of them is in the test's 2026 window. B1 was
recomputed from the stored bars: first as run, which reproduced 0.018 pp exactly, then with the 12 days
corrected, which also gives 0.018 pp. So B1 still holds. This is a check, not a new test.

Since Addendum 1 of the adjustment check (2026-12-26), a joiner's Alpaca history starts at its first
trading day and enters the build only once the check has covered it. ROIV's bars before 2021-10-01
belong to the SPAC it merged with and are left out
([alpaca_adjustment_check_result_iex.md](alpaca_adjustment_check_result_iex.md)).

## Per-name tests

502 stocks tested. Across them:

| Statistic | Median | 95th pct. (worst 5%) | Worst | Needs |
|---|---|---|---|---|
| S1 median abs. d, ordinary days | 3.05 bp | 5.79 bp | 13.29 bp | ≤ 25 bp |
| S2 share of days within 50 bp | 100.00% | 99.07% | 91.59% | ≥ 90% |
| S3 correlation, ordinary days | 0.99965 | 0.99840 | 0.97067 | ≥ 0.98 |
| S6 share of Yahoo's days with an Alpaca bar | 100.00% | 100.00% | 97.46% | ≥ 98% |

ETFs:

| ETF | S1 | S2 | S3 | S6 | Result |
|---|---|---|---|---|---|
| SPY | 1.10 bp | 100.00% | 0.999626 | 100.00% | pass |
| IWF | 2.06 bp | 100.00% | 0.999427 | 100.00% | pass |
| IWD | 1.87 bp | 100.00% | 0.999139 | 100.00% | pass |

Two stocks fail their tests. Both are 2026 listings with Yahoo data only from 2026-05-28 (FDXF) and
2026-06-16 (HONA):

| Stock | Failed | S1 | S2 | S3 | S4 split max | S5 abs. sum | S6 | Ordinary days |
|---|---|---|---|---|---|---|---|---|
| FDXF | S6 | 9.03 bp | 0.98246 | 0.998646 | 0.00 bp | 94.14 bp | 0.97458 | 114 |
| HONA | S3 | 4.09 bp | 0.92233 | 0.970673 | 0.00 bp | 16.81 bp | 0.99048 | 103 |

Too short to test (Yahoo has fewer than 100 returns in the window): VYLR.

Day classes in the window (name-days): large 8, split 106, small 8,183, ordinary 101,606.

Large distributions, excluded from the tests and listed as the rule requires: APTV 2026-04-01, BDX
2026-02-10, CMCSA 2026-01-05, FDX 2026-06-01, HON 2026-06-29, PGR 2026-01-02, SKYD 2026-10-14, SPGI
2026-07-01. CTVA, named in the rule for 2026-10-01, is outside the tested universe: it was not an index
member in the securities table of 2026-11-12. Days through 2026-11-12 keep their Yahoo values.
