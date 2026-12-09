# Public proxies for the web terminal

The web terminal can only ship data that may be redistributed. Several exposures in the local
dashboard come from data that may not: Yahoo prices (growth, oil, the theme baskets) and FRED copies
of Moody's and other series (credit, inflation). This note fixes, before any correlation was
computed (written 2026-12-09), which public-domain or freely redistributable series may stand in for
each of them, and how a stand-in is accepted.

## Rule

A public candidate stands in for a local exposure when its daily correlation with the local series is
at least 0.71 in absolute value (R² ≥ 0.5) from 2016-01-04, the first day of the terminal's sample,
to the last day both series exist. This is the same bar the dashboard uses to call a statistical
component "identified". When more than one candidate passes, the one with the highest absolute
correlation is shipped. When none passes, the exposure stays local-only and the terminal says so,
quoting the best candidate's correlation. Candidates that fail are not shipped under another name.

The accepted set is fixed in code (`hfd.factors.WEB_FACTORS`) and does not change when a data refresh
moves a correlation; `scripts/validate_proxies.py` re-computes the numbers.

## Candidates

| Exposure (local factor, source) | Public candidates, in order |
|---|---|
| Inflation (INFLATION: 7 x daily change in FRED T10YIE) | INFL_TSY: 7 x daily change in the Treasury 10-year breakeven, nominal par yield minus TIPS real par yield (U.S. Treasury) |
| Energy (OIL: WTI front-month futures, Yahoo) | OIL_EIA: daily return of the Cushing WTI spot price (EIA) |
| Semiconductor demand (SEMIS: GICS semiconductor stocks minus SPY, Yahoo) | SEMIS_EQ: Ken French 49-industry "Chips" minus the market |
| AI infrastructure (AI_INFRA: 16 named stocks minus SPY, Yahoo) | (a) HARDW_EQ: French "Hardw" minus the market; (b) TECHHW_EQ: the average of French "Chips" and "Hardw" minus the market |
| Electricity demand (POWER: 10 named power and grid stocks minus SPY, Yahoo) | (a) UTIL_EQ: French "Util" minus the market; (b) POWERHW_EQ: the average of French "Util" and "ElcEq" minus the market |
| Growth (GROWTH: Russell 1000 Growth minus Value ETFs, IWF - IWD, Yahoo) | (a) GROWTH_BM: French big low book-to-market minus big high book-to-market (6 size/book-to-market portfolios); (b) minus HML |
| Credit (CREDIT: Moody's Baa minus 10-year Treasury, FRED BAA10Y) | none: there is no public-domain daily corporate bond spread (Moody's and ICE BofA series are copyrighted; the Federal Reserve's commercial-paper rates measure money-market funding, not corporate bond credit) |

Electricity demand also gets a direct macro measure whatever the equity test shows: US retail
electricity sales from EIA-861M (public domain), as 12-month growth. It is monthly and not a traded
return, so the terminal estimates its exposure in a separate monthly regression of the portfolio's
excess return on the market and the monthly change in that growth rate.

## Results

Filled in after the run of `scripts/validate_proxies.py`.
