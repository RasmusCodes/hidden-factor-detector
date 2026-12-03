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
python -m pytest                   # 72 tests, about 3 minutes
streamlit run app/dashboard.py --server.port 8897
```

The dashboard opens with a public sample (Ken French 49 industries, a 12-industry holding). Upload
your own holdings and returns CSVs in the sidebar ([docs/csv_format.md](docs/csv_format.md)). The
identified-factor tabs need the factor library, built by `python scripts/build_data.py`
([docs/data.md](docs/data.md)); without it the statistical tabs still work.

A static version runs on the web at
[rasmuscodes.github.io/projects/hidden-factor-detector](https://rasmuscodes.github.io/projects/hidden-factor-detector/):
`web/` is a dependency-free JavaScript port of the engine (checked against the Python package by
`node web/test/parity.mjs`, 294 checks) with public data only (Ken French industries and factors, the
Fed's Treasury curve) and the aggregate research results; CSV files you load there stay in the browser.
Rebuild it with `python scripts/export_web.py` and copy it to the site with `scripts/sync_website.py`.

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
python scripts/build_data.py                         # factor library and panels from local caches
python scripts/run_e1_nfactors.py                    # E1 (+ --est-years 1 / 5 for E5)
python scripts/run_e1b_bfa.py                        # E1 Bayesian factor analysis
python scripts/run_e2_stability.py                   # E2 (+ --half for E5)
python scripts/run_e3_drawdowns.py --stage ar_ind    # E3
python scripts/run_e3_drawdowns.py --stage ar_crsp
python scripts/run_e3_drawdowns.py --stage eval
python scripts/run_e4_construction.py                # E4 stocks (+ --universe ind, --cov-days 504, --k 3, --k 10)
python scripts/run_c1_case.py                        # case study C1
python scripts/analyze.py                            # pre-registered statistics -> results/tables, key_numbers.json
python scripts/make_figures.py                       # reports/figures
```

The stock-level experiments need CRSP daily data for S&P 500 members (WRDS licence); everything
checkpoints and resumes. Run times are in [docs/methods.md](docs/methods.md).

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
              construction, backtest, shocks, research, paths)
app/          Streamlit dashboard and Plotly chart builders
web/          static web terminal (JavaScript engine port, SVG charts, public-data bundle, parity test)
scripts/      data build, experiments, analysis, figures, web export
tests/        72 tests (engine checked against numpy / scipy / scikit-learn / statsmodels)
reports/      pre-registration, experiment reports, figures
samples/      public sample data (Ken French industries)
results/      tables/ and key_numbers.json (per-window outputs stay local)
```

## What is not in the repository

CRSP data and anything at the level of individual CRSP stocks (licensed), the Yahoo-derived panel,
theme baskets and local sample, and the FRED/Fed copies; `scripts/build_data.py` rebuilds them from
local caches. Aggregate results (tables, figures, key numbers) are included.

## Licence

MIT (see LICENSE).
