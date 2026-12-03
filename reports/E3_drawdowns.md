# E3 - Can latent factors predict portfolio drawdowns?

Pre-registered (Q3). Script `scripts/run_e3_drawdowns.py`, analysis `scripts/analyze.py e3`,
tables `results/tables/e3_*.csv`.

**Design.** Absorption ratio (Kritzman, Li, Page and Rigobon 2011): share of variance in the top
N/5 eigenvectors of an exponentially weighted covariance (half-life 250 days, 500-day window). Its
standardised shift dAR compares the 15-day with the 252-day average. Target: next month's maximum
drawdown of the US market (Ken French market return). Predictors at each month end: trailing
21-day volatility (base) plus dAR (augmented). Expanding-window OLS forecasts, out of sample from
1950-01 to 2026-09 (921 months), Clark-West test.

## Pre-registered results

| Test | n | Clark-West t | p (one-sided) | OOS R^2 vs base | event AUC base / augmented (dAUC, 95% CI) | Verdict |
|---|---|---|---|---|---|---|
| **H3** industries dAR, US market | 921 | 1.95 | 0.026 (Holm 0.026) | +0.27% | 0.78 / 0.76 (-0.023, [-0.048, -0.003]) | **supported** (prediction was: not supported) |
| H3-s1 CRSP stocks dAR, S&P 500 | 540 | -1.61 | 0.95 | -0.40% | 0.72 / 0.71 (-0.011) | not supported |
| H3-s2 AR level (industries) | 921 | 1.35 | 0.09 | -0.08% | -0.013 | not supported |
| H3-s3 PC1 share (industries) | 921 | 3.49 | 0.0002 | +0.95% | -0.009 | supported |
| H3-s5 dAR alone vs constant (industries) | 921 | 2.04 | 0.021 | +1.11% | 0.44 / 0.58 (+0.14) | supported |
| H3-s5 dAR alone vs constant (stocks) | 540 | 2.57 | 0.005 | +2.60% | 0.43 / 0.59 (+0.16) | supported |
| descriptive: EW industry portfolio target | 921 | 1.46 | 0.07 | +0.14% | -0.014 | - |

Event view (the original paper's): mean next-month loss after dAR > 1 was 4.8% (266 months) vs 3.8%
after dAR < -1 and 4.2% overall. dAR correlates 0.35 with trailing volatility.

![cumulative gain](figures/e3_cumulative_gain.png)

## By era (Clark-West on the out-of-sample forecasts of each era)

| Era | Months | CW t | p | OOS R^2 vs base |
|---|---|---|---|---|
| A 1963-1979 | 204 | 0.19 | 0.43 | -1.6% |
| B 1980-1999 | 240 | 0.97 | 0.17 | +0.2% |
| C 2000-2012 | 156 | 0.12 | 0.45 | -0.5% |
| D 2013-2024 | 165 | 1.32 | 0.10 | +1.0% |

## Reading

- The pre-registered test passes, against my prediction, but the effect is economically tiny: an
  out-of-sample R^2 gain of 0.27% for the size of next month's drawdown. No single era is
  significant on its own, two of four have a negative out-of-sample R^2, and for classifying the
  worst 10% of months the augmented model is slightly WORSE (dAUC -0.023, CI excludes zero).
- On its own, dAR does predict drawdowns (t 2.0-2.6), but most of that is volatility: once trailing
  volatility is in the model, little is left. The stock-level absorption ratio adds nothing beyond
  volatility (t -1.6).
- The share of variance in the first component (H3-s3) is the stronger concentration signal
  (t 3.5, OOS R^2 +0.95%), still with no gain in event classification.
- Conclusion: latent-factor concentration contains a little information about the depth of
  coming drawdowns, mostly overlapping with volatility; it is not a usable drawdown predictor on
  its own and does not improve the detection of large drawdown months.
