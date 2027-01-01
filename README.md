# Hidden Factor Detector

What risks is a portfolio actually exposed to, beyond its obvious sector classification?

This project finds the latent common drivers behind asset returns with a linear-algebra engine
written from scratch (covariance estimators, Householder QR, Cholesky, a symmetric eigensolver,
SVD, PCA, factor counting, rotations, robust PCA, maximum-likelihood and Bayesian factor analysis,
Kalman filtering and dynamic factor models), compares the statistical components with
economically identified factors (market, value, growth, momentum, rates, inflation, credit, oil,
semiconductors, AI infrastructure, electricity demand), and answers five pre-registered research
questions on 60 years of real data. A local dashboard runs the whole analysis on your own CSV files.

## Results in one table

| Question | Answer (details in [reports/REPORT.md](reports/REPORT.md)) |
|---|---|
| How many factors are meaningful? | 1-2 by strict criteria, 7-9 by random-matrix / permutation tests; ~13 still lower out-of-sample minimum-variance risk; only ~3 of the top 10 are explained by economic factors; all counts rose over time |
| How stable are PCA components? | PC1 (market) is fixed; PC3+ rotate year to year (close eigenvalues); varimax-rotated factors are far more stable; the factor subspace drifts |
| Can latent factors predict drawdowns? | Statistically yes at the pre-registered bar, economically no (OOS R^2 +0.27%, no gain in detecting large drawdowns, null on stocks) |
| Does factor-based diversification lower realised risk? | Vs equal weight yes (-15% to -20% volatility); minimum variance is lower still, risk parity as good on stocks, 10x turnover |
| How sensitive to the sample period? | The factor structure strengthened (PC1 share 17% -> 36%); stability and factor-count results hold in every era; the diversification gain on stocks reversed in 1980-1999 |

Pre-registration: [reports/00_preregistration.md](reports/00_preregistration.md) (first commit,
before any experiment code). Nulls and failed predictions are reported as such.

## Quick start

```
python -m venv .venv
.venv\Scripts\activate            # Windows; source .venv/bin/activate elsewhere
pip install -r requirements.txt
pip install --no-deps -e .
python -m pytest                   # 234 tests, about 5 minutes
python -u scripts/refresh_data.py  # download the public data and build the factor library
streamlit run app/dashboard.py --server.port 8897
```

The dashboard opens with a public sample (Ken French 49 industries, a 12-industry holding). Upload
your own holdings and returns CSVs in the sidebar ([docs/csv_format.md](docs/csv_format.md)). The
identified-factor tabs need the factor library (see [Refreshing the data](#refreshing-the-data) and
[docs/data.md](docs/data.md)); without it the statistical tabs still work.

A static version runs on the web at
[rasmuscodes.github.io/projects/hidden-factor-detector](https://rasmuscodes.github.io/projects/hidden-factor-detector/):
`web/` is a dependency-free JavaScript port of the engine (checked against the Python package by
`node web/test/parity.mjs` in CI, or by opening `web/test/parity.html` from a local web server; 337
checks on the December 2026 bundle) with public data only and the aggregate research results; CSV
files you load there stay in the browser. The bundle holds the Ken French industries and factors, the
Fed's Treasury curve, and public-domain proxies for growth (French book-to-market portfolios),
inflation (Treasury nominal minus TIPS yields) and oil (EIA spot price), each labelled with its source
and the pre-stated correlation test it passed ([docs/public_proxies.md](docs/public_proxies.md)), plus
EIA-861M retail electricity sales as a monthly electricity-demand series. Semiconductor demand, AI
infrastructure, the equity electricity-demand basket and credit have no public stand-in that passed,
so they stay in the local dashboard; the terminal's Data tab says why and shows each source's end date.
`scripts/export_web.py` rebuilds the bundle (the refresh runs it); `scripts/sync_website.py` copies it
to the site.

The live page updates weekly and automatically. After each weekly refresh that exits 0, the task
publishes the new bundle (`scripts/publish_web.py`, under the rule
[docs/web_publish_rule.md](docs/web_publish_rule.md)).

- **What goes out.** The repository gets `web/data/bundle.js`, plus `web/test/golden.json` when the data
  moved. The site gets the terminal's files and the page's stamp. Nothing else goes out.
- **Checks first.** Every check must pass before anything goes out:
  - the bundle holds only the allowed public-source series: no Alpaca, CRSP, Yahoo-derived or local-only
    data, and the research results unchanged;
  - no configured key appears in it;
  - the commit (noreply identity, no trailer) passes the same leak scan as the manual publishes, with
    this machine's personal patterns in the git-ignored `leak_patterns.txt`;
  - the JavaScript engine matches golden.json on it;
  - the site update changes only the stamp and the data on the live tree.
- **Pushes.** The repository push is fast-forward only, and the site update uses `force=false` on the
  current live head. The live files are then compared byte for byte with what was sent.
- **Failures.** A failed check stops the run with nothing published. The data files are restored to
  `HEAD`, the reason is logged, and the next week tries again.
- **Records.** Each run is recorded in `data/web_publish_attempts.json`, the manifest and
  `logs/refresh.log`.

## Refreshing the data

```
python -u scripts/refresh_data.py             # download, rebuild data/processed, re-export web/data
python -u scripts/refresh_data.py --dry-run   # download and build into data/processed.new and check; change nothing
python -u scripts/refresh_data.py --offline   # rebuild from the files already downloaded
```

The refresh downloads the public sources itself: the Ken French data library (factors, momentum,
49 industries, 6 size / book-to-market portfolios), the Fed's Gurkaynak-Sack-Wright zero curve,
Treasury nominal and real (TIPS) par yields, the EIA WTI spot price and EIA-861M electricity sales,
FRED (BAA10Y, T10YIE, DGS3MO) when it answers, and the S&P 500 membership with GICS labels from two
Wikipedia article pages (robots.txt is checked first). A failed download keeps the previous copy, and
`data/raw/public/fetch_log.json` records every attempt. The new build goes to `data/processed.new`
first; the swap is refused if a factor or file disappeared or an end date moved backwards, revisions
of past values are measured and recorded, and the previous build stays in `data/processed.prev`.
`data/processed/manifest.json` lists every source file with its SHA-256 and end date (`series_end`);
the dashboard shows the end dates under the title and in the sidebar, the web terminal in its header
and Data tab. The Ken French library is updated once a month, so the daily sample (and the web
terminal) ends at the last French month; rates, breakevens and oil run further.

Electricity sales: since the run of 2026-12-24, www.eia.gov refuses the EIA-861M file download (HTTP
403), so with the file the series ends at 2026-09. EIA's API v2 serves the same data with a free key
([EIA key](#eia-key)).
- **The match test:** whether the API replaces the file is decided by the match test fixed in
  [docs/eia_api_rule.md](docs/eia_api_rule.md). The API's sum over the 50 states and DC must match the
  stored file from 2010-01 to 2026-09: within 0.1% in the months the file marks Final, and within 2%
  in its Preliminary months, which EIA revises.
- **Retried weekly:** while the test has no result and the key is set, each weekly refresh makes one
  attempt at it, sending each request once. If EIA refuses the requests, or the answer cannot be
  read, the refresh keeps the file and tries again the next week. A pass switches the series to the
  API in the same run; a fail keeps the file for good. The refresh log and the manifest record every
  attempt. `python -u scripts/eia_api_match_test.py` makes the same attempt by hand.
- **After a pass:** the refresh downloads the series from the API whenever the key is set, and no
  longer downloads the file.
- **Without a key, before a pass, or after a fail:** the refresh downloads the file as before, and a
  failed download keeps the previous copy. The log says why the API was not used.

Local-only prices: the S&P 500 stock panel (behind SEMIS, AI_INFRA, POWER, the GICS sector factors and
the 20-stock sample) and SPY, IWF, IWD (behind MKT_SPY and GROWTH) came from Yahoo, whose robots.txt
disallows scripts, so they end on 2026-11-12; they are copied once into `data/raw/local/yahoo_frozen`.
Alpaca's free market data continues them from 2026-11-13, but only after the overlap test fixed in
[docs/alpaca_overlap_rule.md](docs/alpaca_overlap_rule.md) has passed for the configured feed
(`python -u scripts/alpaca_overlap_test.py` runs it once and saves the result in
`data/raw/local/alpaca`). The feed follows the account: a paper-only account is entitled to the IEX
feed only (one exchange's trades, so the close is the last IEX trade, not the official close; the
default), a full account to the consolidated SIP feed. Each feed has its own thresholds, result and
stored data, and the feed never changes by itself. The IEX test passed on 2026-12-24
([docs/alpaca_overlap_result_iex.md](docs/alpaca_overlap_result_iex.md)), so the refresh now continues
these series with Alpaca's IEX feed. Without the keys, or under a feed whose test has not passed, the
refresh still runs: these series stay at their last date, and the manifest, the dashboard and
`logs/refresh.log` say why.

Every Alpaca day after 2026-11-12 also passes a weekly adjustment check, step 3 of the refresh
([docs/alpaca_adjustment_check.md](docs/alpaca_adjustment_check.md)). It compares the dividend or
spin-off in Alpaca's adjusted prices with the ones Alpaca lists for that day, after dropping duplicate
records and records of another security that held the ticker before.

- A day off by 0.25 percentage points or more takes a value rebuilt from Alpaca's split-adjusted bars
  and listed dividends; on a split day it is set missing.
- A listed spin-off that Alpaca did not apply is set missing.
- An applied spin-off 1 point or more from the return its listed terms give (each new company's close
  on the ex-date times its share ratio) takes that return. One that cannot be valued is set missing.
- Days the check has not covered yet stay out of the build.

On Alpaca's data from mid-2020 to 2026-11-12 the check flags 105 days, each an error of a known kind.
They include 20 of the 21 error days that the Yahoo comparison had found (FRT, XEL, TDG, WTW, DOC and
PFE among them). The first run, over 2026-11-13 to 2026-12-24, flagged none
([docs/alpaca_adjustment_check_result_iex.md](docs/alpaca_adjustment_check_result_iex.md)).

Since Addendum 1 (2026-12-26), the check also covers the index joiners' Alpaca history before
2026-11-13, from each joiner's first trading day. A joiner's history enters the build only once
checked. The first run flagged and replaced RKT 2025-03-20, a special dividend applied twice, and left
out ROIV's bars from before Roivant listed (the SPAC's).

Since Addendum 2 (2026-12-26), the check also tests the size of applied spin-offs. Its first run
replaced IP 2026-12-07, the spin-off of SMDS. The same test, run once under the spin-off rule's
Amendment 2, flagged the frozen panel's two replaced spin-off days, APTV 2026-04-01 and SKYD
2026-10-14; both now take their listed-terms returns ([docs/spinoff_days.md](docs/spinoff_days.md)).

What it cannot catch (the rule note lists every limit):

- a spurious dividend record that Alpaca applies as listed (LMT 2021-03-09);
- a spin-off that Alpaca neither lists nor applies;
- errors under 0.25 points, or under 1 point on an applied spin-off's day;
- anything before 2026-11-13 other than the joiners' history and those two spin-off days.

The weekly log and the manifest list flagged days by date, ticker and kind; their Alpaca values stay in
a local file.

OIL is the EIA Cushing spot price, the same series as OIL_EIA. The Yahoo front-month futures series it
used to be was retired on 2026-12-16: EIA stopped publishing futures prices after 2024-04-05, and Yahoo
disallows scripts.

### EIA key

1. Register for a free API key on EIA's open-data page (www.eia.gov/opendata). EIA sends the key by
   email.
2. Store it as the user environment variable `EIA_API_KEY`. Type it at a masked prompt, so it never
   shows on screen or lands in the shell history:

   ```powershell
   [Environment]::SetEnvironmentVariable("EIA_API_KEY", [Net.NetworkCredential]::new("", (Read-Host "EIA API key" -AsSecureString)).Password, "User")
   ```

   Or keep the key in a dotenv file outside the repository, with the line `EIA_API_KEY=...`, and
   write that file's path on one line of `eia_key_path.txt` in the repository root. That setting file
   is git-ignored. A line `EIA_API_KEY=...` in the dotenv file named in `alpaca_keys_path.txt` (see
   [Alpaca keys](#alpaca-keys)) works too. The code reads only that name from either file, when it
   runs, and copies it nowhere.
3. Where the code looks for the key, and where the key goes:
   - **Lookup:** the process environment first, then the user environment in the registry, then the
     file named in `eia_key_path.txt`, then the one named in `alpaca_keys_path.txt`.
   - **Use:** EIA's API takes the key only in the URL, so the code puts it only into requests to
     api.eia.gov. It scrubs the key from every URL and error message it logs, and the logs and the
     manifest name only where the key was found.
   - **Never:** put the key itself in this repository or on a command line. To remove it, set the
     variable to `$null` with the same command, or empty the setting file or the dotenv file.
4. Nothing else is needed: each weekly refresh makes one attempt at the match test until the test has
   a result. To make the same attempt by hand: `python -u scripts/eia_api_match_test.py`.

   | Exit code | Meaning |
   |---|---|
   | 0 | pass |
   | 1 | fail |
   | 2 | no result: refused, or a download or parse error (no result saved, so it is tried again) |
   | 3 | no key |

   Every attempt is recorded in `data/raw/public/eia/api_match_attempts.json` and in the manifest
   (`electricity_source.match_attempts`), with a short reason that never holds the key or a URL. Once a
   result exists, the script only reports it, and the refresh makes no more attempts.

EIA returns at most 5,000 rows a request. The code asks for 5-year blocks, about four requests a run,
at least a second apart. The weekly download after a pass backs off on rate-limit replies; an attempt
at the match test sends each request once. EIA asks API users to stay under about 9,000 requests an
hour and 5 a second.

### Alpaca keys

1. Create a free Alpaca account and generate an API key pair in its dashboard. Either kind works, and
   neither needs funding:
   - a **paper-only account** (sign-up with an email address): entitled to IEX data only. Leave
     `HFD_ALPACA_FEED` unset (the default is `iex`).
   - a **full account** (with identity verification): its Basic plan includes the SIP feed. Set the
     feed (not a secret) once:

     ```powershell
     [Environment]::SetEnvironmentVariable("HFD_ALPACA_FEED", "sip", "User")
     ```

2. Store the pair as user environment variables. Type each value at a masked prompt, so it never shows
   on screen or lands in the shell history:

   ```powershell
   [Environment]::SetEnvironmentVariable("APCA_API_KEY_ID", [Net.NetworkCredential]::new("", (Read-Host "Alpaca key ID" -AsSecureString)).Password, "User")
   ```

   ```powershell
   [Environment]::SetEnvironmentVariable("APCA_API_SECRET_KEY", [Net.NetworkCredential]::new("", (Read-Host "Alpaca secret key" -AsSecureString)).Password, "User")
   ```

   Or, if the pair is already in a dotenv file kept out of version control (lines
   `APCA_API_KEY_ID=...` and `APCA_API_SECRET_KEY=...`), write that file's path on one line of
   `alpaca_keys_path.txt` in the repository root. That setting file is git-ignored. The code reads only
   those two names from the dotenv file, when it runs, and copies them nowhere.

3. Each key is looked up in the process environment, then in the user environment in the registry (for
   a process started before it was set: an open terminal, the scheduled task), then in the keys file.
   The keys go only to `data.alpaca.markets`; the code never prints, logs or writes them, and the logs
   and the manifest name only where each key was found. Never put the keys themselves in this
   repository (script, notebook or config file) or on a command line. To remove them, set each variable
   to `$null` with the same command, or empty `alpaca_keys_path.txt`.

The Basic plan allows 200 calls a minute and withholds the latest 15 minutes of SIP data; the client
waits 0.35 s between calls, backs off on rate-limit replies, and asks only for completed sessions. A
change of feed needs a new overlap test (`python -u scripts/alpaca_overlap_test.py`); until then the
series stay where they are.

Weekly task: `powershell -ExecutionPolicy Bypass -File scripts\register_refresh_task.ps1` registers
the Windows task "hfd data refresh" (Thursdays 06:40; runs on battery, starts late if the laptop was
off; log in `logs/refresh.log`). After a refresh that exits 0, it publishes the new web bundle when
every check passes ([docs/web_publish_rule.md](docs/web_publish_rule.md)); a refresh run by hand
publishes nothing.

The published results were computed on a frozen copy of the 2026-11-28 build,
`data/vintages/research-2026-11-28` (local, like all of `data/`); a refresh never touches it. To
rerun the experiments on it, set `HFD_PROCESSED` to that folder first. Two errors in its local factors
and stock panel were corrected on 2026-12-24 (log and simple returns mixed; two unadjusted spin-off
days), and a third on 2026-12-26 (CoreSite Realty's dividends on 12 days of COR, Cencora,
[docs/frozen_cor_days.md](docs/frozen_cor_days.md)). Later that day the two spin-off days moved from
Alpaca's adjusted return to the return their listed terms give
([docs/spinoff_days.md](docs/spinoff_days.md), Amendment 2). C1 now uses the corrected copy
`data/vintages/research-2026-11-28-corrected-2026-12-26b`, which `python -u scripts/correct_vintage.py`
makes from the same inputs ("Corrections" in [reports/REPORT.md](reports/REPORT.md)).

Dashboard tabs: portfolio summary; factor exposures with Newey-West errors and variance
decomposition; statistical factors (factor-count criteria, scree plot with the Marchenko-Pastur edge
and parallel-analysis thresholds, loading heatmap with varimax/promax, identification of each
component); correlation matrix and correlation-breakdown tests; hidden factors (residual PCA after
market and sectors, cross-sector spread, portfolio overlap by sector); dynamics (rolling and Kalman
betas, concentration, effective number of bets, emerging latent factors, beta-change test); a
historical and custom factor shock simulator; the research report. Asset inclusion/exclusion, the
period, the factor set and k are one filter row in the sidebar. `?tab=Hiddenfactors` opens a tab
directly.

## Rebuild the research

```
set HFD_PROCESSED=data\vintages\research-2026-11-28  # the frozen data the published results use
python scripts/run_e1_nfactors.py                    # E1 (+ --est-years 1 / 5 for E5)
python scripts/run_e1b_bfa.py                        # E1 Bayesian factor analysis
python scripts/run_e2_stability.py                   # E2 (+ --half for E5)
python scripts/run_e3_drawdowns.py --stage ar_ind    # E3
python scripts/run_e3_drawdowns.py --stage ar_crsp
python scripts/run_e3_drawdowns.py --stage eval
python scripts/run_e4_construction.py                # E4 stocks (+ --universe ind, --cov-days 504, --k 3, --k 10)
python -u scripts/find_spinoff_days.py               # Alpaca keys: the replaced spin-off days and Alpaca's values (local)
python -u scripts/value_spinoff_days.py              # Alpaca keys: those days checked against their listed terms (local)
python -u scripts/fix_frozen_cor.py                  # the values of COR's 12 corrected days, from the Yahoo cache (local)
python -u scripts/correct_vintage.py                 # the corrected copy C1 uses (corrections of 2026-12-24 and -26)
set HFD_PROCESSED=data\vintages\research-2026-11-28-corrected-2026-12-26b
python scripts/run_c1_case.py                        # case study C1
python scripts/analyze.py                            # pre-registered statistics -> results/tables, key_numbers.json
python scripts/make_figures.py                       # reports/figures
```

The stock-level experiments need CRSP daily data for S&P 500 members (WRDS licence); everything
checkpoints and resumes. Run times are in [docs/methods.md](docs/methods.md). `python
scripts/build_data.py` rebuilds `data/processed` from the downloaded files without downloading.

## Documentation

- [docs/linear_algebra.md](docs/linear_algebra.md): covariance, eigen-decomposition and PCA, the
  algorithms as implemented, factor counting, rotations, robust PCA, factor analysis (ML and
  Bayesian), Kalman filtering, Davis-Kahan.
- [docs/economic_interpretation.md](docs/economic_interpretation.md): statistical vs identified
  factors, the factor library, hidden factors beyond sectors, risk decomposition, dynamics, pitfalls.
- [docs/methods.md](docs/methods.md): implementation choices per experiment.
- [reports/](reports/): pre-registration, E1-E5, C1, summary.

## Layout

```
src/hfd/      engine (linalg, pca, nfactors, rotation, subspace, robust, fa, bayes_fa, dfm,
              regression, stats) and portfolio layer (io, factors, exposures, dynamics, qp,
              construction, backtest, shocks, research, paths); data layer (sources, membership,
              frozen, frozenfix, alpaca, overlap, spinoffs, adjcheck, eia_api, build); weekly publish
              of the web bundle (webpublish)
app/          Streamlit dashboard and Plotly chart builders
web/          static web terminal (JavaScript engine port, SVG charts, public-data bundle, parity test)
scripts/      data refresh and build, proxy test, experiments, analysis, figures, web export
tests/        234 tests (engine checked against numpy / scipy / scikit-learn / statsmodels; parsers and
              downloads tested offline with mocked responses, no keys needed; the weekly publish
              against a local bare repository and a fake site)
reports/      pre-registration, experiment reports, figures
samples/      public sample data (Ken French industries)
results/      tables/ and key_numbers.json (per-window outputs stay local)
```

## What is not in the repository

CRSP data and anything at the level of individual CRSP stocks (licensed), the Yahoo and Alpaca price
data, the theme baskets and local sample built from them, the FRED copies and the downloaded public files;
`scripts/refresh_data.py` downloads the public ones and builds the rest from local caches. Aggregate
results (tables, figures, key numbers) are included.

## Licence

MIT (see LICENSE).
