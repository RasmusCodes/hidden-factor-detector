# C1 - A hidden AI-infrastructure factor? (case study)

Pre-registered (case study, outside the Holm family). Script `scripts/run_c1_case.py`, outputs
`results/c1/`. Data: Yahoo daily returns of current S&P 500 members with GICS labels (survivorship-
biased by construction: this describes today's holdings, it is not a backtest).

**Method.** Daily excess returns regressed on the market (SPY) and 11 GICS sector factors (equal-
weighted sector return minus SPY); PCA of the residual correlation matrix; residual components 1-3
correlated with three theme baskets (frozen before the analysis, each residualised on the same
regressors): SEMIS (GICS rule), AI_INFRA (16 named data-centre hardware, network, storage and
facility names) and POWER (10 named merchant-power and grid-equipment names).

## Pre-registered result: not supported

| Window | N x T | residual eigenvalues above the MP edge | corr(AI_INFRA, RPC1 / RPC2 / RPC3) |
|---|---|---|---|
| Test 2023-01-03 .. 2026-11-12 | 493 x 967 | 30 | -0.56 / -0.43 / -0.02 |
| Placebo 2017-01-03 .. 2019-12-31 | 466 x 754 | 23 | -0.29 / +0.09 / -0.10 |

The test part required |corr| >= 0.6 for one of RPC1-3 (and a 3-sector spread); the best was 0.557,
so **C1 is not supported**. The placebo part held (largest |corr| 0.29).

Other baskets in the test window: POWER -0.30 / -0.53 / -0.50; SEMIS -0.53 / -0.10 / +0.30.

The numbers on this page are from the second corrected rerun of 2026-12-26 (see the corrections at the
end); the verdict did not change.
Market plus sectors explain a median 42% of a stock's daily variance in the test window (45% in
the placebo window).

## What the residual components are (descriptive)

- **RPC1 (eigenvalue 22.8, edge 2.9).** Its 30 largest same-sign loadings: 17 financials (regional
  banks CFG, HBAN, FITB, KEY, PNC, USB, MTB, TFC, RF and BAC, GS, C, MS, WFC, STT, SYF, IVZ), 11
  information-technology hardware names (TER, GLW, FLEX, LITE, COHR, AMAT, MU, WDC, CIEN, JBL,
  LRCX) and 2 industrials (CAT, CMI). A cross-sector cyclical factor in which AI hardware moves
  with banks: it spans three sectors, and sector diversification does not diversify it.
- **RPC2 (11.4).** VRT, PWR, VST, FIX, EME, ETN, CEG, GE, NRG, TT, APH, CIEN with insurers (ACGL,
  HIG, WRB, CB, EG), pipelines (WMB, TRGP, KMI), healthcare distributors (CAH, MCK, COR) and the
  storage and data-centre REIT IRM: the 2023-26 winners across 8 sectors, i.e. the AI-power
  build-out plus a momentum component.

Exploratory, not pre-registered: the AI basket's R^2 on RPC1-RPC3 together is 0.50 (multiple
correlation 0.71); the theme is spread over two residual components instead of forming its own.

## Timeline (exploratory)

Rolling one-year windows, sector factors from all current members:

![timeline](figures/c1_timeline.png)

The largest |corr| between the AI basket and residual components 1-3 was 0.12-0.40 through 2020,
0.43-0.51 from mid-2021 to the end of 2022, 0.36-0.46 in 2023, and 0.47-0.65 in the last ten
windows (mid-2024 to the window ending 2026-10-12, which reads 0.64). Between 13 and 17 residual
components exceed the Marchenko-Pastur edge in every window, so the count of significant residual
components did not itself flag the theme; the correlation with a named basket did.

## A "sector-diversified" sample portfolio (exploratory illustration)

Twenty names in equal weights across nine GICS sectors (NVDA, AVGO, MSFT, VST, CEG, NEE, ETN, PWR,
GE, EQIX, DLR, PLD, ANET, JPM, UNH, PG, KO, XOM, AMZN, COST), 2023-01-03 .. 2026-09-30:

- regression on the dashboard factor set: R^2 0.90, market beta 0.92, **POWER beta 0.27
  (t = 17.4)**, AI_INFRA 0.06 (t = 4.99); apart from the market, POWER is the only factor with
  |t| above 5;
- exposure to RPC2 by sector has the same sign in Industrials (-0.053), Utilities (-0.030),
  Real Estate (-0.021) and IT (-0.019): four "different" sectors carry one hidden bet.

## Caveats

Current members only (survivors); the two named baskets were chosen with 2026 hindsight (the
placebo window is the guard against circularity, and it held). Sector factors built from the
window's own stocks absorb part of any theme concentrated in one sector and inflate the count of
residual eigenvalues above the edge (see `docs/methods.md`); with 20-80 stocks per sector the
effect on correlations is small, but the counts should not be read as a number of themes.

## Correction, 2026-12-24

Two errors in the data behind this case study were found and fixed after publication; the case
study was rerun on the corrected data (`data/vintages/research-2026-11-28-corrected-2026-12-24`,
made by `scripts/correct_vintage.py` from the same frozen inputs). The verdict is unchanged: the test
part fails (best |corr| 0.557), the placebo part holds (0.29), and N x T and the counts above the edge
are the same.

1. **Log and simple returns mixed.** The sector factors and the theme baskets were built as the mean of
   the members' simple returns minus SPY's *log* return; MKT_SPY was SPY's log return minus the
   risk-free rate, and GROWTH the difference of IWF's and IWD's log returns. A log return is below the
   simple return by about half the squared return, so the factors carried a small spurious drift
   (about 1.85 percentage points a year since 1999 for MKT_SPY, the baskets and the sector factors)
   and an error that grows with the day's move (about 1 point on 2008-10-13). All of them now use
   simple returns, like the stock returns they are compared with.
2. **Two spin-off days left unadjusted.** Yahoo booked the price drop of APTV on 2026-04-01 and of
   SKYD on 2026-10-14 as a loss, without the value of what was distributed (VGNT shares, SKYD-WS
   warrants). Both days now carry Alpaca's adjusted return (`docs/spinoff_days.md`). Since the second
   correction of 2026-12-26 (below), they carry the returns their listed terms give.

Every number on this page that changed at the precision shown (old -> new):

| Item | Published 2026-12-01 | Corrected 2026-12-24 |
|---|---|---|
| corr(AI_INFRA, RPC3), test window | -0.03 (-0.0306) | -0.02 (-0.0228) |
| corr(POWER, RPC2 / RPC3), test window | -0.52 / -0.51 | -0.53 / -0.50 |
| RPC2's 30 largest loadings | include L (Loews); 7 financials, 1 real estate | IRM instead of L; 6 financials, 2 real estate |
| AI-basket timeline, mid-2021 to end-2022 | 0.42-0.51 | 0.43-0.51 |
| Sample portfolio R^2 | 0.91 (printed; the run gave 0.9048) | 0.90 (0.9046) |
| Sample portfolio market beta | 0.93 (0.926) | 0.92 (0.923) |
| Sample portfolio POWER t | 17.5 (17.46) | 17.4 (17.41) |
| Sample portfolio AI_INFRA t | 4.9 (4.92) | 4.99 |
| RPC2 exposure: Utilities / IT | -0.029 / -0.018 | -0.030 / -0.019 |

Unchanged at the precision shown: the best |corr| (0.557), the placebo (-0.29 / +0.09 / -0.10), SEMIS,
the eigenvalues (22.8, 11.4), the edge counts (30 and 23), the median R^2 (42% and 45%), the basket's
R^2 on RPC1-3 (0.50), RPC1's 30 names, the other timeline ranges and the last window (0.64), the POWER
beta (0.27) and AI_INFRA beta (0.06). The largest change in the timeline is the window ending
2020-04-03 (0.35 -> 0.25), inside the 0.12-0.40 range quoted for 2016-2020; the figure above is the
corrected one. The sample portfolio's alpha, not quoted above, moved from 4.7% to 4.0% a year
(t 1.82 -> 1.59).

## Correction, 2026-12-26

A third error in the stock panel was found after publication and fixed. Yahoo's dividend records for
COR (Cencora) also held the dividends of CoreSite Realty, which used the ticker until the end of 2021.
So the panel added a CoreSite dividend to Cencora's return on 12 days from 2019-03-28 to 2021-12-01.
Those days now carry Cencora's own price return, under rule `frozen-cor-dividends-v1`, committed before
it was applied (`docs/frozen_cor_days.md`). The case study was rerun on a new corrected copy,
`data/vintages/research-2026-11-28-corrected-2026-12-26`, which holds both corrections.

- **Scope.** Four of the 12 days fall in the placebo window. Rolling windows ending 2019-04-04 to
  2022-10-04 hold at least one of them. The test window, the sample portfolio and the residual
  components described above (all 2023 on) hold none and are unchanged.
- **Verdict.** Unchanged: the test part fails (best |corr| 0.557) and the placebo part holds (0.29).
- **This page.** No number changes at the precision shown, including the timeline ranges and the
  13-17 count range. The figure above is redrawn from the rerun; its line moves by less than a pixel.
- **Web bundle.** It stores six decimals, and 25 values change there:
  - the nine placebo correlations, by less than 0.0001 each;
  - the timeline's largest |corr| in 15 windows, by at most 0.0006 (0.4260 -> 0.4266 in the window
    ending 2021-10-04);
  - the count of components above the edge in the window ending 2021-01-04, from 17 to 16.

  Every one of them, old -> new, is listed in [REPORT.md, "Corrections"](REPORT.md#corrections).

## Correction, 2026-12-26 (second)

The two spin-off days of the correction of 2026-12-24 carried Alpaca's adjusted return. Alpaca's
adjustment on both days turned out to be 1 point or more from the return the listed terms give: the
parent's price return plus the value of what was distributed (VGNT shares, SKYD-WS warrants) at its close
on the ex-date. Under Amendment 2 of the spin-off rule, committed before the two days were checked
(`docs/spinoff_days.md`), both days now carry that listed-terms return. The case study was rerun on a
new corrected copy, `data/vintages/research-2026-11-28-corrected-2026-12-26b`, which holds all three
corrections.

- **Scope.** Both days, 2026-04-01 and 2026-10-14, fall in the test window. The rolling windows ending
  2026-04-13, 2026-07-14 and 2026-10-12 hold at least one of them; the placebo window holds neither.
  The sample portfolio's regression uses neither stock and none of the factors that change, so it is
  unchanged. Its exposures to RPC1 and RPC3 by sector, not shown on this page, move by 0.0001 at most.
- **Verdict.** Unchanged: the test part fails (best |corr| 0.557) and the placebo part holds (0.29).
- **This page.** No number changes at the precision shown, including the timeline ranges, the last
  window (0.64) and the 13-17 count range. RPC1's and RPC2's 30 largest loadings are the same names.
  The figure above is redrawn from the rerun; its line moves by less than a pixel.
- **Web bundle.** It stores six decimals, and 12 values change there, plus an order:
  - the nine test-window correlations, by at most 0.0006 (POWER with RPC3, -0.5002 -> -0.4997);
  - the timeline's largest |corr| in the three windows above, by at most 0.00011 (0.4930 -> 0.4929 in
    the window ending 2026-04-13);
  - in RPC2's list of 30 names, three neighbouring pairs swap places.

  Every one of them, old -> new, is listed in [REPORT.md, "Corrections"](REPORT.md#corrections).
