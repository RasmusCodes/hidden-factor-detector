# Hidden Factor Detector - research summary

Five pre-registered questions (`00_preregistration.md`, committed 2026-11-27 before any experiment
code) answered on CRSP S&P 500 stocks 1962-2024 and Ken French industries 1926-2026, plus a
present-day case study. Every linear-algebra step uses this project's own implementations.

## Scorecard

| | Hypothesis | Prediction | Result |
|---|---|---|---|
| **H1** | 5 PCA factors beat a 1-factor covariance for out-of-sample minimum-variance risk | supported | **supported**: -7.0% volatility, t -4.3, Holm p 7e-5, every era |
| **H2** | The top-5 factor subspace drifts (adjacent years more alike than five years apart) | supported | **supported**: 0.495 vs 0.423, t 4.9, Holm p 1e-5, every era |
| **H3** | Absorption-ratio shifts add to trailing volatility in forecasting next-month drawdowns | NOT supported | **supported, but tiny**: Clark-West t 1.95, Holm p 0.026, OOS R^2 +0.27%; no era significant alone; event detection worse |
| **H4** | PCA risk budgeting has lower realised volatility than equal weight | supported | **supported**: -14.8% on stocks, -20% on industries, Holm p < 0.001; not period-robust on stocks |
| C1 | A residual component of 2023-26 S&P 500 returns tracks an AI-infrastructure basket (|corr| >= 0.6) and spans 3+ sectors, not in 2017-19 | supported | **not supported**: best |corr| 0.557; placebo held (0.29) |

Secondary results that went against my predictions: the Marchenko-Pastur count beats 5 factors
(-3.6% volatility), the best number of factors for unconstrained risk is about 13-30 (not <= 20),
the random-matrix count's median is 7 (not >= 8), PCA risk budgeting is not less volatile than
asset-level risk parity on stocks, and hiding from PC2-PC5 does not reduce an equal-weight book's
risk.

## Answers

**1. How many factors are meaningful?** It depends on the job. Strict criteria say 1-2 (eigenvalue
ratio, Bai-Ng, Onatski), random-matrix and permutation tests 7-9, Bayesian shrinkage 7-13. For
risk forecasting, factors far below the noise edge still help an unconstrained minimum-variance
portfolio up to about 13 (gains flat after that), while long-only books gain little beyond 5-7.
Only about 3 of the top 10 components are explained by standard economic factors; PC1 is always
the market. All counts rose over the decades. [E1](E1_number_of_factors.md)

**2. How stable are PCA components?** PC1 is fixed (year-to-year |cos| 0.97); PC2 moderately
(0.65); PC3-PC5 are not stable objects (0.16-0.39) because their eigenvalues are close (eigengap vs
stability Spearman 0.58). Varimax-rotated factors are much more stable (0.80 vs 0.55), and the
top-5 subspace drifts with time beyond sampling noise. [E2](E2_stability.md)

**3. Can latent factors predict drawdowns?** Barely. Concentration measures carry a little
information beyond trailing volatility in the industry data (statistically significant at the
pre-registered bar, OOS R^2 +0.27%), none in the stock data, and they do not improve the detection of
large drawdown months. [E3](E3_drawdowns.md)

**4. Does factor-based diversification improve realised risk?** Relative to equal weighting, yes
(-15% / -20% volatility, shallower drawdowns), by cutting the market factor's share of variance
from 97% to 30%. But minimum variance is lower still (-27%), simple risk parity is as good on
stocks, the factor-diversified book turns over 10x a year with the lowest Sharpe ratio, and it was
riskier than equal weight in 1980-99. [E4](E4_diversification.md)

**5. How sensitive are the results to the sample period?** The factor structure strengthened over
time (PC1 share 17% -> 36%); H1 and H2 hold in every era and window length; H3 is weak everywhere;
H4 fails the robustness rule on stocks (1980-99) and passes on industries. [E5](E5_sample_period.md)

**Case study.** After the market and 11 GICS sectors, today's S&P 500 has cross-sector hidden
factors: banks with AI hardware (RPC1), and the AI power build-out with momentum winners (RPC2). The
AI basket's correlation with them rose from 0.1-0.4 before 2021 to 0.5-0.65 since mid-2024, but did
not reach the pre-registered 0.6 in the 2023-26 window. A 20-stock portfolio over nine sectors had
a power-theme beta of 0.27 (t = 17). [C1](C1_ai_factor_case.md)

## Corrections

**2026-12-24.** Two errors in the local present-day data were found after publication and fixed.
They touch C1 and the local factor library only: H1-H4 and E1-E5 use CRSP and the French library.

1. **Log and simple returns mixed.** MKT_SPY was SPY's log return minus the risk-free rate, GROWTH
   the difference of IWF's and IWD's log returns, and the SEMIS, AI_INFRA and POWER baskets and the 11
   GICS sector factors the mean of their members' simple returns minus SPY's log return. All of them
   now use simple returns (`hfd.build.local_factors`, tested in `tests/test_local_factors.py`).
2. **Unadjusted spin-off days in the Yahoo stock panel.** APTV on 2026-04-01 and SKYD on 2026-10-14
   now carry Alpaca's adjusted returns, found by a rule written down before the comparison
   ([spinoff_days.md](../docs/spinoff_days.md), tested in `tests/test_spinoffs.py`).

The research vintage is kept as it was; C1 was rerun on a corrected copy
(`research-2026-11-28-corrected-2026-12-24`, made by `scripts/correct_vintage.py`). Every changed
number, old -> new:

- **C1** ([details](C1_ai_factor_case.md#correction-2026-12-24)): corr(AI_INFRA, RPC3) -0.03 -> -0.02;
  corr(POWER, RPC2 / RPC3) -0.52 / -0.51 -> -0.53 / -0.50; the mid-2021 to 2022 timeline range
  0.42-0.51 -> 0.43-0.51; the sample portfolio's R^2 0.91 (a rounding slip: the run gave 0.905) ->
  0.90, market beta 0.93 -> 0.92, POWER t 17.5 -> 17.4, AI_INFRA t 4.9 -> 4.99, RPC2 exposure in
  Utilities -0.029 -> -0.030 and in IT -0.018 -> -0.019; RPC2's 30 largest loadings hold IRM instead
  of L. The verdict is unchanged (not supported).
- **Public-proxy tests** (bar 0.71; [public_proxies.md](../docs/public_proxies.md)): SEMIS_EQ 0.6544 ->
  0.6540, HARDW_EQ 0.7013 -> 0.7012, TECHHW_EQ 0.7041 -> 0.7036, UTIL_EQ 0.1544 -> 0.1544, POWERHW_EQ
  0.5235 -> 0.5233, GROWTH_BM 0.8227 -> 0.8228, minus HML 0.7985 -> 0.7986. No verdict changes.
- Unchanged at the precision shown on this page: the C1 scorecard row (0.557, placebo 0.29) and the
  case-study paragraph (0.1-0.4 before 2021, 0.5-0.65 since mid-2024, POWER beta 0.27, t = 17).
- The Alpaca overlap test's P6 (sector and basket factors, Alpaca against Yahoo) still holds under the
  corrected construction: lowest correlation 0.998049 (was 0.998051), bar 0.995
  ([result](../docs/alpaca_overlap_result_iex.md)).

## Not done / limitations

- Stock-level work ends 2024-12 (no CRSP after that); the S&P 500 only (large caps).
- The present-day panel and the theme baskets are survivorship-biased and partly hindsight-chosen.
- No intraday, international or bond-level data; credit and inflation factors are spread-change
  proxies, not traded bond returns.
- The dynamic factor model and robust PCA are implemented and tested but used only lightly
  (robust PCA in E2; Kalman betas in the dashboard).
- The dashboard was checked headless and in a browser; the in-app browser preview slots were
  taken by other sessions, so screenshots were made with headless Edge.
