# CSV formats

The dashboard (and `hfd.io`) reads two files and an optional third. Separators are detected
automatically (comma, semicolon, tab); thousands separators and `%` signs are handled.

## 1. Returns (or prices)

Wide format, one column per asset:

```
date,AAPL,MSFT,XOM
2024-01-02,0.0012,-0.0031,0.0104
2024-01-03,-0.0075,0.0008,0.0021
```

or long format, one row per asset and date (columns named date / ticker (or asset, symbol) /
return (or ret, price, close, adj_close)):

```
date,ticker,return
2024-01-02,AAPL,0.0012
2024-01-02,MSFT,-0.0031
```

- Values can be simple returns in decimals, returns in percent (detected when the median absolute
  value is above 5% and extreme values exceed 150%; the report says so) or price levels (detected
  when all values are positive with a median above 1.5; converted to returns, first date dropped).
  Override the guess with "Values are" in the sidebar.
- Frequency (daily, weekly, monthly) is inferred from the median gap between dates; annualisation
  and the factor library follow it (factors are compounded to weekly or monthly returns).
- Rows with unreadable dates and duplicate dates are dropped (reported); assets with fewer than 20
  observations are dropped; assets missing more than 20% of returns are flagged.

## 2. Holdings

An asset column (ticker / asset / symbol / name / security / id / permno / isin / cusip) and one of:

- `weight` (decimal, or percent if the column sums to 50-150 or has `%` signs);
- `value` / `market_value` / `mv` / `amount` / `position`;
- `quantity` (or `shares`, `qty`, `units`) and `price`.

Optional `sector` (or industry / group / gics / asset_class). Weights are rescaled to sum to one
(reported if they did not); negative weights (shorts) are allowed; duplicate assets are summed.

```
ticker,weight,sector
NVDA,0.05,Information Technology
VST,0.05,Utilities
```

Holdings without a return series are dropped and the rest renormalised (reported, with the weight
that was lost). Return series that are not held stay in the statistical universe: principal
components are estimated on all of them, and the portfolio is decomposed on those components.

## 3. Optional asset groups

`asset,group` for assets you do not hold (so that residual analysis can use sector factors for the
whole universe). The industry sample ships one: `samples/industries49_groups.csv`.

## Samples

- `samples/industries49_returns.csv` + `industries49_holdings.csv` + `industries49_groups.csv`:
  Ken French 49 value-weighted industry portfolios, daily 2016-01..2026-09, a 12-industry holding.
- `data/samples_local/sp500_stocks_*.csv` (built by `scripts/build_data.py`, not in the repository
  because it is derived from Yahoo data): 20 S&P 500 stocks across nine sectors, 2019-2026.
