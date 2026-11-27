"""Hidden Factor Detector: discover the latent common drivers behind asset returns.

Engine modules (all linear algebra implemented from scratch in hfd.linalg):
  linalg      covariance estimators, Cholesky, QR, symmetric eigensolver, SVD, subspaces
  pca         principal component analysis, factor covariance, GMV helpers
  nfactors    number-of-factors criteria (Marchenko-Pastur, Bai-Ng, Ahn-Horenstein, Onatski, Horn)
  rotation    varimax / quartimax / promax
  subspace    matching, alignment, similarity, rolling PCA
  robust      principal component pursuit, Tyler's M-estimator, Spearman correlation
  fa          maximum-likelihood factor analysis (EM)
  bayes_fa    Bayesian factor analysis with multiplicative gamma process shrinkage
  dfm         Kalman filter/smoother, dynamic factor model (EM), time-varying betas
  regression  OLS with Newey-West errors, multi-asset and rolling regressions
  stats       tests and resampling (Newey-West mean test, block bootstrap, Clark-West, AUC, Holm)

Portfolio layer: io (CSV import), factors (factor library), exposures, dynamics, qp, construction,
backtest, shocks.
"""
__version__ = "0.1.0"
