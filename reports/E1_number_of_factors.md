# E1 - How many factors are meaningful?

Pre-registered in `00_preregistration.md` (Q1). Script `scripts/run_e1_nfactors.py`, analysis
`scripts/analyze.py e1`, tables `results/tables/e1_*.csv`.

**Data.** CRSP daily total returns of S&P 500 members (point-in-time membership, delisting returns
included). 61 estimation windows of two calendar years [Y, Y+1], Y = 1962..2022, each followed by
an evaluation year Y+2 (1964..2024). Window universe: members on the first day with complete
returns over the window, N = 400-490 (median 480), T = 501-506 days. In the evaluation year,
stocks without complete returns are dropped for every k alike (median 6 per year).

## Pre-registered results

| Hypothesis | Prediction | Result | Verdict |
|---|---|---|---|
| **H1** k = 5 gives lower out-of-sample GMV volatility than k = 1 | supported | mean ln(vol5/vol1) = -0.073 (-7.0%), t = -4.28, Holm p = 7e-5; k = 5 better in 64% of years; mean vol 10.3% vs 11.2% | **supported** |
| H1-s1 k = MP count vs k = 5 | no significant difference (< 2%) | k = MP (median 7) is 3.6% lower, t = -3.21, p = 0.002 | prediction failed |
| H1-s2 the k minimising mean ln vol lies in [3, 20] | yes | minimum at k = 29; profile flat beyond ~13 (every k from 13 to 30 within 1% of the minimum, from 15 within 0.6%) | prediction failed |
| H1-s3 practical k (within 0.01 of the best) | descriptive | GMV 13; long-only min var 7 (best 23); predictive density 9 (best 9) | - |
| H1-s4 criteria disagree: ER, GR <= 2, MP >= 8, Kaiser >= MP | as stated | medians ER 1, GR 1, Bai-Ng ICp2 2, Onatski 2, MP 7, parallel analysis 9, Kaiser 124 | 3 of 4 hold (MP 7, not >= 8) |
| H1-s5 PC1 R^2 >= 0.9 on F_long in every window; identified PCs < MP count | as stated | PC1 R^2 >= 0.9 in 60 of 61 windows (minimum 0.8996); median 3 identified PCs vs median MP 7 | PC1 part misses by 0.0004 in one window; second part holds |

![k profile](figures/e1_k_profile.png)

Mean out-of-sample volatility relative to the one-factor model: the diagonal model (k = 0) is 23%
worse; 5 factors -7%; 10 factors -11%; 15-30 factors -13%. For a long-only, 5%-capped
minimum-variance book the gains stop after about 7 factors (-4.6%) and level off at -5.4%.

## By era (evaluation year)

| Era | Years | H1 ln(vol5/vol1) | t | H1-s1 ln(volMP/vol5) | t | practical k | median MP | median PA | median Bai-Ng | PC1 share |
|---|---|---|---|---|---|---|---|---|---|---|
| A 1963-1979 | 16 | -0.028 | -2.0 | -0.002 | -0.6 | 2 | 5.5 | 7.5 | 1 | 17% |
| B 1980-1999 | 20 | -0.038 | -1.4 | -0.035 | -2.0 | 12 | 6 | 7 | 2 | 21% |
| C 2000-2012 | 13 | -0.126 | -5.7 | -0.051 | -1.8 | 13 | 9 | 11 | 6 | 31% |
| D 2013-2024 | 12 | -0.131 | -3.0 | -0.073 | -3.2 | 22 | 10 | 12 | 7 | 36% |

![criteria over time](figures/e1_criteria.png)

## Bayesian factor analysis (secondary, descriptive)

Multiplicative gamma process prior, 25 columns, 3,000 Gibbs draws; effective number = columns with
more than 1% of the posterior loading variance.

| Universe | Windows | median effective k (range) | median MP count in the same windows |
|---|---|---|---|
| 49 industries | 61 | 7 (3-14) | 2 |
| 100 random stocks | 4 (1972, 1990, 2006, 2018) | 13 (10-13) | 3.5 |

The shrinkage prior keeps many more columns than the random-matrix edge. With standardised data
and N/T around 0.1-0.2, a column that carries 1% of the loading variance is weak but real
co-movement (sub-industry clusters), so the 1% rule counts factors that are statistically
present but individually tiny.

## Reading

- "How many factors" has no single answer; it depends on the job. Formal criteria range from 1
  (eigenvalue ratio, growth ratio: the market dominates every spectrum) to 2 (Bai-Ng, Onatski), 7
  (Marchenko-Pastur), 9 (parallel analysis) and 7-13 (Bayesian shrinkage). Kaiser's rule (124) is
  useless at this N/T.
- For risk forecasting, factors well beyond the formally "significant" ones still help an
  unconstrained minimum-variance portfolio (up to ~13-15), because the residual structure that
  is individually below the noise edge is still common across stocks (industries). Long-only
  constraints act as their own shrinkage, so 5-7 factors capture almost all of the gain.
- Only about 3 of the top 10 components are economically identified (R^2 >= 0.5 on market, size,
  value, profitability, investment, momentum, rates, energy and semiconductor factors). PC1 is
  the market in every window (mean R^2 0.98); PC2 and PC3 are partly identified (mean R^2 0.62 and
  0.54: style and industry tilts); from PC4 on the components are latent (R^2 0.43 falling to 0.10).
- The structure got richer over time: the MP count, the parallel-analysis count, the practical k
  and the share of variance in PC1 all rose from the 1960s-70s to 2013-2024.

## Caveats

S&P 500 members only (large caps); complete-data windows (stocks that delist inside the estimation
window are excluded; in the evaluation year they are dropped for every k alike). Daily data, so
asynchronous trading slightly weakens measured co-movement early in the sample. H1-s3's "within
0.01" for the predictive density (M2, nats per day) was applied as written; on that scale it is a
very tight band.
