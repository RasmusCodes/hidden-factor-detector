# E4 - Does factor-based diversification improve realised risk?

Pre-registered (Q4). Script `scripts/run_e4_construction.py`, analysis `scripts/analyze.py e4`,
tables `results/tables/e4_*.csv`.

**Design.** Monthly rebalanced long-only books, 1964-01 to 2024-12 (stocks) and to 2026-09
(industries). Stocks: CRSP S&P 500 members with complete returns over the trailing 252 days
(400-505 names), 5% name cap and 30% Fama-French-12 sector cap for the optimised books. Risk model
for every optimised book: PCA with 5 factors plus specific variances from the trailing 252-day
sample covariance. Costs 10 bp per unit traded (25 bp in the high-cost check). Daily drifting
weights, delisting returns included, proceeds of delisted stocks in cash at the risk-free rate.

Strategies: EW equal weight; CW cap weight; MV minimum variance; ERC equal risk contribution;
**PRB** PCA risk budgeting (maximise the effective number of bets over PC1-PC5 + specific risk);
FC equal weight made neutral to the hidden factors PC2-PC5 (minimum tracking variance).

## Results, S&P 500 stocks 1964-2024

| | EW | CW | MV | ERC | PRB | FC |
|---|---|---|---|---|---|---|
| Volatility | 16.9% | 16.5% | 10.4% | 14.6% | 14.4% | 17.0% |
| Return (net, 10 bp) | 12.2% | 10.6% | 10.9% | 12.4% | 9.1% | 12.0% |
| Sharpe (net 10 bp) | 0.51 | 0.43 | 0.63 | 0.58 | 0.38 | 0.50 |
| Sharpe (net 25 bp) | 0.50 | 0.43 | 0.56 | 0.57 | 0.27 | 0.48 |
| Max drawdown | -60.7% | -54.7% | -34.2% | -55.6% | -46.7% | -59.6% |
| Daily CVaR 5% | -2.5% | -2.4% | -1.5% | -2.2% | -2.1% | -2.5% |
| Turnover per year | 0.8 | 0.1 | 4.4 | 1.2 | 10.4 | 1.9 |
| ENB ex ante / realised | 1.16 / 1.14 | 1.36 / 1.52 | 2.85 / 2.51 | 1.49 / 1.59 | 5.30 / 4.40 | 1.06 / 1.09 |
| PC1 share of variance (ex ante) | 97% | 93% | 56% | 90% | 30% | 99% |

| Test | Statistic (ln vol ratio) | 95% CI | p | Verdict |
|---|---|---|---|---|
| **H4** PRB vs EW | -0.160 (-14.8%) | [-0.220, -0.100] | < 0.0005 (Holm < 0.001) | **supported** |
| H4-s1 PRB vs ERC | -0.017 (-1.6%) | [-0.072, +0.041] | 0.27 | not supported |
| H4-s2 MV vs PRB | -0.321 (-27.4%) | [-0.355, -0.288] | < 0.0005 | supported (MV lower, as predicted) |
| H4-s3 FC vs EW | +0.006 (+0.6%) | [-0.004, +0.016] | 0.86 | not supported (max drawdown -59.6% vs -60.7%) |
| H4-s4 CW vs EW | -0.024 (-2.4%) | [-0.049, +0.002] | 0.03 | descriptive |

## Replication, 49 industries 1964-2026 (10% cap, no sector cap)

| | EW | CW | MV | ERC | PRB | FC |
|---|---|---|---|---|---|---|
| Volatility | 16.1% | 16.2% | 11.9% | 14.8% | 12.9% | 16.4% |
| Sharpe (net 10 bp) | 0.48 | 0.45 | 0.53 | 0.51 | 0.46 | 0.46 |
| Turnover per year | 0.4 | 0.5 | 2.1 | 0.6 | 3.9 | 1.7 |

PRB vs EW -20.0% (CI [-22.4%, -17.8%]); PRB vs ERC -12.7%; MV vs PRB -8.0%; FC vs EW +1.5% (FC
higher); all p < 0.001 except CW vs EW (+0.7%, p 0.77).

![strategies](figures/e4_strategies.png)

## By era (ln vol ratio)

| Era | Stocks PRB vs EW | Stocks PRB vs ERC | Stocks MV vs PRB | Industries PRB vs EW |
|---|---|---|---|---|
| A 1963-1979 | -0.112 | +0.109 | -0.445 | -0.161 |
| B 1980-1999 | **+0.061** (PRB riskier, p 0.001) | +0.165 | -0.422 | -0.139 |
| C 2000-2012 | -0.392 | -0.230 | -0.220 | -0.314 |
| D 2013-2024 | -0.158 | -0.046 | -0.225 | -0.228 |

On stocks, H4 is NOT period-robust under the pre-registered rule: 1980-1999 shows a significant
effect of the opposite sign. On industries it holds in every era.

## Reading

- Factor-based diversification lowers realised risk relative to naive diversification: the PCA
  risk-budgeted book is 15% (stocks) to 20% (industries) less volatile than equal weight, with
  shallower drawdowns. The mechanism is plain: equal weight carries 97% of its variance in the
  market factor, PRB cuts that to 30% by tilting to low-beta names and spreading risk into PC2-PC5.
- It is not the best way to reduce risk. Minimum variance is a further 27% (stocks) / 8%
  (industries) less volatile, and on stocks PRB is no less volatile than simple asset-level risk
  parity (-1.6%, not significant). Diversification across factors is not the same as minimising risk.
- It is expensive and fragile: the entropy objective is flat near its optimum, so the book jumps
  between near-equivalent solutions (10x turnover per year on stocks), net returns are the lowest
  of the six books, and in 1980-1999 it was riskier than equal weight on stocks.
- Removing exposure to the hidden factors PC2-PC5 from an equal-weight book does nothing for total
  risk (+0.6%): those factors carry little of an equal-weighted book's variance, which is almost
  all market risk. Hidden-factor neutrality matters for concentrated or tilted books (see the C1
  sample portfolio), not for broad ones.

## Correction, 2026-12-04: CRSP delisting returns

Re-run 2026-12-05. Until 2026-12-04 the CRSP daily panel these runs read booked CRSP's monthly
delisting return on the day after a stock's last trade. That return is measured from the last
month-end price, so the move from the month-end to the last trade, already in the daily returns, was
counted twice. The corrected panel books CRSP's daily delisting return (`crsp.dsedelist`), measured
from the last trade.

No changed day falls inside a formation window, so the target weights and the ex-ante numbers are
unchanged; what changes is the return booked when a held stock delists. The simulations and the
analysis were re-run on both panels. The archived panel reproduces every number above exactly; the
corrected panel changes these:

| Number | Published | Corrected |
|---|---|---|
| Return (net, 10 bp): CW, MV, PRB, FC | 10.6%, 10.9%, 9.1%, 12.0% | 10.5%, 10.7%, 9.0%, 11.9% |
| Sharpe (net 10 bp): MV, PRB, FC | 0.63, 0.38, 0.50 | 0.62, 0.37, 0.49 |
| Sharpe (net 25 bp): MV, ERC, PRB | 0.56, 0.57, 0.27 | 0.55, 0.56, 0.26 |
| Max drawdown: CW, MV, PRB | -54.7%, -34.2%, -46.7% | -54.8%, -34.7%, -46.6% |
| H4 PRB vs EW, 95% CI | [-0.220, -0.100] | [-0.219, -0.101] |
| H4-s2 MV vs PRB | -0.321 (-27.4%) | -0.321 (-27.5%) |
| By era, stocks MV vs PRB: A, C, D | -0.445, -0.220, -0.225 | -0.444, -0.221, -0.226 |
| By era, stocks PRB vs EW: B | +0.061 (p 0.001) | +0.060 (p 0.001) |

Everything else above is unchanged at the precision shown: every volatility, H4 itself (-0.160,
-14.8%), every p-value and verdict, and the industry results (Ken French data). No conclusion changes.

For the stocks these books held, the old booking mostly overstated the delisting-day return (typically
acquisitions, where the stock had risen between the month-end and its last trade), so all six books
lose a little return. Minimum variance loses most because its concentrated positions included several
of them. The largest changes were Time Warner on 2001-01-12 (+33.4% booked before, -2.1% now), Quaker
Oats on 2001-08-03 (+16.2%, 0.0%), Twitter on 2022-10-28 (+23.6%, +0.9%) and Anheuser-Busch on
2008-11-18 (+13.5%, +2.1%). The last falls inside minimum variance's 2007-12 to 2009-03 drawdown, which
deepens from -34.2% to -34.7%. On 2026-12-05 `results/` (tables and key numbers), the figures and
the web terminal's data bundle were regenerated from the corrected run; the body of this report keeps
the original numbers, and the table above gives the corrected ones.
