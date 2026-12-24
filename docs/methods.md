# Methods and implementation notes

The research design is fixed in `reports/00_preregistration.md` (committed before any experiment
code). This file records how it was implemented and every choice that the pre-registration left
open. None of these choices was made after seeing an outcome; where an implementation change was
made after a trial run, the trial measured run time, not results.

## Common

- Returns: CRSP daily total returns (`panel_tr`, delisting returns booked on the day after the last
  trade). Window universe: S&P 500 members on the first trading day of the window with no missing
  return inside it.
- All decompositions use `hfd.linalg`. Where only leading eigenpairs enter a statistic, the
  subspace-iteration solver `top_eigh` is used with a residual tolerance of 1e-10 x lambda_1; it
  agrees with the full solver to numerical precision (tested).
- Newey-West standard errors use Bartlett weights; Holm-Bonferroni across H1-H4.

## E1 (number of factors)

- Covariance models k = 0..30 from the top 30 eigenpairs of the estimation-window covariance;
  specific variances diag(S) minus the common part (floored at 1e-12 x mean variance).
- The MP-count model uses the correlation-matrix count (capped at 30) as k in the covariance model.
- M3 (long-only minimum variance, 5% cap) is solved by the ADMM QP (`hfd.qp.solve_qp_lowrank`);
  all 1,891 problems reported "solved".
- Parallel analysis: 20 column-wise permutations per window, counting leading eigenvalues above the
  95th percentile (search up to 60 components).
- H1-s3 for M2 (log density, nats per day) uses "within 0.01 of the maximum" as written.

## E2 (stability)

- Component and subspace similarities on the stocks common to both windows; PCA of the correlation
  matrix in each window separately on that common set.
- Matching: Hungarian algorithm on |cos| (scipy's `linear_sum_assignment`).
- Varimax: top-5 correlation loadings, Kaiser normalisation, then matched within the five.
- Robust PCA: principal component pursuit with lambda = 1/sqrt(max(T, N)), tolerance 1e-6, at most
  300 iterations; similarity of the top-5 right singular vectors of the centred low-rank part.
- Same-structure benchmark: two independent Gaussian samples of size T drawn from window a's own
  correlation matrix as G Z / sqrt(T - 1), G standard normal T x T (exact covariance even when N > T).

## E3 (drawdowns)

- Absorption ratio every trading day for the 49 industries (industries with complete data in the
  500-day window; n = round(N/5)) and every 5th day for CRSP stocks (membership on the window's
  first day, complete data); the 15- and 252-day averages use the last 3 and 50 values for the
  stock version.
- Loss target: minus the maximum drawdown inside the calendar month, measured from the previous
  month-end close (0 if the month never fell below it).
- Forecasts: OLS refitted every month on all earlier (predictor, next-month loss) pairs, first
  forecast 1950-01 (industries) / 1980-01 (stocks), at least 60 training months.
- Events: losses above the 90th percentile of the training losses; logistic regression by IRLS.

## E4 (construction)

- Rebalance at the last trading day of each month; eligible = CRSP monthly member, alive, positive
  market cap, complete daily returns over the trailing 252 days.
- MV and FC: ADMM QP with the factor structure (diagonal + low rank, Woodbury solves).
- ERC: cyclical coordinate descent on min 1/2 y'Sigma y - sum b_i log y_i; if the result breaks a cap
  (41 of 732 months on stocks, 29 of 753 on industries), it is projected onto the feasible set.
- PRB: projected gradient ascent on the entropy of the six risk buckets with Armijo backtracking.
  The projection onto {budget, 0 <= w <= 5%, sector <= 30%} is exact (KKT thresholds per sector plus
  one global threshold, by bisection). A start stops when the entropy gained over 10 iterations is
  below 1e-7 or after 300 iterations; the best of the three starts (EW, inverse volatility, ERC) is
  kept. (Before the full run, a timing trial on three months showed Dykstra's alternating
  projections taking up to 190 s per month; they were replaced by the exact projection, which
  reached the same optimum to within 0.0002 of ENB.)
- FC: zero exposure to PC2..PCk was feasible in every month on stocks; on industries one month used
  the pre-registered fallback.
- High-cost (25 bp) returns are recomputed from gross returns and turnover (costs do not change the
  drifted weights).
- Realised ENB (descriptive): formation-time eigenvectors, holding-month realised variances of the
  principal-factor returns and of the portfolio's specific return (cross-covariances ignored).

## C1 (case study)

- Sector factors: equal-weighted returns of the window universe's members of each GICS sector
  minus SPY, as pre-registered. They contain the stocks being analysed (see the pitfall in
  `economic_interpretation.md`); with 20-80 names per sector the effect on correlations is small.
- All returns are simple returns, SPY's included. Correction, 2026-12-24: the published run
  subtracted SPY's log return (the local factor library's definition at the time); C1 was rerun with
  simple returns, and the changed numbers are listed in `reports/C1_ai_factor_case.md`.
- Exploratory timeline: rolling 252-day windows every 63 days with the GICS sector factors of all
  current members (`gics_sectors_daily.parquet`).

## Run times (this laptop, CPU shared with other jobs)

Wall-clock times while other heavy jobs shared the CPU: E1 about 30 min (61 windows, 20
permutations each); E2 about 12 h, dominated by robust PCA on the adjacent-year pairs; E3 about
2 h (mostly the CRSP absorption ratio); E4 about 10 h for stocks and 1.5 h for industries; Bayesian
FA about 20 min; C1 about 2 min. Every run checkpoints per window or month and resumes after an
interruption.
