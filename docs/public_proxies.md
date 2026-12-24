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

`scripts/validate_proxies.py` on the library rebuilt on 2026-12-24 with the corrected construction
(see the correction below; daily, from 2016-01-04 to the last day both series exist; table in
`results/tables/proxy_validation.csv`):

| Exposure | Local series | Candidate | corr | R² | Days | Verdict |
|---|---|---|---|---|---|---|
| Inflation | INFLATION (FRED T10YIE) | INFL_TSY | 1.000 | 1.000 | 2,760 | accepted |
| Energy | OIL (WTI futures, Yahoo) | OIL_EIA | 0.916 | 0.838 | 2,732 | accepted |
| Semiconductor demand | SEMIS (GICS basket) | SEMIS_EQ | 0.654 | 0.428 | 2,723 | fails |
| AI infrastructure | AI_INFRA (named basket) | HARDW_EQ | 0.701 | 0.492 | 2,723 | fails |
| AI infrastructure | AI_INFRA | TECHHW_EQ | 0.704 | 0.495 | 2,723 | fails (best) |
| Electricity demand | POWER (named basket) | UTIL_EQ | 0.154 | 0.024 | 2,723 | fails |
| Electricity demand | POWER | POWERHW_EQ | 0.523 | 0.274 | 2,723 | fails (best) |
| Growth | GROWTH (IWF - IWD) | GROWTH_BM | 0.823 | 0.677 | 2,723 | accepted |
| Growth | GROWTH | minus HML | 0.799 | 0.638 | 2,723 | passes, lower |

**Correction, 2026-12-24.** The local SEMIS, AI_INFRA and POWER baskets subtracted SPY's log return
from the mean of their members' simple returns, and GROWTH was the difference of IWF's and IWD's log
returns; two spin-off days in the stock panel were unadjusted (APTV 2026-04-01, SKYD 2026-10-14). Both
are fixed (`reports/REPORT.md`, "Corrections"), and the correlations were recomputed on the same inputs.
Old (the table published with the library of 2026-12-10) -> new: SEMIS_EQ 0.6544 -> 0.6540 (R² 0.4283
-> 0.4277), HARDW_EQ 0.7013 -> 0.7012 (0.4918 -> 0.4916), TECHHW_EQ 0.7041 -> 0.7036 (0.4957 ->
0.4950), UTIL_EQ 0.1544 -> 0.1544 (0.0239 -> 0.0238), POWERHW_EQ 0.5235 -> 0.5233 (0.2741 -> 0.2738),
GROWTH_BM 0.8227 -> 0.8228 (0.6768 -> 0.6770), minus HML 0.7985 -> 0.7986 (0.6377 -> 0.6377). No
verdict changes, and the accepted set is the same. The Inflation row's 2,750 -> 2,760 days is the data
refresh to 2026-12-23, not the correction; Energy is carried over unchanged.

What this means for the terminal:

- **Inflation**: INFL_TSY is the same series as FRED's T10YIE (both are the Treasury's 10-year nominal
  minus 10-year TIPS constant-maturity yield), so the stand-in is exact.
- **Energy**: the spot price tracks the front-month future closely (0.908 without 2020-04-20..22, the
  days around the negative settlement). The spot series has one extreme day: 2020-04-21, -51%, measured
  from the last positive price (18.31 on 2020-04-17) because the -36.98 print of 2020-04-20 is treated as
  missing. The energy-equity factor ENERGY_EQ (French "Oil" minus the market) stays in as well.
  On 2026-12-16 the futures series was retired (EIA stopped publishing futures prices after 2024-04-05,
  and Yahoo disallows scripts), and the local OIL became the spot series itself. The energy test can no
  longer be re-run, so `scripts/validate_proxies.py` carries the result above over unchanged.
- **Growth**: GROWTH_BM is accepted, but it correlates -0.93 with HML: in public data, growth is close to
  the mirror image of value, because both sides are sorted on book-to-market. Russell's growth index
  also uses analysts' growth forecasts and past sales growth, which no public-domain source provides.
  Read the GROWTH_BM and HML betas together, or untick one of them.
- **Semiconductor demand** and **AI infrastructure** stay local-only. SEMIS_EQ (French "Chips" minus
  the market) stays in the terminal as the industry factor it was before, under its industry name; it
  is not a stand-in for the semiconductor-demand basket (0.65). The French industries are value-weighted
  and defined by SIC codes ("Chips" also holds communication equipment and electronic components), while
  the local baskets are equal-weighted lists of named companies.
- **Electricity demand**: no equity stand-in passes (the utilities industry is mostly regulated
  utilities, which trade like bonds; the power basket is generators and grid builders). The terminal
  carries the EIA-861M sales growth instead, as a monthly macro proxy with its own regression.
- **Credit** stays local-only (no public-domain candidate, as stated above).
