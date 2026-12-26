# Data: sources, coverage, gaps

Two kinds of data feed the factor library:

- **Public sources**, downloaded by `scripts/refresh_data.py` (module `hfd.sources`) into
  `data/raw/public`. Each one's robots.txt allows these paths (checked 2026-12-09). Requests carry a
  generic User-Agent. One public source needs a key: EIA's API v2, which the electricity series uses
  once its match test has passed (`hfd.eia_api`). It needs the user's free key, `EIA_API_KEY` (README,
  "EIA key").
- **Local-only data**, never redistributed: caches that sibling projects on the author's machine fetched
  earlier (CRSP via WRDS, read in place; Yahoo, copied once into `data/raw/local/yahoo_frozen`) and
  Alpaca prices downloaded with the user's own key (`data/raw/local/alpaca`). Set `HFD_SOURCES` to
  point at another folder with the same layout as the sibling projects.

`hfd.build.build` (run by the refresh, or alone by `scripts/build_data.py`) writes `data/processed/`
and `data/processed/manifest.json`: every source file with its SHA-256, end date and download status,
`series_end` (one row per source with its last observation; shown in the dashboard and the web
terminal), each factor's first and last date, and the checks below.

## Public sources (build of 2026-12-14)

| Data | Source and file | Span | Feeds | In the repository? |
|---|---|---|---|---|
| Fama-French 3 and 5 factors, momentum, daily | [Ken French data library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html) zips | 1926-07 .. 2026-10-30 | MKT, SMB, HML, RMW, CMA, MOM, RF | No (refresh downloads it) |
| 49 industry portfolios, daily, value-weighted | same | 1926-07 .. 2026-10-30 | E3, sample, industry factors (ENERGY_EQ, SEMIS_EQ and the failed candidates) | sample only (2016 on) |
| 6 size x book-to-market portfolios, daily | same | 1926-07 .. 2026-10-30 | GROWTH_BM (big low-B/M minus big high-B/M) | No |
| Gurkaynak-Sack-Wright zero-coupon yields | [Federal Reserve](https://www.federalreserve.gov/data/nominal-yield-curve.htm) `feds200628.csv` | 10y from 1971-08 .. 2026-12-04 | RATES | No |
| Daily par yield curve, nominal and real (TIPS) | [U.S. Treasury](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics), one CSV per year from 2003 | 2003-01 .. 2026-12-11 | INFL_TSY (10y nominal minus 10y real); RF after the French data (3-month bill) | No |
| Cushing WTI spot price, daily | [EIA](https://www.eia.gov/dnav/pet/hist/RWTCD.htm) `RWTCd.xls` | 1986-01 .. 2026-12-08 | OIL_EIA, and OIL in the local library | No |
| Retail electricity sales by state, monthly | [EIA-861M](https://www.eia.gov/electricity/data/eia861m/) `sales_revenue.xlsx`; after the match test below has passed, the same data from EIA's API v2 (route `electricity/retail-sales`, free key) | 2010-01 .. 2026-09 (file) | electricity demand: 12-month log growth of US sales and its monthly change ("news") | No |
| BAA10Y, T10YIE, DGS3MO | FRED (answers intermittently; a failed fetch keeps the previous copy, and contagion-lab's copy is used if it ends later) | 1986 / 2003 / 1981 .. 2026-12-10 | CREDIT, INFLATION (local only) | No |
| S&P 500 constituents (ticker, GICS sector and sub-industry) and index changes | Wikipedia article pages `List_of_S&P_500_companies` and `Historical_components_of_the_S&P_500` (only /wiki/ pages: robots.txt disallows /w/ and /api/ and is checked before each download; `hfd.membership`) | as of the download | which stocks make up the GICS sector factors, SEMIS and the local panel | No |

Membership: the constituents table is the membership; a change from the last 30 days that has taken
effect but is not in the table yet is applied on top, and a future change is pending (its joiner is
downloaded from Alpaca beforehand, so its history is ready). In December 2026 that means SN and RKT
in, AES and TECH out (both acquired), and LNG and ROIV in for ARE and MOS on 2026-12-21. A joiner
without a GICS label stays out of the sector factors until the table lists it. When the pages are
missing or no longer parse, the build falls back to the frozen labels of 2026-11-12. The sector
factors use today's members over their whole history (see the survivorship note below), so a
membership change revises their past values: dropping AES and TECH moved G:Utilities by up to 1.8 and
G:Health Care by up to 0.4 percentage points on a day. Each refresh records these revisions in the
manifest (`checks.revision_vs_previous`) and warns above 1 point.

The Ken French library is updated once a month, a few weeks after the month closes; the daily
trading calendar is the French calendar, extended past the last French day with weekdays minus the
regular NYSE holidays (`hfd.sources.nyse_days`; unscheduled closures are not known there).

**Electricity sales, file or API.** Since the run of 2026-12-24, www.eia.gov refuses the EIA-861M file
download (HTTP 403). The last download that worked was on 2026-12-17, and it was unchanged from the
copy of 2026-12-10, so with the file the series ends at 2026-09. EIA's API v2 serves the same survey
data with a free key.

- **The match test:** [eia_api_rule.md](eia_api_rule.md) (rule `eia-api-match-v1`, committed before
  any request to the API) decides whether the API replaces the file. The API's sum over the 50 states
  and DC (all sectors, million kWh x 1,000 = MWh) must match the stored file in every month from
  2010-01 to 2026-09. The bar is 0.1% in the 192 months the file marks Final and 2% in its 9
  Preliminary months (2026-01 to 2026-09), which EIA revises.
- **Retried weekly:** the first attempt, on 2026-12-27, was refused (HTTP 403), so the test has no
  result yet. While that lasts and the key is set, each weekly refresh makes one attempt, sending each
  request once (the rule's "Weekly retry" note). No result (refused, or a download or parse error)
  keeps the file, and the next week's run tries again. A pass switches to the API in the same run; a
  fail is recorded and keeps the file for good.
- **On a pass:** the refresh downloads every month from 2010-01 from the API whenever the key is set,
  and no longer downloads the file. Each download is checked before it replaces the stored copy
  (`data/raw/public/eia/retail_sales_api.csv`): the units, all 51 states in every month, and numeric
  values. A failed or rejected download keeps the previous copy.
- **Without a key, before a pass, or on a fail:** the refresh downloads the file as before, and a
  failed download keeps the previous copy. After a pass, a run without the key keeps the stored API
  copy. In every case the log says why the API was not used.
- **In the manifest:** `sources.eia_861m.via` and `electricity_source` say which source the build
  used. `electricity_source.match_attempts` lists every attempt at the match test: its time, how it
  ran, its outcome, the number of requests and a short reason, never the key or a URL.

## Local-only sources

| Data | Source | Span | Used for |
|---|---|---|---|
| CRSP daily and monthly stock file, S&P 500 ever-members, point-in-time membership, delisting returns | WRDS (via the statarb project's build) | 1962-01 .. 2024-12 | E1-E5 (licensed) |
| SPY, IWF, IWD (stored as log returns of the adjusted close; the build converts them to simple returns, exp(r) - 1) | Yahoo (contagion-lab cache), copied to `data/raw/local/yahoo_frozen`; then Alpaca | 1999/2000 .. 2026-11-12, then Alpaca | MKT_SPY, GROWTH, and SPY in every basket and sector factor |
| S&P 500 current/recent members' daily total returns (simple; two unadjusted spin-off days replaced by their listed-terms returns, [spinoff_days.md](spinoff_days.md); COR's 12 CoreSite dividend days replaced, [frozen_cor_days.md](frozen_cor_days.md)) | Yahoo (statarb free panel), copied to `data/raw/local/yahoo_frozen`; then Alpaca | 1995 .. 2026-11-12, then Alpaca | SEMIS, AI_INFRA, POWER, GICS sector factors, C1, local 20-stock sample |

Every local factor is a daily simple return: MKT_SPY = SPY - RF, GROWTH = IWF - IWD, and each basket
or GICS sector factor = the equal-weighted mean of its members' returns (on days with at least three
of them) - SPY (`hfd.build.local_factors`). Until the correction of 2026-12-24, SPY, IWF and IWD
entered as log returns, so the factors mixed log and simple returns (see "Research vintage" below).

Yahoo's robots.txt disallows scripts, so the Yahoo series end on 2026-11-12 (the copy in
`data/raw/local/yahoo_frozen` keeps the build independent of later changes in the other projects;
`snapshot.json` lists the SHA-256 hashes). Alpaca's free market data (a key pair in environment
variables or a local keys file; README, "Alpaca keys") continues them from 2026-11-13, only after the
overlap test fixed in [alpaca_overlap_rule.md](alpaca_overlap_rule.md) has passed for the configured
feed. The feed follows the account (`HFD_ALPACA_FEED`): `iex` for a paper-only account, which is
entitled to IEX data only (the trades of one exchange, so the close is the last IEX trade rather than
the official close; tested under its own thresholds, Amendment 1), or `sip` for a full account (the
consolidated tape). Each feed has its own result and stored returns; the manifest names the feed of the
data spliced in. The IEX test passed on 2026-12-24
([alpaca_overlap_result_iex.md](alpaca_overlap_result_iex.md)): since then the refresh continues both
series with Alpaca's IEX feed. Days through 2026-11-12 stay Yahoo. Index joiners with no Yahoo data
take Alpaca's history (from 2016 if the back-history check B1 holds, as it did, else from 2026-01-02),
from their first trading day on and only once the adjustment check has covered it (Addendum 1, below).
ROIV's bars before 2021-10-01 belong to the SPAC it merged with and are left out.
Whenever the keys are missing, or under a feed whose test has not passed, the series stay at their last
date and the manifest says why. Alpaca prices are stored in `data/raw/local/alpaca` and never committed
or published.

**The adjustment check.** Alpaca's returns come from bars with `adjustment=all`, and the comparison
with Yahoo found days where that adjustment is wrong, for example:

- a dividend counted twice (FRT, XEL, TDG) or far too large (WTW);
- another security's dividends applied after a ticker changed hands (DOC);
- a listed spin-off left out (PFE).

So every Alpaca day after 2026-11-12 is checked each week, in step 3 of the refresh, under rule
`alpaca-adjustment-check-v1` ([alpaca_adjustment_check.md](alpaca_adjustment_check.md), `hfd.adjcheck`).

- **The test:** the distribution in Alpaca's adjustment, `D = (1 + r_all) / (1 + r_split) - 1`, must
  match the listed cash dividends, `E = C / (P - C)`, within 0.25 percentage points. `C` is the day's
  listed cash per share and `P` the previous raw close. The listed records are cleaned first:
  duplicates and another security's records are dropped. A listed spin-off must show an adjustment,
  and since Addendum 2 an applied one must come within 1 point of the return its listed terms give.
- **A flagged dividend day** takes `(1 + r_split)(1 + E) - 1`.
- **A listed spin-off that was not applied,** or a flag on a split day, is set missing.
- **An applied spin-off off its listed terms** takes the listed-terms return, `r_split + V / P`: `V`
  is each new company's close on the ex-date times its share ratio, plus the day's cash. A day that
  cannot be valued is set missing.
- **Unchecked days:** days after the last day a successful check covered are held back from the build.
- **Records:** the weekly log (`fetch_log.json`, key `alpaca_adjustment_check`) and the manifest
  (`alpaca` / `adjustment_check`) list flagged days by date, ticker, kind and reason. Their values stay
  in the local flags file.
- **Calibration** on Alpaca data from 2020-07-28 to 2026-11-12 gave 105 flags. All are explained
  errors: dividends counted twice or far too large, other securities' dividends at DOC, BNY and COR,
  and five listed spin-offs not applied. The check flagged 20 of the comparison's 21 error days.
- **The first run,** 2026-11-13 to 2026-12-24, flagged none
  ([alpaca_adjustment_check_result_iex.md](alpaca_adjustment_check_result_iex.md)).
- **Addendum 1** (2026-12-26) extends the check to the index joiners' history before 2026-11-13, from
  each joiner's first trading day. Its first run flagged one day, RKT 2025-03-20, a special dividend
  that Alpaca listed and applied twice; the day was replaced. ROIV's 161 returns from before Roivant
  listed were left out.
- **Addendum 2** (2026-12-26) tests the size of applied spin-offs against their listed terms. Its first
  run flagged one day, IP 2026-12-07, the spin-off of SMDS; the day takes the listed-terms return.
- **Limits:**
  - a spurious record that Alpaca applies as listed (LMT 2021-03-09) passes;
  - so does a spin-off that Alpaca neither lists nor applies, an error under 0.25 points, and on an
    applied spin-off's day an error under 1 point;
  - days before 2026-11-13 are not checked, apart from the joiners' history and the frozen panel's two
    replaced spin-off days (the spin-off rule's Amendment 2, below).

The WTI front-month futures series (Yahoo CL=F, contagion-lab cache) that OIL used to be was retired on
2026-12-16: EIA stopped publishing NYMEX futures prices after 2024-04-05, and Yahoo disallows scripts,
so no allowed source continues it. OIL is now the EIA Cushing spot price (the same series as OIL_EIA,
which correlated 0.916 with the futures from 2016; see [public_proxies.md](public_proxies.md)). The
manifest keeps a retired entry with the reason. The research vintage still has the futures series.

## Public proxies in the web terminal

The web terminal ships public data only. Where the local library uses licensed or Yahoo data, a
public-domain stand-in ships only if it passed the correlation test written down before any
correlation was computed ([public_proxies.md](public_proxies.md)): GROWTH_BM (0.82 with IWF - IWD),
INFL_TSY (1.00 with T10YIE) and OIL_EIA (0.92 with WTI futures) passed; the semiconductor-demand,
AI-infrastructure and electricity-demand equity stand-ins failed (0.65, 0.70, 0.52) and credit has no
public-domain candidate, so those stay local-only. The fixed set is `hfd.factors.WEB_FACTORS`.

## Research vintage

The published results (E1-E5, C1) were computed on the build of 2026-11-28, made from copies other
projects had cached (French data to 2026-09-30, the Fed curve and FRED to 2026-11-10/12). That build is
kept unchanged in `data/vintages/research-2026-11-28` (local; `VINTAGE.txt` lists its SHA-256 hashes);
a refresh never touches it. Set `HFD_PROCESSED` to that folder to rerun the experiments on it.

**Correction, 2026-12-24.** That vintage's MKT_SPY, GROWTH, SEMIS, AI_INFRA, POWER and GICS sector
factors mixed log and simple returns (above), and its stock panel had two unadjusted spin-off days
(APTV 2026-04-01, SKYD 2026-10-14). `scripts/correct_vintage.py` writes a corrected copy,
`data/vintages/research-2026-11-28-corrected-2026-12-24` (local): it first rebuilds the old factors from
the frozen inputs and stops unless they match the vintage exactly, then rebuilds them with simple returns
and the two replaced days, and copies every other file unchanged. Against the original vintage, since
1999: MKT_SPY's mean rises by 7.3e-5 a day (about 1.85 points a year; largest change on a day 0.96
points, 2008-10-13), GROWTH's by 1.5e-5 (0.39 points a year; largest 0.42 points, 2001-01-03), and the
means of SEMIS, AI_INFRA, POWER and the sector factors fall by 7.3e-5 a day (largest change from the
return definition 0.96 points, 2008-10-13). The two replaced panel days also move their sector factors
on those days (Consumer Discretionary on 2026-04-01, Communication Services on 2026-10-14); no other
panel value changes. C1 was rerun on the corrected copy (`reports/C1_ai_factor_case.md`, "Correction, 2026-12-24");
E1-E5 do not use these series. The original vintage stays as it was, so the published runs can still be
reproduced.

**Correction, 2026-12-26.** The stock panel also gave COR (Cencora) the dividends of CoreSite Realty,
which used the ticker until the end of 2021, on 12 days from 2019-03-28 to 2021-12-01
([frozen_cor_days.md](frozen_cor_days.md)). `scripts/fix_frozen_cor.py` computes Cencora's own price
return on those days from the Yahoo cache the panel was built from. The values stay local, in
`data/raw/local/frozen_fixes/`. `scripts/correct_vintage.py` now writes
`data/vintages/research-2026-11-28-corrected-2026-12-26`, with the corrections of 2026-12-24 and these 12
days; the copy of 2026-12-24 is kept as it was. Against that copy, only the 12 COR values and
G:Health Care on those days change. Against the original vintage, 14 panel values change: the two
spin-off days and the 12 COR days. C1 was rerun on the new copy (`reports/C1_ai_factor_case.md`,
"Correction, 2026-12-26"). The weekly build applies the same 12 days.

**Correction, 2026-12-26 (second).** The two spin-off days carried Alpaca's adjusted return, which on
both days is 1 point or more from the return their listed terms give (the adjustment check's
Addendum 2, [alpaca_adjustment_check.md](alpaca_adjustment_check.md)). Amendment 2 of the spin-off rule
puts them through that check: `scripts/value_spinoff_days.py` (Alpaca keys) writes the checked values,
locally, and both days now carry the listed-terms return ([spinoff_days.md](spinoff_days.md)).
`scripts/correct_vintage.py` now writes `data/vintages/research-2026-11-28-corrected-2026-12-26b`; the
earlier copies are kept as they were. Against the copy of 2026-12-26, only the two panel values and two
sector factors on those days change: Consumer Discretionary on 2026-04-01 and Communication Services on
2026-10-14. C1 was rerun on the new copy (`reports/C1_ai_factor_case.md`, "Correction, 2026-12-26
(second)"). The weekly build applies the same two values.

What the first refresh (2026-12-14) changed against the vintage, on common dates:

- The French library moved to a new CRSP vintage (202610) and revised its history: factor values moved
  by at most 0.54 percentage points (RMW) on some day, on hundreds to a few thousand days per factor;
  some industry returns moved by several points on single days (for example "Other" on 1983-03-21 by
  8 points, Telcm on 2026-08-07 by 7). The new and old series still correlate 0.99999 (Chips, 2016 on).
- RATES, CREDIT and INFLATION: the 2026-11-28 build dropped bond-market moves on days the stock
  market was closed (Good Friday 1996-04-05, the bond days in the stock-market closure after
  2001-09-11, Good Fridays 2012 and 2023, and so on). The new build carries such a move into the next stock-market day
  (`hfd.sources.on_calendar`), so RATES on 1996-04-08 is -2.56% instead of -0.41%; 35 RATES days and 8
  days each of CREDIT and INFLATION changed.
- RF after the old French end (October 2026) is now the French RF instead of the FRED 3-month bill.

## Checks recorded in the manifest

- The FF5 and FF3 market factors agree exactly where both exist.
- No gap longer than 10 days inside any daily public source since 2003 (largest: EIA WTI 8 days).
- Non-positive WTI prices (only 2020-04-20, -36.98) are treated as missing; the next return is
  measured from the last positive price, so OIL_EIA has -51% on 2020-04-21.
- Days inside a series' span with no observation get a zero move (the next observation carries it):
  RATES 163 days (bond-market holidays), INFL_TSY 45, INFLATION 45, CREDIT 91, OIL_EIA 782 (mostly
  EIA gaps in 1994-2005; one to three a year since 2016).
- At each refresh: no factor or output file lost, no end date moved backwards, revisions measured.

## Known gaps and biases

- No CRSP after 2024-12-31, so the stock-level research ends there; industry-level work runs to the
  last French month.
- The GSW 10-year yield starts 1971-08-16 (pre-registration addendum 1): earlier identification
  windows go without RATES.
- Credit from 1986, inflation from 2003, growth (IWF - IWD) from 2000: older windows simply do not
  have them.
- The local S&P 500 panel contains only stocks that are (or recently were) S&P 500 members, so anything
  built from it (the theme baskets, the GICS sector factors, case study C1) is survivorship-biased.
  It is used to describe present-day risk, never to backtest.
- AI_INFRA and POWER are named lists chosen with 2026 knowledge (hindsight). They are frozen in the
  pre-registration and in `hfd/factors.py`.
- Bond-market holidays (stock market open): the 10-year zero's price is unchanged, so RATES = -RF
  on those days and the next bond day carries the two-day move.

## Rebuild

```
python -u scripts/refresh_data.py              # download + build + checks + swap + web bundle
python scripts/build_data.py                   # build only, from data/raw/public (no downloads)
```

write `data/processed/` (factor library daily and monthly, electricity demand, 49 industries, market,
GICS sectors, the S&P panel subset, GICS table, manifest) and the samples.
