# Pre-registration: Hidden Factor Detector research questions

Written 2026-11-27, before any experiment code existed and before any return statistic of the
research samples was computed. What had been looked at: file inventories, column names, date
ranges, ticker lists and GICS labels of the cached datasets, and (incidentally, during the
inventory) the mean/standard deviation of seven contagion-lab series (SPY, UST10Y, BE10Y, BAA10Y,
WTI_F, IEF, HYOAS). No PCA, regression, portfolio or drawdown statistic had been computed.

This file is committed to git before the experiment scripts are written. Later changes go into a
dated addendum at the end, with the reason, and with results under both versions where relevant.

## 0. Data (all local copies of data already on this machine; no new downloads)

| Id | Data | Span | Use |
|----|------|------|-----|
| D1 | CRSP daily total returns incl. delisting returns, S&P 500 ever-members, point-in-time membership flag (WRDS, built in `statarb/`) | 1962-01-02 .. 2024-12-31 | Q1-Q5 stock-level |
| D2 | Ken French: Fama-French 5 factors (2x3) + momentum, daily; 49 industry portfolios (value-weighted), daily | 1926-07 .. 2026-09-30 | factors, industry universe |
| D3 | Gurkaynak-Sack-Wright zero-coupon Treasury curve (Federal Reserve), daily | 1961-06 .. 2026-11 | RATES factor |
| D4 | FRED BAA10Y (Moody's Baa minus 10y Treasury), daily | 1986 .. 2026-11 | CREDIT factor |
| D5 | FRED T10YIE (10y breakeven inflation), daily | 2003 .. 2026-11 | INFLATION factor |
| D6 | WTI front-month futures, SPY, IWF, IWD (Yahoo via contagion-lab cache) | 1999/2000 .. 2026-11-12 | OIL, MKT_SPY, GROWTH |
| D7 | Yahoo S&P 500 panel (current and recent members) with current GICS sub-industries (statarb free panel) | 1995 .. 2026-11-12 | case study C1 only (survivorship-biased) |

Known gaps stated up front: no CRSP after 2024-12-31; credit only from 1986, inflation only from
2003, growth (IWF-IWD) only from 2000-05; D7 contains only stocks that are or recently were S&P 500
members (survivors), so it is used for a description of present-day risk, never for a backtest.

## 1. Common definitions

- Returns: daily simple total returns. Annualisation: x252 (variance), sqrt(252) (volatility).
- Window universe (D1): stocks that are S&P 500 members on the first trading day of the window and
  have a non-missing return on every trading day of the window.
- PCA for counting and stability: eigen-decomposition of the sample correlation matrix of the
  window. PCA for risk models: sample covariance.
- All linear algebra (covariance, eigen-decomposition, SVD, PCA, rotations, robust PCA, factor
  analysis) uses this project's own implementations (`hfd.linalg` etc.), which are unit-tested
  against numpy/scipy/scikit-learn.
- Eras (by evaluation year / prediction month / holding month): A 1963-1979, B 1980-1999,
  C 2000-2012, D 2013-2024 (D runs to 2026-09 where the data allow).
- Multiple testing: four primary hypotheses H1-H4, Holm-Bonferroni at family-wise 5%. Secondary
  hypotheses are reported with unadjusted p-values and labelled secondary. Everything else is
  descriptive or exploratory and labelled so.

Economic factor set used for identification (F_long), all daily:
MKT (Mkt-RF), SMB, HML, RMW, CMA, MOM (French); RATES = 10-year zero-coupon Treasury excess return
computed from D3 (price exp(-tau*y), tau rolled down by the calendar time elapsed, yield at
10-dt interpolated between the 9y and 10y points, minus French RF); ENERGY_EQ = FF49 "Oil" minus
market total return; SEMIS_EQ = FF49 "Chips" minus market total return. RMW and CMA start
1963-07; windows starting earlier use the factors that exist.

## Q1. How many factors are meaningful? (experiment E1)

Design: estimation window = two calendar years [Y, Y+1]; evaluation year Y+2; Y = 1962..2022,
giving 61 evaluation years 1964-2024. N is the window universe (about 400-490 stocks).

Statistical criteria on the estimation window (kmax = 20):
- MP: number of correlation eigenvalues above the Marchenko-Pastur edge (1 + sqrt(N/T))^2.
- BN: Bai-Ng (2002) ICp2 on standardised returns.
- ER, GR: Ahn-Horenstein (2013) eigenvalue ratio and growth ratio.
- PA: Horn parallel analysis: eigenvalue j above the 95th percentile of the j-th eigenvalue over
  20 independent column-wise permutations of the standardised returns.
- Kaiser: eigenvalues above 1.
- BFA: Bayesian factor analysis with the multiplicative gamma process shrinkage prior
  (Bhattacharya-Dunson 2011), kmax 25; effective number of factors = columns with a posterior
  share of loading variance above 1% (descriptive). Run on the 49 industries in every window and on
  a fixed-seed random subset of 100 stocks in the windows Y in {1972, 1990, 2006, 2018}.

Practical criterion (is the factor useful for risk?): covariance model
Sigma_k = V_k Lambda_k V_k' + diag(s) from the estimation window's sample covariance (k = 0 is
the diagonal model; k = 1..30). Evaluated in year Y+2 on the window stocks that have complete
returns in Y+2 (stocks that delist in Y+2 are dropped; same set for every k; count reported).
- M1 (primary metric): annualised realised volatility in Y+2 of the unconstrained global minimum
  variance portfolio w proportional to Sigma_k^-1 1 (constant weights).
- M2: mean daily Gaussian log predictive density of Y+2 returns (centred by estimation means).
- M3: realised volatility of the long-only minimum-variance portfolio with w_i <= 5%.

**H1 (primary).** k = 5 gives lower out-of-sample GMV volatility than k = 1 (market-only model).
Statistic: mean over the 61 years of ln(M1[k=5] / M1[k=1]); one-sided t-test with Newey-West
(lag 2) standard error. Supported if the mean is negative and the Holm-adjusted p < 0.05.
Prediction: supported.

Secondary:
- H1-s1: k = MP count (per window, capped at 30) vs k = 5 on M1, two-sided. Prediction: the
  difference is below 2% of volatility and not significant.
- H1-s2: the k that minimises the mean of ln M1 lies in [3, 20]. Prediction: yes.
- H1-s3 (descriptive): "practically meaningful k" = smallest k whose mean ln M1 is within 0.01 of
  the minimum; also by era. Same for M2 and M3.
- H1-s4 (descriptive prediction): criteria disagree; medians ER <= 2, GR <= 2, MP >= 8,
  Kaiser >= MP.
- H1-s5 (identification): for the top 10 correlation PCs of each window, R^2 of the PC scores on
  F_long. A PC is "economically identified" if R^2 >= 0.5. Prediction: PC1 has R^2 >= 0.9 in every
  window; the median number of identified PCs is smaller than the median MP count.

## Q2. How stable are PCA components? (E2)

Design: non-overlapping calendar-year windows 1962..2024 (63 windows). For a pair of windows
(a, b), the common universe is the intersection of the two window universes; PCA of the
correlation matrix in each window on that common universe.
- Subspace similarity S5(a,b) = ||V_a' V_b||_F^2 / 5 for the top-5 eigenvectors (1 = same
  subspace; about 5/N for random subspaces).
- Component similarity c_j(a,b) = |v_ja' v_jb| for j = 1..10 by rank, and c*_j after optimal
  one-to-one matching on |cos| among the top 10.

**H2 (primary).** The latent structure drifts: top-5 subspace similarity between adjacent years is
higher than between years five apart. Statistic: mean over a of D_a = S5(a,a+1) - S5(a,a+5)
(58 values); one-sided t-test with Newey-West (lag 5) standard error. Supported if positive with
Holm-adjusted p < 0.05. Prediction: supported.

Secondary:
- H2-s1 (Davis-Kahan): component stability rises with the relative eigengap
  min(lambda_{j-1} - lambda_j, lambda_j - lambda_{j+1}) / lambda_j: Spearman correlation between
  c_j(a,a+1) and the gap in window a, pooled over j = 2..10; window-cluster bootstrap CI.
  Prediction: positive.
- H2-s2: varimax rotation (Kaiser normalisation) of the top-5 correlation loadings raises matched
  component similarity at gap 1: mean over a of [mean_j c*_j(varimax) - mean_j c*_j(PCA)] > 0.
  Prediction: supported.
- H2-s3 (descriptive prediction): median c_1(a,a+1) >= 0.95; median c_j(a,a+1) < 0.8 for j = 2..5.
- H2-s4: the low-rank part of robust PCA (principal component pursuit, lambda = 1/sqrt(max(T,N)))
  gives a higher gap-1 S5 than standard PCA. Prediction: yes.
- H2-s5 (descriptive): constant-structure benchmark: S5 between two independent Gaussian samples
  of the same size drawn from window a's own correlation matrix (10 draws); ratio of observed
  gap-1 S5 to this benchmark.

## Q3. Can latent factors predict portfolio drawdowns? (E3)

Absorption ratio (Kritzman, Li, Page and Rigobon 2011): AR_t = sum of the n largest eigenvalues /
sum of all eigenvalues of the exponentially weighted covariance (half-life 250 days) of the last
500 daily returns, n = round(N/5). Standardised shift dAR_t = (mean AR over the last 15 trading
days - mean AR over the last 252) / std of AR over the last 252. PC1 share = largest eigenvalue /
trace of the same matrix.

Targets at each month end t: y_{t+1} = -(maximum drawdown during calendar month t+1), measured
from the close at t on daily cumulative returns (a positive loss). Predictors at t: RV_t =
annualised standard deviation of the last 21 daily returns of the target; dAR_t; AR_t.
Models: OLS on an expanding window of all (x_s, y_{s+1}) pairs known at t.
Base: y = a + b*RV. Augmented: y = a + b*RV + c*dAR.

**H3 (primary).** Universe = FF49 industries with complete data in the 500-day window (AR computed
every trading day); target = US market total return (Mkt-RF + RF). Out-of-sample predictions
1950-01 .. 2026-09. Clark-West (2007) test of Augmented vs Base, Newey-West lag 3. Supported if
one-sided Holm-adjusted p < 0.05 and the out-of-sample R^2 of Augmented relative to Base is
positive. Prediction: NOT supported (dAR adds little once trailing volatility is known).

Secondary:
- H3-s1: CRSP stock-level AR (window universe of members with complete 500-day data, n = round(N/5),
  computed every 5th trading day; the 15-day and 252-day means use the last 3 and 50 values) ->
  CRSP S&P 500 value-weighted index, predictions 1980-01 .. 2024-12.
- H3-s2: AR level instead of dAR. H3-s3: PC1 share instead of dAR.
- H3-s4: drawdown events y > 90th percentile of y in the training sample; logistic Base vs
  Augmented; difference in out-of-sample AUC with a block-bootstrap CI.
- H3-s5: dAR alone vs a constant (Clark-West), to see whether dAR predicts at all when volatility
  is not controlled.
- Descriptive: mean next-month loss after dAR > 1 vs dAR < -1 (the original paper's event view);
  same tests with the equal-weighted 49-industry portfolio as target.

## Q4. Does factor-based diversification improve realised risk? (E4)

Universe at each month end: CRSP S&P 500 members with complete daily returns over the trailing 252
trading days (about 400-490). Holding: the next calendar month with drifting daily weights;
delisting returns included; proceeds of a delisted stock earn the risk-free rate until the next
rebalance. Holding months 1964-01 .. 2024-12. Covariance for every optimised strategy: PCA factor
model with k = 5 on the trailing 252-day sample covariance plus diagonal specific variances.

Strategies (long-only, fully invested, rebalanced monthly at the month-end close):
- EW: equal weights. CW: CRSP month-end market-cap weights.
- MV: minimum variance.
- ERC: equal risk contributions (asset-level risk parity).
- PRB: PCA risk budgeting: maximise the effective number of bets exp(entropy) over six risk
  buckets = variance contributions of PC1..PC5 (lambda_j (v_j'w)^2) and total specific variance;
  projected gradient ascent from EW, inverse-volatility and ERC starts, best objective kept.
- FC: factor-constrained: minimise tracking variance to EW subject to zero exposure
  (v_j'w = 0) to the hidden factors PC2..PC5; if infeasible in a month, |v_j'w| <= 0.5|v_j'w_EW|.
Constraints for MV, ERC, PRB, FC: 0 <= w_i <= 5%, Fama-French 12-industry weight <= 30%.
Costs: 10 bp one-way on traded value at each rebalance (base), 25 bp (high). Strategies are not
cost-aware in optimisation.
Metrics: realised annualised volatility of daily net returns (primary), maximum drawdown, daily
5% CVaR, realised effective number of bets, turnover, net Sharpe ratio (descriptive).

**H4 (primary).** PRB has lower realised volatility than EW. Statistic: ln(vol_PRB / vol_EW) over
the full period; moving-block bootstrap of paired daily returns (block 63 days, 2,000 draws),
one-sided. Supported if negative with Holm-adjusted p < 0.05. Prediction: supported.

Secondary: H4-s1 PRB vs ERC (vol; prediction PRB lower); H4-s2 MV vs PRB (prediction MV lower:
diversification is not risk minimisation); H4-s3 FC vs EW on volatility and maximum drawdown
(prediction both lower); H4-s4 CW vs EW (descriptive). Replication on the 49 industries (public
data, w_i <= 10%, no sector cap, holding months 1964-01 .. 2026-09): same tests, secondary.

## Q5. How sensitive are the results to the sample period? (E5)

For H1-H4 and H1-s1, H2-s1, H2-s2, H3-s1, H4-s1, H4-s2: the same statistic within each era A-D,
with confidence intervals. A conclusion is called period-robust if its point estimate has the same
sign in at least 3 of 4 eras and no era shows a significant (p < 0.05) effect of the opposite sign.
Prediction: H1, H2 and H4 period-robust.
Window-length sensitivity (descriptive): E1 with 1-year and 5-year estimation windows; E2 with
half-year windows; E3 with a 250-day AR window; E4 with a 504-day covariance window and k = 3, 10.
Descriptive: the practically meaningful k and the MP count by era.

## Case study C1: a hidden AI-infrastructure factor (D7, 2023-01-03 .. 2026-11-12)

Purpose: show the detector on present-day holdings. Survivorship-biased by construction (current
members). Secondary, not in the Holm family.

Method: stocks with GICS labels and complete returns in the window. Regress each stock's daily
excess return on MKT_SPY and 11 GICS sector factors (equal-weighted sector return minus SPY);
PCA of the residual correlation matrix; correlate residual PC scores 1-3 with the theme baskets
below (each basket: equal-weighted return minus SPY, then residualised on the same regressors).

Baskets, frozen here (members without complete data in a window are dropped):
- SEMIS (rule): GICS sub-industries Semiconductors; Semiconductor Materials & Equipment.
- AI_INFRA (named list, chosen with 2026 hindsight; data-centre compute, network, storage and
  facility supply chain excluding semiconductor issuers): ANET, CIEN, LITE, COHR, APH, GLW, DELL,
  SMCI, HPE, NTAP, STX, WDC, JBL, VRT, EQIX, DLR.
- POWER (named list, electricity-demand beneficiaries: merchant generators and grid equipment):
  VST, CEG, NRG, AES, GEV, ETN, PWR, HUBB, EME, FIX.

**C1 prediction.** In 2023-01-03 .. 2026-11-12 at least one of residual PCs 1-3 has |corr| >= 0.6
with the residualised AI_INFRA basket, and its 30 largest loadings (sign matching that
correlation) span at least 3 GICS sectors. Placebo: in 2017-01-03 .. 2019-12-31 no residual PC 1-3
reaches |corr| >= 0.6. Both parts must hold. Because AI_INFRA was named with hindsight, the
placebo period is the guard against circularity.

## Deviations

Implementation shortcuts that are needed for run time and do not depend on outcomes
(e.g. computing only the top eigenpairs where only those enter a statistic) are allowed if they
give the same numbers up to numerical tolerance; they are documented in the experiment notes.

### Addendum 1 (2026-11-27, during the data build, before any experiment was run)

- RATES: the Fed GSW file has the 9- and 10-year zero yields only from 1971-08-16 (the curve is
  fitted to shorter maturities before that), not from 1961-06 as written in section 0. The
  pre-registered definition is kept; RATES therefore starts 1971-08-17, and identification windows
  that start earlier use F_long without RATES (same rule as for RMW/CMA). Check: the series
  correlates 0.94 with a 10-year par-bond return built from FRED DGS10 (1971-2026).
- MKT, SMB, HML before 1963-07 come from the Fama-French 3-factor daily file (the cached 5-factor
  file starts 1963-07); Mkt-RF is identical in both files on the overlap (max difference 0.0).
  SMB/HML from 1963-07 onward are the 5-factor versions, as pre-registered.
- The risk-free rate after the end of the French file (2026-09-30) is the FRED 3-month bill
  (DGS3MO / 252); it only affects MKT_SPY and RATES in 2026-10..11 (dashboard, not the tests).

### Addendum 2 (2026-12-03, written after the runs): implementation choices

None of these was made after seeing a test outcome; details in `docs/methods.md`.

- RATES on bond-market holidays (stocks open, no GSW curve): the zero's return is 0 that day and the
  next bond day carries the two-day move (163 days, 1971-2026). Found in an E1 timing trial, whose
  output was discarded before the full run.
- E4 PCA risk budgeting: after a three-month timing trial (run times only), Dykstra's alternating
  projections were replaced by an exact projection and the stopping rule set to "entropy gain below
  1e-7 over 10 iterations, at most 300". Same optimum on the trial month (ENB 5.9985 vs 5.9987).
- E2 robust PCA: principal component pursuit with tolerance 1e-6 and at most 300 iterations.
- E3 stock-level absorption ratio: membership on the first day of each 500-day window (section 1's
  window-universe rule).
- H1-s3 for the predictive density (M2): "within 0.01" applied as written, in nats per day.
- The Bayesian-FA results file was written with a header that missed one column for the four stock
  rows; it was repaired (`scripts/repair_bfa_csv.py`) without changing any value.
