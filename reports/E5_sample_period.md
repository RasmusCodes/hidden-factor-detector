# E5 - How sensitive are the results to the sample period?

Pre-registered (Q5). Era statistics come from the primary runs (`results/tables/*_by_era.csv`);
window-length variants are separate runs of the same scripts (`--est-years 1|5`, `--half`,
`--cov-days 504`, `--k 3|10`, and the 250-day absorption ratio in E3).

**Rule (pre-registered).** A conclusion is period-robust if its point estimate has the same sign in
at least 3 of the 4 eras (A 1963-79, B 1980-99, C 2000-12, D 2013-24) and no era shows a
significant (p < 0.05) effect of the opposite sign. Prediction: H1, H2 and H4 period-robust.

## Era by era

| Statistic | A 1963-79 | B 1980-99 | C 2000-12 | D 2013-24 | Period-robust? |
|---|---|---|---|---|---|
| H1 ln(vol k=5 / vol k=1) | -0.028 (t -2.0) | -0.038 (-1.4) | -0.126 (-5.7) | -0.131 (-3.0) | **yes** |
| H1-s1 ln(vol k=MP / vol k=5) | -0.002 (-0.6) | -0.035 (-2.0) | -0.051 (-1.8) | -0.073 (-3.2) | yes |
| H2 S5(gap 1) - S5(gap 5) | +0.027 (3.5) | +0.060 (2.9) | +0.102 (7.3) | +0.104 (4.5) | **yes** |
| H2-s1 Davis-Kahan Spearman | 0.52 | 0.46 | 0.58 | 0.68 | yes |
| H2-s2 varimax gain | +0.31 | +0.26 | +0.25 | +0.19 | yes |
| H3 Clark-West t (industries) | 0.19 | 0.97 | 0.12 | 1.32 | yes by sign, significant in no era |
| H3 OOS R^2 vs base | -1.6% | +0.2% | -0.5% | +1.0% | (mixed) |
| H3-s1 Clark-West t (stocks) | - | -1.3 | -0.7 | -0.7 | consistently null |
| H4 ln(vol PRB / vol EW), stocks | -0.112 | **+0.061 (p 0.001)** | -0.392 | -0.158 | **no** |
| H4 industries | -0.161 | -0.139 | -0.314 | -0.228 | yes |
| H4-s1 ln(vol PRB / vol ERC), stocks | +0.109 | +0.165 | -0.230 | -0.046 | no (sign flips in 2000) |
| H4-s1 industries | -0.058 | -0.074 | -0.217 | -0.144 | yes |
| H4-s2 ln(vol MV / vol PRB), stocks | -0.445 | -0.422 | -0.220 | -0.225 | yes |

Prediction: H1 and H2 hold; H4 fails on stocks (1980-1999 has a significant opposite effect) and
holds on industries.

## Window length

| Variant | Result |
|---|---|
| E1, 1-year estimation windows | H1 -0.082 (t -4.85); k=MP vs k=5 -0.018 (t -2.6); median MP 5; practical k 13 (GMV), 4 (long-only), 6 (density) |
| E1, 2-year (primary) | H1 -0.073 (t -4.28); MP vs 5 -0.037 (t -3.2); median MP 7; practical k 13 / 7 / 9 |
| E1, 5-year estimation windows | H1 -0.048 (t -2.74); MP vs 5 -0.053 (t -3.0); median MP 9; practical k 15 / 10 / 10 |
| E2, half-year windows (gap 1 vs 10 half-years) | +0.054 (t 4.76); adjacent S5 0.41 (0.495 with years) |
| E3, 250-day absorption-ratio window | Clark-West t 2.59 (p 0.005), OOS R^2 +0.64%; positive in all eras (t 0.7-1.7) |
| E4, 504-day covariance | PRB vs EW -0.116 (-11%); PRB vs ERC +0.011 (n.s.); MV vs PRB -0.339; 1980-99 reversal again significant (+0.106) |
| E4, k = 3 | PRB vs EW -0.124; PRB vs ERC +0.023 (n.s.); 1980-99 +0.030 (n.s.) |
| E4, k = 10 | PRB vs EW -0.170; PRB vs ERC -0.029 (p 0.14); 1980-99 +0.027 (n.s.) |

## Reading

- The factor structure itself changed: PC1's share of stock variance doubled from 17% (1963-79) to
  36% (2013-24), the random-matrix count rose from 5.5 to 10, and the number of factors worth using
  in an unconstrained risk model rose from 2 to 22. Results that depend on "how many factors" must
  be stated with their period.
- Longer estimation windows detect more factors and make more of them useful (median MP 5 -> 7 -> 9
  for 1-, 2- and 5-year windows), as random-matrix theory predicts: the noise edge falls as T grows.
- Component instability and the drift of the factor subspace are present in every era, with any
  window length; the stability of the top subspace has risen since 2000.
- The drawdown signal is weak in every era and never significant on its own; with the 250-day
  window it is somewhat stronger.
- PCA risk budgeting beats equal weight on volatility under every window length and k, but on
  stocks not in 1980-1999, and its advantage over asset-level risk parity flips sign around 2000.
  Minimum variance stays the lowest-volatility book in every era.

## Correction, 2026-12-04: CRSP delisting returns

Re-run 2026-12-05 on the corrected CRSP panel (daily instead of monthly delisting returns; see the
correction at the end of [E4](E4_diversification.md)). Numbers above that change:

| Number | Published | Corrected |
|---|---|---|
| H4 stocks, era B | +0.061 (p 0.001) | +0.060 (p 0.001) |
| H4-s2 stocks, eras A, C, D | -0.445, -0.220, -0.225 | -0.444, -0.221, -0.226 |
| E4 with 504-day covariance, PRB vs ERC | +0.011 (n.s.) | +0.012 (n.s.) |

Every period-robustness verdict is unchanged. E1, E2 and the stock-level E3 test (H3-s1) also read
the panel, but their numbers move only beyond the precision the reports show (for example H2's t
4.930 -> 4.932 and H3-s1's Clark-West t -1.607 -> -1.613), so those reports and the summary stand as
written.
