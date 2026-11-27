"""How exposures and the latent structure change over time.

- rolling and Kalman (random-walk) betas on identified factors;
- rolling structure: average correlation, share of variance in PC1, absorption ratio, the
  portfolio's PC1 share and effective number of bets (increasing concentration);
- correlation breakdowns: Jennrich test of equal correlation matrices between consecutive windows;
- beta-change (Chow-type Wald) test;
- emerging latent factors: count of residual eigenvalues above the Marchenko-Pastur edge after the
  known factors are removed, window by window, with the names that load on a newly appearing one.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats as sps

from . import linalg as la
from . import nfactors as nf
from .dfm import tvp_regression
from .pca import fit_pca
from .regression import multi_ols, ols, rolling_ols
from .stats import jennrich


def rolling_betas(y: pd.Series, F: pd.DataFrame, window: int, step: int = 5) -> pd.DataFrame:
    df = pd.concat([y.rename("_y"), F], axis=1, join="inner").dropna()
    ends, params = rolling_ols(df["_y"].to_numpy(), df[F.columns].to_numpy(), window, step)
    if len(ends) == 0:
        return pd.DataFrame(columns=["alpha"] + list(F.columns))
    return pd.DataFrame(params, index=df.index[ends], columns=["alpha"] + list(F.columns))


def kalman_betas(y: pd.Series, F: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, float]:
    """Random-walk betas (Kalman smoother). Returns (betas, standard errors, chosen q)."""
    df = pd.concat([y.rename("_y"), F], axis=1, join="inner").dropna()
    res = tvp_regression(df["_y"].to_numpy(), df[F.columns].to_numpy())
    cols = ["alpha"] + list(F.columns)
    return (pd.DataFrame(res.beta_smooth, index=df.index, columns=cols),
            pd.DataFrame(res.se_smooth, index=df.index, columns=cols), res.q)


def rolling_structure(R: pd.DataFrame, w: pd.Series | None, window: int, step: int, k: int = 5,
                      ar_frac: float = 0.2) -> pd.DataFrame:
    """Window-by-window: mean pairwise correlation, PC1 share, absorption ratio (top ar_frac of the
    eigenvalues), and for the portfolio its share of variance from PC1 and its effective number of
    bets over all principal components."""
    rows = []
    vals = R.to_numpy(dtype=float)
    for end in range(window, len(R) + 1, step):
        blk = vals[end - window: end]
        keep = ~np.isnan(blk).any(axis=0)
        if keep.sum() < 3:
            continue
        X = blk[:, keep]
        S = la.sample_cov(X)
        C, sd = la.cov_to_corr(S)
        lam_c = np.clip(la.eigvalsh(C), 0, None)
        N = X.shape[1]
        n_ar = max(1, int(round(ar_frac * N)))
        row = {"date": R.index[end - 1], "N": N,
               "mean_corr": float((C.sum() - N) / (N * (N - 1))),
               "pc1_share": float(lam_c[0] / lam_c.sum()),
               "absorption": float(lam_c[:n_ar].sum() / lam_c.sum()),
               "mp_count": nf.mp_count(lam_c, N, X.shape[0])}
        if w is not None:
            ww = w.reindex(R.columns[keep]).fillna(0.0).to_numpy()
            lam, V = la.eigh(S)
            lam = np.clip(lam, 0, None)
            f = V.T @ ww
            c = lam * f * f
            tot = float(c.sum())
            if tot > 0:
                p = c / tot
                pp = p[p > 0]
                row.update({"port_vol": float(np.sqrt(tot * 252)), "port_pc1_share": float(p[0]),
                            "port_enb": float(np.exp(-np.sum(pp * np.log(pp))))})
        rows.append(row)
    return pd.DataFrame(rows).set_index("date")


def absorption_ratio(R: pd.DataFrame, window: int = 500, halflife: float = 250, frac: float = 0.2,
                     step: int = 1, min_assets: int = 5) -> pd.DataFrame:
    """Kritzman-Li-Page-Rigobon absorption ratio on an EWMA covariance of the last `window` days,
    computed every `step` days on the assets with complete data in the window. Also returns the
    PC1 share of the same matrix."""
    vals = R.to_numpy(dtype=float)
    rows = []
    for end in range(window, len(R) + 1, step):
        blk = vals[end - window: end]
        keep = ~np.isnan(blk).any(axis=0)
        if keep.sum() < min_assets:
            continue
        S = la.ewma_cov(blk[:, keep], halflife=halflife)
        lam = np.clip(la.eigvalsh(S), 0, None)
        n = max(1, int(round(frac * keep.sum())))
        rows.append({"date": R.index[end - 1], "N": int(keep.sum()), "n_eig": n,
                     "AR": float(lam[:n].sum() / lam.sum()), "PC1": float(lam[0] / lam.sum())})
    return pd.DataFrame(rows).set_index("date")


def standardized_shift(series: pd.Series, short: int = 15, long: int = 252) -> pd.Series:
    """(mean of the last `short` values - mean of the last `long`) / std of the last `long`."""
    m_s = series.rolling(short, min_periods=short).mean()
    m_l = series.rolling(long, min_periods=long).mean()
    sd_l = series.rolling(long, min_periods=long).std(ddof=1)
    return (m_s - m_l) / sd_l


def correlation_breakdowns(R: pd.DataFrame, window: int, step: int | None = None, alpha: float = 0.01,
                           min_change: float = 0.1) -> pd.DataFrame:
    """Jennrich test between consecutive non-overlapping windows (common complete assets); flags
    windows whose correlation matrix differs significantly AND whose mean correlation moved by at
    least `min_change`."""
    step = window if step is None else step
    vals = R.to_numpy(dtype=float)
    rows, prev = [], None
    for end in range(window, len(R) + 1, step):
        blk = vals[end - window: end]
        keep = ~np.isnan(blk).any(axis=0)
        cur = {"end": R.index[end - 1], "keep": keep, "blk": blk}
        if prev is not None:
            both = keep & prev["keep"]
            if both.sum() >= 3:
                C1 = np.corrcoef(prev["blk"][:, both], rowvar=False)
                C2 = np.corrcoef(blk[:, both], rowvar=False)
                n = int(both.sum())
                mc1 = (C1.sum() - n) / (n * (n - 1))
                mc2 = (C2.sum() - n) / (n * (n - 1))
                try:
                    jt = jennrich(C1, window, C2, window)
                    p = jt["p"]
                except Exception:
                    p = np.nan
                rows.append({"date": cur["end"], "mean_corr": mc2, "change": mc2 - mc1, "jennrich_p": p,
                             "flag": bool(p < alpha and abs(mc2 - mc1) >= min_change)})
        prev = cur
    return pd.DataFrame(rows).set_index("date") if rows else pd.DataFrame()


def beta_change_test(y: pd.Series, F: pd.DataFrame, split: pd.Timestamp, hac_lags: int = 5) -> pd.DataFrame:
    """Chow-type test: y = a + b'F + 1{t>split}(da + db'F) + e; Wald test of db = 0 (Newey-West),
    plus per-factor before/after betas and t-statistics of the change."""
    df = pd.concat([y.rename("_y"), F], axis=1, join="inner").dropna()
    post = (df.index > pd.Timestamp(split)).astype(float)
    X = np.column_stack([df[F.columns].to_numpy(), post, df[F.columns].to_numpy() * post[:, None]])
    names = list(F.columns) + ["post"] + [f"d_{c}" for c in F.columns]
    res = ols(df["_y"].to_numpy(), X, hac_lags=hac_lags, names=names)
    k = len(F.columns)
    idx = np.arange(2 + k, 2 + 2 * k)
    d = res.params[idx]
    V = res.cov[np.ix_(idx, idx)]
    wald = float(d @ la.cho_solve(la.cholesky(V), d))
    p = float(sps.chi2.sf(wald, k))
    tab = pd.DataFrame({"before": res.params[1: 1 + k], "after": res.params[1: 1 + k] + d, "change": d,
                        "t_change": d / np.sqrt(np.diag(V))}, index=F.columns)
    tab.attrs.update({"wald": wald, "p": p, "split": str(pd.Timestamp(split).date())})
    return tab


def emerging_factors(R: pd.DataFrame, known: pd.DataFrame, window: int, step: int, top: int = 10,
                     groups: pd.Series | None = None) -> pd.DataFrame:
    """Window-by-window residual PCA after removing the known factors. Reports the number of residual
    correlation eigenvalues above the Marchenko-Pastur edge, the largest one relative to the edge,
    and the names with the largest |loading| on residual PC1. A window is flagged 'new' when the
    count exceeds the maximum of all previous windows."""
    df = pd.concat([R, known], axis=1, join="inner")
    rows = []
    max_prev = None
    for end in range(window, len(df) + 1, step):
        blk = df.iloc[end - window: end]
        Fk = blk[known.columns]
        if Fk.isna().any().any():
            continue
        A = blk[R.columns]
        A = A.loc[:, A.notna().all()]
        if A.shape[1] < 5:
            continue
        o = multi_ols(A.to_numpy(), Fk.to_numpy())
        res = fit_pca(o["resid"], n_components=1, standardize=True)
        edge = nf.mp_edge(A.shape[1], A.shape[0])
        count = int(np.sum(res.eigenvalues > edge))
        load = pd.Series(res.loadings[:, 0], index=A.columns)
        names = load.abs().sort_values(ascending=False).head(top).index
        lab = [f"{n}{'+' if load[n] > 0 else '-'}" + (f" ({groups.get(n, '?')})" if groups is not None else "") for n in names]
        new = max_prev is not None and count > max_prev
        rows.append({"date": blk.index[-1], "N": A.shape[1], "n_above_edge": count,
                     "top_eig_over_edge": float(res.eigenvalues[0] / edge), "new": new,
                     "rpc1_top": ", ".join(lab)})
        max_prev = count if max_prev is None else max(max_prev, count)
    return pd.DataFrame(rows).set_index("date") if rows else pd.DataFrame()
