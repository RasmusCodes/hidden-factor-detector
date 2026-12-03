# E2 - How stable are PCA components?

Pre-registered (Q2). Script `scripts/run_e2_stability.py`, analysis `scripts/analyze.py e2`,
tables `results/tables/e2_*.csv`.

**Design.** Calendar-year windows 1962-2024 (63). For each pair of windows (a, a+g), g = 1..10
(575 pairs), correlation PCA in both windows on the stocks common to both universes (n = 300-490);
similarity of the top-5 subspaces S5 = ||Va'Vb||^2 / 5, component cosines by rank and after
optimal matching, varimax-rotated matching, and eigengaps of window a. For adjacent years also a
same-structure benchmark (two Gaussian samples drawn from window a's own correlation matrix) and
principal component pursuit (robust PCA).

## Pre-registered results

| Hypothesis | Prediction | Result | Verdict |
|---|---|---|---|
| **H2** S5(adjacent years) > S5(five years apart) | supported | 0.495 vs 0.423, mean difference +0.064, t = 4.93 (Newey-West, lag 5), Holm p = 1e-5 | **supported** |
| H2-s1 eigengap predicts component stability (Davis-Kahan) | positive | Spearman 0.58, window-cluster bootstrap 95% CI [0.51, 0.64] | supported |
| H2-s2 varimax raises matched similarity of the top 5 | supported | 0.80 vs 0.55, +0.25, t = 18.8 | supported |
| H2-s3 median PC1 cosine >= 0.95; PCs 2-5 < 0.8 | as stated | PC1 0.972; PC2 0.65, PC3 0.39, PC4 0.22, PC5 0.16 | holds |
| H2-s4 robust PCA gives higher adjacent S5 | yes | 0.519 vs 0.495, +0.024, t = 3.3, p = 0.0008 | supported (small) |
| H2-s5 benchmark (descriptive) | - | same-structure S5 0.59; observed 0.495 (ratio 0.84); observed below the benchmark in 94% of years | - |

![stability](figures/e2_stability.png)

## By era (start window)

| Era | Windows | H2 difference | t | Davis-Kahan Spearman | varimax gain | adjacent S5 | median PC1 cosine |
|---|---|---|---|---|---|---|---|
| A 1963-1979 | 17 | +0.027 | 3.5 | 0.52 | +0.31 | 0.32 | 0.965 |
| B 1980-1999 | 20 | +0.060 | 2.9 | 0.46 | +0.26 | 0.50 | 0.970 |
| C 2000-2012 | 13 | +0.102 | 7.3 | 0.58 | +0.25 | 0.63 | 0.981 |
| D 2013-2024 | 7 | +0.104 | 4.5 | 0.68 | +0.19 | 0.61 | 0.971 |

(Every column uses the start windows that have a partner five years later, so era D covers start
years 2013-2019 only.)

H2 has the same sign and is significant in every era (period-robust by the pre-registered rule).

## Reading

- PC1, the market, is essentially fixed (|cos| 0.97 year to year). Individual components after
  the second are not stable objects: the third to fifth eigenvectors of adjacent years have
  median |cos| 0.16-0.39. That instability is mostly a matter of nearly equal eigenvalues
  (Davis-Kahan: the smaller the relative eigengap, the less stable the eigenvector; Spearman 0.58),
  so components rotate into each other.
- The subspace they span is far more stable than its basis vectors, and a varimax rotation of the
  top five loadings recovers much more stable factors (matched similarity 0.80 vs 0.55), because
  rotated factors line up with industries, which persist. Practical consequence: read PC1 and PC2
  directly, and work with rotated factors or whole subspaces beyond that.
- The structure genuinely drifts: similarity falls with the gap between windows (0.495 at one
  year, 0.42 at five, 0.40 at ten) and adjacent years are less alike than two samples of the same
  structure would be (0.495 vs 0.59).
- Stability itself rose over time (adjacent S5 from 0.32 in 1963-79 to about 0.62 since 2000), in
  step with the stronger factor structure found in E1.
- Robust PCA helps only slightly. On daily stock returns its "low-rank" part is not low rank
  (median rank 160 of about 250): stock returns are not a low-rank matrix plus a few sparse
  shocks, so principal component pursuit with the standard lambda acts as a mild winsorisation.
