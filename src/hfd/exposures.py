"""What is the portfolio exposed to? Economic factor betas, statistical components, risk
decomposition, identification of components, and hidden (cross-sector) latent factors.

Two kinds of factors are kept apart throughout:
- economically identified factors: observable return series with a meaning fixed in advance
  (market, value, rates, ...; hfd.factors). Exposures come from time-series regressions.
- statistical components: principal components of the asset returns themselves. They are
  ordered by variance and have no meaning until they are compared with identified factors
  (`identify_components`). A component that no identified factor explains is a latent risk.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import linalg as la
from . import nfactors as nf
from .pca import fit_pca
from .regression import multi_ols, ols


# ---------------------------------------------------------------------------------------------
# economic factor exposures
# ---------------------------------------------------------------------------------------------

def factor_regression(y: pd.Series, F: pd.DataFrame, hac_lags: int = 5, periods: int = 252) -> tuple[pd.DataFrame, dict]:
    """Time-series regression of a portfolio's returns on factor returns (Newey-West errors)."""
    df = pd.concat([y.rename("_y"), F], axis=1, join="inner").dropna()
    res = ols(df["_y"].to_numpy(), df[F.columns].to_numpy(), hac_lags=hac_lags, names=list(F.columns))
    tab = pd.DataFrame({"beta": res.params[1:], "se": res.bse[1:], "t": res.tvalues[1:], "p": res.pvalues[1:]},
                       index=F.columns)
    resid_vol = float(np.std(res.resid, ddof=len(res.params)) * np.sqrt(periods))
    stats = {"alpha_ann": float(res.params[0] * periods), "alpha_t": float(res.tvalues[0]), "r2": res.rsquared,
             "r2_adj": res.rsquared_adj, "resid_vol_ann": resid_vol, "n": res.nobs,
             "start": str(df.index.min().date()), "end": str(df.index.max().date())}
    return tab, stats


def asset_betas(R: pd.DataFrame, F: pd.DataFrame) -> dict:
    """Betas of every asset on the same factors (rows where all factors exist; per-asset rows
    where that asset has data). Returns B (assets x factors), alpha, resid_var, r2, resid frame."""
    df = pd.concat([R, F], axis=1, join="inner")
    df = df[df[F.columns].notna().all(axis=1)]
    Fm = df[F.columns].to_numpy()
    Rm = df[R.columns].to_numpy()
    if not np.isnan(Rm).any():
        out = multi_ols(Rm, Fm)
        resid = pd.DataFrame(out["resid"], index=df.index, columns=R.columns)
        return {"B": pd.DataFrame(out["B"], index=R.columns, columns=F.columns),
                "alpha": pd.Series(out["alpha"], index=R.columns), "resid_var": pd.Series(out["resid_var"], index=R.columns),
                "r2": pd.Series(out["r2"], index=R.columns), "resid": resid}
    B, al, rv, r2 = [], [], [], []
    resid = pd.DataFrame(np.nan, index=df.index, columns=R.columns)
    for j, a in enumerate(R.columns):
        ok = ~np.isnan(Rm[:, j])
        o = multi_ols(Rm[ok, j][:, None], Fm[ok])
        B.append(o["B"][0])
        al.append(o["alpha"][0])
        rv.append(o["resid_var"][0])
        r2.append(o["r2"][0])
        resid.loc[df.index[ok], a] = o["resid"][:, 0]
    return {"B": pd.DataFrame(B, index=R.columns, columns=F.columns), "alpha": pd.Series(al, index=R.columns),
            "resid_var": pd.Series(rv, index=R.columns), "r2": pd.Series(r2, index=R.columns), "resid": resid}


def factor_risk_decomposition(w: pd.Series, B: pd.DataFrame, F_cov: pd.DataFrame, resid_var: pd.Series,
                              periods: int = 252) -> dict:
    """Split portfolio variance into factor and specific parts (annualised).

    Sigma = B Omega B' + D. With x = B'w (portfolio factor exposures), factor k contributes
    x_k (Omega x)_k (Euler allocation; contributions sum to x'Omega x, can be negative when factors
    hedge each other), specific risk sum_i w_i^2 d_i, and asset i contributes w_i (Sigma w)_i.
    """
    w = w.reindex(B.index).fillna(0.0)
    x = B.T @ w
    Om = F_cov.loc[B.columns, B.columns].to_numpy()
    xv = x.to_numpy()
    fac = xv * (Om @ xv)
    spec = float(np.sum(w.to_numpy() ** 2 * resid_var.reindex(B.index).to_numpy()))
    total_f = float(xv @ Om @ xv)
    total = total_f + spec
    Bm = B.to_numpy()
    Sw = Bm @ (Om @ (Bm.T @ w.to_numpy())) + resid_var.reindex(B.index).to_numpy() * w.to_numpy()
    by_asset = pd.Series(w.to_numpy() * Sw * periods, index=B.index)
    return {
        "total_var": total * periods, "total_vol": float(np.sqrt(total * periods)),
        "factor_var": total_f * periods, "specific_var": spec * periods,
        "factor_share": total_f / total if total > 0 else np.nan,
        "exposures": x,
        "by_factor": pd.Series(fac * periods, index=B.columns),
        "by_factor_share": pd.Series(fac / total, index=B.columns),
        "by_asset": by_asset, "by_asset_share": by_asset / (total * periods),
    }


# ---------------------------------------------------------------------------------------------
# statistical components
# ---------------------------------------------------------------------------------------------

def pca_decomposition(R: pd.DataFrame, w: pd.Series | None = None, k: int = 5, standardize: bool = False,
                      periods: int = 252) -> dict:
    """PCA of complete asset returns and the portfolio's risk by principal component."""
    X = R.dropna(how="any")
    res = fit_pca(X.to_numpy(), n_components=k, standardize=standardize)
    names = [f"PC{j + 1}" for j in range(res.k)]
    out = {"pca": res, "assets": list(X.columns), "dates": X.index,
           "loadings": pd.DataFrame(res.loadings, index=X.columns, columns=names),
           "components": pd.DataFrame(res.components, index=X.columns, columns=names),
           "scores": pd.DataFrame(res.transform(X.to_numpy()), index=X.index, columns=names),
           "eigenvalues": res.eigenvalues,
           "explained": pd.Series(res.explained_variance_ratio, index=names),
           "mp_edge": nf.mp_edge(X.shape[1], X.shape[0]) if standardize else None}
    if w is not None:
        ww = w.reindex(X.columns).fillna(0.0).to_numpy()
        if standardize:
            ww = ww * res.scale                     # weights on standardised returns
        f = res.components.T @ ww
        lam = res.eigenvalues[: res.k]
        fac = lam * f * f
        total = float(ww @ (la.sample_cov(((X.to_numpy() - res.mean) / res.scale)) @ ww))
        spec = max(total - float(fac.sum()), 0.0)
        out["port_exposure"] = pd.Series(f, index=names)
        out["port_var_by_pc"] = pd.Series(fac * periods, index=names)
        out["port_var_share"] = pd.Series(np.append(fac, spec) / total, index=names + ["residual"])
        out["port_total_vol"] = float(np.sqrt(total * periods))
        p = np.append(fac, spec) / total
        p = p[p > 0]
        out["port_enb"] = float(np.exp(-np.sum(p * np.log(p))))
    return out


def canonical_correlations(X: np.ndarray, Y: np.ndarray) -> np.ndarray:
    """Canonical correlations between the column spaces of centred X and Y (Bjorck-Golub):
    singular values of Qx'Qy where X = Qx Rx, Y = Qy Ry."""
    Xc, _ = la.center(X)
    Yc, _ = la.center(Y)
    Qx, _ = la.householder_qr(Xc)
    Qy, _ = la.householder_qr(Yc)
    return np.clip(la.svd(Qx.T @ Qy)[1], 0.0, 1.0)


def identify_components(scores: pd.DataFrame, F: pd.DataFrame, r2_identified: float = 0.5,
                        r2_partial: float = 0.2) -> tuple[pd.DataFrame, pd.DataFrame, np.ndarray]:
    """Compare statistical components with identified factors.

    Returns (per-component table, per-factor table, canonical correlations):
    - component j: R^2 of its scores on all factors, the three largest standardised coefficients,
      the best single factor and its correlation, and a label: identified (R^2 >= 0.5), partly
      identified (>= 0.2) or latent;
    - factor m: R^2 of the factor on the k component scores (how much of it lives in the PC space).
    """
    df = pd.concat([scores, F], axis=1, join="inner").dropna()
    S = df[scores.columns].to_numpy()
    Fm = df[F.columns].to_numpy()
    Fz = (Fm - Fm.mean(0)) / Fm.std(0, ddof=1)
    rows = []
    for j, c in enumerate(scores.columns):
        y = S[:, j]
        yz = (y - y.mean()) / y.std(ddof=1)
        o = multi_ols(yz[:, None], Fz)
        coefs = pd.Series(o["B"][0], index=F.columns)
        top = coefs.abs().sort_values(ascending=False).index[:3]
        corr = pd.Series([np.corrcoef(y, Fm[:, m])[0, 1] for m in range(Fm.shape[1])], index=F.columns)
        best = corr.abs().idxmax()
        r2 = float(o["r2"][0])
        label = "identified" if r2 >= r2_identified else ("partly identified" if r2 >= r2_partial else "latent")
        rows.append({"component": c, "r2": r2, "label": label,
                     "drivers": ", ".join(f"{t} {coefs[t]:+.2f}" for t in top),
                     "best_factor": best, "best_corr": float(corr[best])})
    comp = pd.DataFrame(rows).set_index("component")
    frows = []
    Sz = (S - S.mean(0)) / S.std(0, ddof=1)
    for m, f in enumerate(F.columns):
        o = multi_ols(Fz[:, m][:, None], Sz)
        frows.append({"factor": f, "r2_on_components": float(o["r2"][0])})
    fac = pd.DataFrame(frows).set_index("factor")
    cc = canonical_correlations(S, Fm)
    return comp, fac, cc


# ---------------------------------------------------------------------------------------------
# hidden factors beyond the obvious classification
# ---------------------------------------------------------------------------------------------

def group_factors(R: pd.DataFrame, groups: pd.Series, market: pd.Series | None = None, min_size: int = 2) -> pd.DataFrame:
    """Equal-weighted group (sector) returns minus the market (or minus the all-asset mean)."""
    g = groups.reindex(R.columns)
    mkt = R.mean(axis=1) if market is None else market.reindex(R.index)
    out = {}
    for name, members in g.groupby(g).groups.items():
        if len(members) >= min_size:
            out[f"G:{name}"] = R[list(members)].mean(axis=1) - mkt
    return pd.DataFrame(out, index=R.index)


def residual_pca(R: pd.DataFrame, known: pd.DataFrame, k: int = 5) -> dict:
    """Remove the known factors (e.g. market + sectors) by regression, then PCA of the residual
    correlation matrix. Eigenvalues above the Marchenko-Pastur edge are common structure that the
    known factors do not explain."""
    X = pd.concat([R, known], axis=1, join="inner").dropna()
    Rm = X[R.columns].to_numpy()
    o = multi_ols(Rm, X[known.columns].to_numpy())
    resid = pd.DataFrame(o["resid"], index=X.index, columns=R.columns)
    res = fit_pca(resid.to_numpy(), n_components=k, standardize=True)
    names = [f"RPC{j + 1}" for j in range(res.k)]
    T, N = resid.shape
    edge = nf.mp_edge(N, T)
    return {"resid": resid, "pca": res,
            "loadings": pd.DataFrame(res.loadings, index=R.columns, columns=names),
            "scores": pd.DataFrame(res.transform(resid.to_numpy()), index=resid.index, columns=names),
            "eigenvalues": res.eigenvalues, "mp_edge": edge, "n_above_edge": int(np.sum(res.eigenvalues > edge)),
            "r2_known": pd.Series(o["r2"], index=R.columns)}


def describe_component(loadings: pd.Series, groups: pd.Series | None = None, top: int = 15) -> pd.DataFrame:
    """Largest positive and negative loadings of one component with their groups."""
    s = loadings.sort_values()
    sel = pd.concat([s.tail(top)[::-1], s.head(top)])
    df = pd.DataFrame({"loading": sel})
    if groups is not None:
        df["group"] = groups.reindex(df.index).to_numpy()
    return df


def group_spread(loadings: pd.Series, groups: pd.Series, top: int = 30, sign: int = 1) -> dict:
    """How many groups (sectors) the `top` largest same-sign loadings come from."""
    s = (sign * loadings).sort_values(ascending=False).head(top)
    g = groups.reindex(s.index)
    counts = g.value_counts()
    return {"n_groups": int(counts.size), "counts": counts, "members": list(s.index)}


def overlap_table(w: pd.Series, loadings: pd.DataFrame, groups: pd.Series) -> pd.DataFrame:
    """Portfolio exposure to each latent component, split by group: sum over holdings in a group of
    w_i * loading_i. A component with sizeable same-sign exposure in several groups is a hidden
    overlap: diversification across those groups does not diversify that risk."""
    ww = w.reindex(loadings.index).fillna(0.0)
    contrib = loadings.mul(ww, axis=0)
    contrib["group"] = groups.reindex(loadings.index).fillna("?").to_numpy()
    return contrib.groupby("group").sum()


def concentration(w: pd.Series, R: pd.DataFrame, periods: int = 252) -> dict:
    """Concentration measures for weights w on complete returns R."""
    X = R.dropna(how="any")
    ww = w.reindex(X.columns).fillna(0.0).to_numpy()
    S = la.sample_cov(X.to_numpy())
    lam, V = la.eigh(S)
    lam = np.clip(lam, 0, None)
    f = V.T @ ww
    c = lam * f * f
    tot = float(c.sum())
    p = c / tot
    pp = p[p > 0]
    sd = np.sqrt(np.diag(S))
    rc = ww * (S @ ww)
    return {"n_eff_names": float(1.0 / np.sum(ww ** 2)), "enb_all_pcs": float(np.exp(-np.sum(pp * np.log(pp)))),
            "pc1_share": float(p[0]), "diversification_ratio": float(ww @ sd / np.sqrt(tot)),
            "vol": float(np.sqrt(tot * periods)),
            "top_risk": pd.Series(rc / rc.sum(), index=X.columns).sort_values(ascending=False).head(10)}
