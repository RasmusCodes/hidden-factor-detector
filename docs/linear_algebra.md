# The linear algebra behind the detector

Everything below is implemented from scratch in `src/hfd/` (numpy is used only for array
arithmetic: products, sums, slicing). Each routine is tested against numpy, scipy, scikit-learn or
statsmodels where an equivalent exists (`tests/`: 55 engine tests, 72 in total).

Notation: X is a T x N matrix of returns (rows = dates, columns = assets), 1 a vector of ones.

## 1. Covariance and correlation

Centre the columns, Xc = X - 1 mu', mu = X'1 / T. The sample covariance is

    S = Xc'Xc / (T - 1)                       (linalg.sample_cov)

and the correlation matrix R = D^-1/2 S D^-1/2 with D = diag(S) (`cov_to_corr`). R is the covariance
of standardised returns, so it weighs every asset equally regardless of its volatility.

- Exponentially weighted covariance (`ewma_cov`): weights w_s proportional to lambda^(age),
  lambda = 0.5^(1/half-life), normalised to one; used for the absorption ratio (E3).
- Ledoit-Wolf shrinkage (`ledoit_wolf`): S* = (1 - delta) S + delta mu I, mu = tr(S)/N, with the
  intensity delta = min(b2, d2) / d2, d2 = ||S - mu I||^2 / N, b2 = sum_t ||x_t x_t' - S||^2 / (N T^2).
  Matches scikit-learn's LedoitWolf to 1e-10.
- Factor covariance (`factor_cov`): Sigma = V diag(lambda) V' + diag(d), the k-factor model used for
  risk everywhere in the portfolio layer.

## 2. Eigen-decomposition and why it is PCA

A real symmetric matrix has an orthonormal eigenbasis: S = V Lambda V', V'V = I, Lambda diagonal and
real (spectral theorem). PCA asks for the unit vector v that maximises the variance of the portfolio
Xc v:

    max_v  v'S v   subject to  v'v = 1.

The Lagrangian condition S v = lambda v says the optimum is an eigenvector and the variance attained
is its eigenvalue, so the first principal component is the top eigenvector, the second the best
direction orthogonal to it, and so on (Rayleigh quotient / Courant-Fischer).

| Object | Formula | Meaning |
|---|---|---|
| eigenvalue lambda_j | v_j' S v_j | variance of principal portfolio j |
| explained variance ratio | lambda_j / sum lambda | share of total variance |
| component (eigenvector) v_j | unit vector in asset space | weights of principal portfolio j |
| loadings L = V diag(sqrt lambda) | for correlation PCA, L_ij = corr(asset i, PC j) | sensitivity of asset i to factor j |
| scores F = Z V | T x k | the factor time series (uncorrelated, variances lambda_j) |
| rank-k reconstruction | Z V_k V_k' | best rank-k approximation (Eckart-Young) |

Sign is arbitrary: `pca.sign_convention` flips each component so that its loadings sum to a positive
number ("market up").

SVD link: Xc = U S V' (thin SVD). Then Xc'Xc = V S^2 V', so the right singular vectors are the
principal components and lambda_j = s_j^2 / (T - 1). Dual (Gram) trick: when T < N, eigen-decompose the
T x T matrix Xc Xc' = U S^2 U' and recover V = Xc' U / s (`fit_pca(method="dual")`).

## 3. Algorithms implemented

**Householder reflection.** H = I - beta v v' with beta = 2 / v'v maps x to -sign(x_1)||x|| e_1.
Used for QR and tridiagonalisation; numerically stable because H is orthogonal.

**QR decomposition** (`householder_qr`): n reflectors zero the subdiagonal of each column; Q is
accumulated by applying them in reverse to the identity; signs fixed so diag(R) >= 0 (unique for
full-rank A). Least squares b = R^-1 Q'y (`lstsq`) avoids forming X'X.

**Cholesky** (`cholesky`): A = L L', column j from the earlier columns,
L_jj = sqrt(A_jj - sum_k L_jk^2), L_ij = (A_ij - sum_k L_ik L_jk) / L_jj. Fails (raises) when A is not
positive definite. `cholesky_batched` runs the same recursion over a stack of small matrices (the
Bayesian sampler factorises one k x k matrix per asset per draw).

**Symmetric eigensolver** (`eigh`) in two stages:
1. Householder tridiagonalisation, A = Q T Q'. Step k reflects rows/columns k+1..n so column k is zero
   below the subdiagonal; the two-sided update H A H is the symmetric rank-2 update
   p = beta A v, w = p - (beta/2)(p'v) v, A <- A - v w' - w v'. Cost (4/3) n^3.
2. Implicit QL with Wilkinson shift on the tridiagonal T (the EISPACK tql2 / Numerical Recipes tqli
   algorithm). For each l, a shift taken from the trailing 2x2 block is applied implicitly and a
   bulge is chased with Givens rotations until the off-diagonal e_l vanishes. Convergence is cubic,
   about 1.3-2 sweeps per eigenvalue. The rotations are accumulated into Q, so its columns become
   the eigenvectors.
Eigenvalues only (`eigvalsh`) skip the accumulation. A cyclic Jacobi solver (`jacobi_eigh`) is kept
as an independent cross-check: each rotation annihilates one off-diagonal entry, with
t = sign(theta) / (|theta| + sqrt(theta^2 + 1)), theta = (a_qq - a_pp) / (2 a_pq).

**Top-k eigenpairs** (`top_eigh`): block subspace iteration. Multiply a block of b = k + p vectors
by A (or by X'X without forming it), re-orthonormalise with QR, and every few steps do a
Rayleigh-Ritz step: eigen-decompose the small b x b matrix Q'AQ and rotate the block to its
eigenvectors. Error in eigenvector j shrinks like (lambda_{b+1} / lambda_j)^iterations; stops when
every residual ||A v - lambda v|| is below tol * lambda_1. Used where only the leading factors
matter (risk models, stability windows), O(N^2 b) per iteration instead of O(N^3).

**SVD** (`svd`): QR first (A = QR), then one-sided Jacobi (Hestenes) on the n x n R: columns p, q are
rotated until they are orthogonal, with zeta = (beta - alpha) / (2 gamma), alpha = |u_p|^2,
beta = |u_q|^2, gamma = u_p'u_q. All n/2 disjoint pairs of a round-robin round are rotated at once
(vectorised). At convergence the column norms are the singular values. Very accurate, including
tiny singular values. `svd_gram` instead eigen-decomposes the smaller Gram matrix A'A: much faster,
but it squares the condition number, so singular values below about sqrt(eps) s_max lose accuracy;
it is used only where the dominant triplets matter (robust-PCA thresholding).

**Subspace comparison.** Principal angles between span(A) and span(B): orthonormalise both (QR),
then the singular values of Qa'Qb are the cosines (`principal_angles`). The subspace similarity
||V1'V2||_F^2 / k is the mean squared cosine (1 = same subspace, about k/N for random subspaces).
Orthogonal Procrustes R = U W' from the SVD of A'B = U S W' rotates one basis onto another.

**Woodbury and the determinant lemma** for Sigma = D + V Lambda V' (`pca.gmv_weights_factor`,
`factor_logdet_and_solve`):

    Sigma^-1 = D^-1 - D^-1 V (Lambda^-1 + V'D^-1 V)^-1 V'D^-1
    log det Sigma = log det D + log det Lambda + log det(Lambda^-1 + V'D^-1 V)

Both need only a k x k factorisation, so the global-minimum-variance weights
w = Sigma^-1 1 / 1'Sigma^-1 1 and Gaussian log densities cost O(N k^2). The quadratic-programming
solver uses the same identity for its linear system (diagonal plus low rank).

## 4. How many factors?

On pure noise with N/T -> q, the eigenvalues of a sample correlation matrix fill the
Marchenko-Pastur interval [(1 - sqrt q)^2, (1 + sqrt q)^2]; eigenvalues above the upper edge are
signal (`nfactors.mp_count`). Other criteria implemented: Bai-Ng (2002) information criteria
ln V(k) + k g(N, T) with V(k) the mean squared residual of a k-factor fit; Ahn-Horenstein (2013)
eigenvalue ratio lambda_k / lambda_{k+1} and growth ratio (with a mock eigenvalue so k = 0 is
possible); Onatski (2010) edge distribution (regression of lambda_j..lambda_j+4 on j^(2/3) sets a
spacing threshold); Horn's parallel analysis (eigenvalues of column-wise permuted data); Kaiser
(eigenvalues above 1). Known weakness, tested in `tests/test_pca_factors.py`: with very uneven
idiosyncratic shares (after standardising), Bai-Ng counts the largest idiosyncratic variances as
factors.

## 5. Rotations

A factor model is identified only up to an invertible transform: L F = (L T)(T^-1 F). Orthomax
rotations (`rotation.orthomax`) choose an orthogonal T maximising
sum_j [sum_i l_ij^4 - (gamma/N)(sum_i l_ij^2)^2] (varimax gamma = 1, quartimax gamma = 0) by iterating
T = U W', where U S W' is the SVD of L'(Lam^3 - (gamma/N) Lam diag(Lam'Lam)); Kaiser normalisation scales
each row to unit length first. Promax (`promax`) raises the varimax loadings to a power, fits an
oblique transform by least squares, and returns the factor correlation Phi = (T'T)^-1; the common
covariance is unchanged, (L T) Phi (L T)' = L L'.

## 6. Robust PCA

Principal component pursuit (`robust.pcp`) splits M = L + S into a low-rank and a sparse part by
min ||L||_* + lambda ||S||_1 subject to L + S = M (nuclear norm = sum of singular values). Inexact
augmented Lagrange multipliers alternate singular-value thresholding
L = U max(Sigma - 1/mu, 0) V' with soft thresholding S = sign(A) max(|A| - lambda/mu, 0) and a dual
update; only the singular triplets above the threshold are computed. Tyler's M-estimator
(`tyler_scatter`) is the fixed point Sigma = (N/T) sum x x' / (x'Sigma^-1 x), robust to heavy tails;
Spearman correlation is mapped to the Gaussian scale by 2 sin(pi rho / 6).

## 7. Factor analysis

Model x = mu + L f + e, f ~ N(0, I), e ~ N(0, Psi diagonal), Sigma = L L' + Psi. Unlike PCA every
asset has its own noise variance. `fa.factor_analysis` maximises the Gaussian likelihood either by
the profile iteration (for fixed Psi the optimal L comes from the eigenvectors of
Psi^-1/2 S Psi^-1/2, L = Psi^1/2 U_k (Theta_k - I)^1/2; then Psi = diag(S - L L')), the scheme of
scikit-learn, or by EM (Rubin-Thayer), whose likelihood never decreases. Both reach scikit-learn's
optimum (log-likelihood equal to 1e-11).

## 8. Bayesian factor analysis

`bayes_fa.bayesian_factor_analysis` uses the multiplicative gamma process prior of Bhattacharya and
Dunson (2011): lambda_jh ~ N(0, 1/(phi_jh tau_h)), tau_h = prod_{l<=h} delta_l, delta_1 ~ Ga(a1, 1),
delta_l ~ Ga(a2, 1). With a2 > 1 the precisions grow with h, so later columns shrink to zero and
the number of factors is learned (kmax is an upper bound). All conditionals are conjugate; the Gibbs
sampler draws factors (one shared k x k Cholesky), loadings (one k x k Cholesky per asset, batched),
idiosyncratic precisions, local and global shrinkage. Rotation-invariant summaries: the posterior
mean of Lambda Lambda' + Sigma, and the share of loading variance per column (effective number of
factors = columns above 1%). Started from PCA so the columns begin in variance order.

## 9. Dynamic factor models and time-varying exposures

State space: y_t = Z a_t + e_t, a_{t+1} = T a_t + u_t. The Kalman filter (`dfm.kalman_filter`)
alternates prediction a_t|t-1, P_t|t-1 and update with gain K = P Z' F^-1, F = Z P Z' + H, and
accumulates the log likelihood -1/2 sum (log|F| + v'F^-1 v); missing observations are skipped. The
Rauch-Tung-Striebel smoother runs backwards with J_t = P_t|t T' P_t+1|t^-1 and also returns the
lag-one covariances P_t+1,t|n = P_t+1|n J_t' that EM needs. `dfm_em` estimates a dynamic factor
model y_t = Lambda f_t + e_t, f_{t+1} = A f_t + u_t (Shumway-Stoffer EM, started from PCA). Both the
likelihood and the smoothed states are tested against a brute-force joint-Gaussian computation.
`tvp_regression` puts regression coefficients in the state (random-walk betas, Z_t = x_t'), chooses
the state-noise ratio q by maximum likelihood on a grid, and reduces exactly to OLS when q = 0.

## 10. Why individual components are unstable

Davis-Kahan sin(theta) theorem: if a symmetric matrix is perturbed by E, the angle between an
eigenvector and its perturbed version is bounded by about ||E|| / gap, where gap is the distance to
the nearest other eigenvalue. Sampling noise is such a perturbation, so components with close
eigenvalues swap and rotate between samples, while the subspace spanned by a well-separated group
of eigenvalues is stable. E2 confirms this on 60 years of data (Spearman 0.58 between relative
eigengap and year-to-year stability).
