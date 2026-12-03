# Data: sources, coverage, gaps

No data was downloaded for this project. `scripts/build_data.py` reads copies that other projects
on the author's machine had already fetched, and records each source file's SHA-256 in
`data/processed/manifest.json`. Set `HFD_SOURCES` to point at another folder that has the same
layout.

| Data | Source (as cached) | Span | Used for | In the repository? |
|---|---|---|---|---|
| CRSP daily and monthly stock file, S&P 500 ever-members, point-in-time membership, delisting returns | WRDS (via the statarb project's build) | 1962-01 .. 2024-12 | E1-E5 | No (licensed) |
| Fama-French 3 and 5 factors, momentum, daily | Ken French data library | 1926-07 .. 2026-09 | factor library, E3 target | No (rebuild) |
| 49 industry portfolios, daily, value-weighted; industry market caps | Ken French data library | 1926-07 .. 2026-09 | E3, E4 replication, sample | sample only (2016-2026) |
| Gurkaynak-Sack-Wright zero-coupon yields | Federal Reserve | 1961 (10y from 1971-08) .. 2026-11 | RATES | No |
| BAA10Y, T10YIE, DGS3MO | FRED | 1986 / 2003 / 1981 .. 2026-11 | CREDIT, INFLATION, risk-free after 2026-09 | No |
| SPY, IWF, IWD, WTI front-month | Yahoo (contagion-lab cache) | 1999/2000 .. 2026-11-12 | MKT_SPY, GROWTH, OIL | No |
| S&P 500 current/recent members' daily returns + GICS sub-industries | Yahoo + Wikipedia (statarb free panel) | 1995 .. 2026-11-12 | themes, GICS sector factors, C1, local sample | No |
| EIA-861M electricity retail sales | EIA (industrial-intelligence cache) | 2010 .. 2026-08 | ELEC_DEMAND_YOY (monthly, descriptive) | No |

## Known gaps and biases

- No CRSP after 2024-12-31, so the stock-level research ends there; industry-level work runs to
  2026-09-30.
- The GSW 10-year yield starts 1971-08-16 (pre-registration addendum 1): earlier identification
  windows go without RATES.
- Credit from 1986, inflation from 2003, growth from 2000: older windows simply do not have them.
- The Yahoo panel contains only stocks that are (or recently were) S&P 500 members, so anything
  built from it (the theme baskets, the GICS sector factors, case study C1) is survivorship-biased.
  It is used to describe present-day risk, never to backtest.
- AI_INFRA and POWER are named lists chosen with 2026 knowledge (hindsight). They are frozen in the
  pre-registration and in `hfd/factors.py`.
- Bond-market holidays (stock market open): the 10-year zero's price is unchanged, so RATES = -RF
  on those 163 days and the next bond day carries the two-day move.

## Rebuild

```
python scripts/build_data.py
```

writes `data/processed/` (factor library daily and monthly, 49 industries, market, GICS sectors, the
S&P panel subset, GICS table, manifest) and the samples.
