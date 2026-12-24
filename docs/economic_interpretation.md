# Economic interpretation: statistical components vs identified factors

## Two kinds of factors

- **Economically identified factors** are return series whose meaning is fixed before looking at
  the portfolio: the market, value, momentum, a 10-year Treasury, a credit-spread position, oil, a
  basket of AI-infrastructure stocks. A portfolio's exposure to them is a regression beta with a
  standard error, and a shock to them has a story ("rates up 100 bp").
- **Statistical components** are principal components (or factor-analysis factors) of the asset
  returns themselves. They are ordered by how much variance they explain, carry no name, and any
  rotation of them fits equally well. They describe what actually co-moved, including risks nobody
  thought to put in the factor list.

The detector keeps them apart and then asks how much of each statistical component the identified
factors explain (`exposures.identify_components`): the R^2 of each component on all identified
factors, its three largest standardised coefficients, its best single factor, and the canonical
correlations between the two spaces. A component with R^2 >= 0.5 is labelled *identified*, 0.2-0.5
*partly identified*, below 0.2 *latent*. Latent components are the "hidden factors".

## Reading the components

- **PC1** is the market in every one of 61 stock windows (mean R^2 0.98 on the factor set): all
  loadings positive, 17-36% of the variance of S&P 500 stocks depending on the decade (E1).
- **PC2 and PC3** are usually long-short style or industry contrasts: growth vs value, defensive vs
  cyclical, energy vs technology. They are partly identified (mean R^2 0.6 and 0.5) and change
  direction from year to year (E2), so read them in the current window, not as fixed labels.
- **PC4 and beyond** are mostly latent and individually unstable; their eigenvalues are close
  together, so they rotate into one another between samples (Davis-Kahan). Varimax rotation turns
  them into much more stable, interpretable factors (usually one industry each, E2).

## The factor library

| Factor | Construction (source) | From | Units |
|---|---|---|---|
| MKT, SMB, HML, RMW, CMA, MOM | Ken French data library | 1926 / 1963 | long-short return |
| MKT_SPY | SPY minus the risk-free rate (Yahoo to 2026-11-12, then Alpaca once its overlap test passed) | 1999 | excess return |
| GROWTH | IWF minus IWD (Russell 1000 Growth minus Value) | 2000 | return; corr -0.80 with HML |
| RATES | 10-year zero-coupon Treasury excess return from the Fed GSW curve | 1971 | -10% for +100 bp |
| INFLATION | 7 x daily change in the 10-year breakeven (FRED T10YIE) | 2003 | long TIPS / short nominal, duration 7 |
| CREDIT | -7 x daily change in Baa minus 10-year (FRED BAA10Y) | 1986 | spread position, positive = tightening |
| OIL | Cushing WTI spot price (EIA), the same series as OIL_EIA; until 2026-12-16 the Yahoo front-month futures, retired because no allowed source continues them | 1986 | return |
| ENERGY_EQ, SEMIS_EQ | FF49 Oil and Chips industries minus the market | 1926 | return |
| SEMIS | GICS semiconductors + equipment, current S&P 500 members, EW minus SPY | 1999 | return |
| AI_INFRA | 16 named data-centre hardware / network / storage / facility stocks, EW minus SPY | 1999 | return |
| POWER | 10 named merchant-power and grid-equipment stocks, EW minus SPY | 1999 | return |

MKT_SPY, GROWTH and the baskets are daily simple returns, like the stock returns they explain.
Correction, 2026-12-24: until then SPY, IWF and IWD entered them as log returns, which gave the
baskets and sector factors a spurious drift of about +1.85 points a year and MKT_SPY one of about
-1.85 (`reports/REPORT.md`, "Corrections").

Macro series are converted to return units with a duration, so every beta reads the same way
(return of the asset per unit return of the factor), shocks can be compounded over an episode, and
the factors can sit in one regression. The theme baskets (SEMIS, AI_INFRA, POWER) use today's S&P
500 members and, for the named ones, a list chosen in 2026: they are good descriptions of present-day
exposure and poor histories of the theme's past returns (survivorship and hindsight).

## Hidden factors beyond the sector classification

The central question ("what am I exposed to beyond the obvious sectors?") is answered by residual
PCA (`exposures.residual_pca`): regress every asset on the market and on sector factors, then look
for common structure in what is left. Eigenvalues of the residual correlation matrix above the
Marchenko-Pastur edge are shared risks that the sector classification misses. For each residual
component the detector reports:

- its largest positive and negative loadings with their sectors, and how many sectors the top
  20-30 come from (`group_spread`): a component spanning several sectors is a cross-sector theme;
- the portfolio's exposure to it by sector (`overlap_table`): same-sign exposure in several
  sectors means the sector diversification is not diversifying that risk;
- whether any identified factor explains it.

Example (C1, 2023-2026): after market and sector factors, the second residual component of S&P 500
returns is the AI power build-out (VRT, PWR, VST, EME, ETN, CEG, GE, NRG...) mixed with momentum
winners in other sectors. A 20-stock portfolio spread over nine sectors had a POWER beta of 0.27
(t = 17) and the same-sign exposure to that component in Industrials, Utilities, Real Estate and IT.

**Pitfall: sector factors built from the same few assets.** If the sector factors are averages of
the very assets being analysed, they absorb part of any theme concentrated in a sector, and the
residuals of a sector's members are forced to sum to about zero, which creates negative
correlations whose eigenvalues exceed the Marchenko-Pastur edge. With six assets per sector this
alone pushed a residual eigenvalue over the edge on pure-noise test data
(`tests/test_portfolio.py`). Use sector factors from a broader universe when available (the
dashboard uses GICS sector baskets of all current S&P 500 members for stocks); otherwise read the
count of residual components as an upper bound.

## Risk decomposition

- Identified factors: with exposures x = B'w and factor covariance Omega, factor k contributes
  x_k (Omega x)_k and the specific part is sum w_i^2 d_i (Euler allocation; contributions can be
  negative when factors hedge each other).
- Statistical components: with Sigma = V Lambda V' + D, principal factor j contributes
  lambda_j (v_j'w)^2 with no cross terms. The effective number of bets is exp(entropy) of these
  shares: 1 when one source carries all the risk, k + 1 when the buckets are equal (Meucci 2009).
  An equal-weighted S&P 500 book has ENB about 1.2 (97% of its variance in PC1), so "500 names" is
  not 500 bets.

## Dynamics

Exposures move: rolling-window betas show it with noise, Kalman random-walk betas give a smoothed
path whose speed is estimated from the data, and a Chow-type Wald test checks a specific break
date. Concentration is tracked with the average correlation, PC1's share of variance, the
absorption ratio and the portfolio's own PC1 share and ENB. Correlation breakdowns are Jennrich
tests of equal correlation matrices between consecutive windows. A *new* latent exposure shows up
as a rising correlation between a residual component and a theme, or as residual eigenvalues
appearing above the edge (`dynamics.emerging_factors`); in C1 the correlation flagged the AI
theme from 2021 onwards while the count of significant residual components stayed flat.

## What the research says (details in `reports/`)

1. Meaningful factors: 1-2 by the strictest criteria, 7-9 by random-matrix and permutation tests,
   about 13 for unconstrained minimum-variance risk; only about 3 of the top 10 are economically
   identified, and the count rose over the decades.
2. Stability: PC1 is fixed, PC3+ are not; the subspace drifts over years; rotate before you read.
3. Drawdowns: concentration measures add a statistically detectable but economically tiny amount
   of information beyond trailing volatility.
4. Diversification: spreading risk across principal factors lowers volatility vs equal weight
   (-15% to -20%), but minimum variance does better, risk parity does as well on stocks, and the
   book trades a lot.
5. Sample period: the factor structure strengthened over time; most conclusions hold in every era,
   the stock-level factor-diversification gain did not in 1980-1999.
