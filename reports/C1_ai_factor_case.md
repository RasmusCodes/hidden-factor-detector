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
| Test 2023-01-03 .. 2026-11-12 | 493 x 967 | 30 | -0.56 / -0.43 / -0.03 |
| Placebo 2017-01-03 .. 2019-12-31 | 466 x 754 | 23 | -0.29 / +0.09 / -0.10 |

The test part required |corr| >= 0.6 for one of RPC1-3 (and a 3-sector spread); the best was 0.557,
so **C1 is not supported**. The placebo part held (largest |corr| 0.29).

Other baskets in the test window: POWER -0.30 / -0.52 / -0.51; SEMIS -0.53 / -0.10 / +0.30.
Market plus sectors explain a median 42% of a stock's daily variance in the test window (45% in
the placebo window).

## What the residual components are (descriptive)

- **RPC1 (eigenvalue 22.8, edge 2.9).** Its 30 largest same-sign loadings: 17 financials (regional
  banks CFG, HBAN, FITB, KEY, PNC, USB, MTB, TFC, RF and BAC, GS, C, MS, WFC, STT, SYF, IVZ), 11
  information-technology hardware names (TER, GLW, FLEX, LITE, COHR, AMAT, MU, WDC, CIEN, JBL,
  LRCX) and 2 industrials (CAT, CMI). A cross-sector cyclical factor in which AI hardware moves
  with banks: it spans three sectors, and sector diversification does not diversify it.
- **RPC2 (11.4).** VRT, PWR, VST, FIX, EME, ETN, CEG, GE, NRG, TT, APH, CIEN with insurers (ACGL,
  HIG, WRB, CB, EG, L), pipelines (WMB, TRGP, KMI) and healthcare distributors (CAH, MCK, COR):
  the 2023-26 winners across 8 sectors, i.e. the AI-power build-out plus a momentum component.

Exploratory, not pre-registered: the AI basket's R^2 on RPC1-RPC3 together is 0.50 (multiple
correlation 0.71); the theme is spread over two residual components instead of forming its own.

## Timeline (exploratory)

Rolling one-year windows, sector factors from all current members:

![timeline](figures/c1_timeline.png)

The largest |corr| between the AI basket and residual components 1-3 was 0.12-0.40 through 2020,
0.42-0.51 from mid-2021 to the end of 2022, 0.36-0.46 in 2023, and 0.47-0.65 in the last ten
windows (mid-2024 to the window ending 2026-10-12, which reads 0.64). Between 13 and 17 residual
components exceed the Marchenko-Pastur edge in every window, so the count of significant residual
components did not itself flag the theme; the correlation with a named basket did.

## A "sector-diversified" sample portfolio (exploratory illustration)

Twenty names in equal weights across nine GICS sectors (NVDA, AVGO, MSFT, VST, CEG, NEE, ETN, PWR,
GE, EQIX, DLR, PLD, ANET, JPM, UNH, PG, KO, XOM, AMZN, COST), 2023-01-03 .. 2026-09-30:

- regression on the dashboard factor set: R^2 0.91, market beta 0.93, **POWER beta 0.27
  (t = 17.5)**, AI_INFRA 0.06 (t = 4.9); apart from the market, POWER is the only factor with
  |t| above 5;
- exposure to RPC2 by sector has the same sign in Industrials (-0.053), Utilities (-0.029),
  Real Estate (-0.021) and IT (-0.018): four "different" sectors carry one hidden bet.

## Caveats

Current members only (survivors); the two named baskets were chosen with 2026 hindsight (the
placebo window is the guard against circularity, and it held). Sector factors built from the
window's own stocks absorb part of any theme concentrated in one sector and inflate the count of
residual eigenvalues above the edge (see `docs/methods.md`); with 20-80 stocks per sector the
effect on correlations is small, but the counts should not be read as a number of themes.
