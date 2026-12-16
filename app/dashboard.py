"""Hidden Factor Detector - local dashboard.

    streamlit run app/dashboard.py --server.port 8812

Data: upload holdings + returns CSVs, or use a sample (49 Ken French industries; a 20-stock S&P 500
sample if the local S&P 500 panel was built by scripts/build_data.py: Yahoo prices to 2026-11-12,
continued by Alpaca once the overlap test of docs/alpaca_overlap_rule.md has passed).
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))

import charts as ch                                            # noqa: E402
from hfd import dynamics, exposures, nfactors, rotation, shocks  # noqa: E402
from hfd import factors as fl                                  # noqa: E402
from hfd.io import PERIODS_PER_YEAR, align_portfolio, infer_frequency, read_holdings_csv, read_returns_csv  # noqa: E402
from hfd.paths import PROCESSED, SAMPLES                       # noqa: E402

st.set_page_config(page_title="Hidden Factor Detector", layout="wide")
try:
    DARK = st.context.theme.type == "dark"
except Exception:                                              # pragma: no cover
    DARK = False
LOCAL = ROOT / "data" / "samples_local"


# ---------------------------------------------------------------------------------------------
# loaders
# ---------------------------------------------------------------------------------------------

@st.cache_data(show_spinner=False)
def factor_library() -> pd.DataFrame | None:
    p = PROCESSED / "factors_daily.parquet"
    if not p.exists():
        return None
    df = pd.read_parquet(p)
    df.index = pd.DatetimeIndex(df.index)
    return df


@st.cache_data(show_spinner=False)
def data_manifest() -> dict | None:
    p = PROCESSED / "manifest.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def data_end_line(man: dict | None) -> str:
    """One line with each source's last observation (manifest 'series_end', written by hfd.build)."""
    if not man or "series_end" not in man:
        return "Data end dates: no manifest with end dates (run python -u scripts/refresh_data.py)."
    parts = []
    for r in man["series_end"]:
        end = (r["end"] or "n/a")[:7] if "861M" in r["source"] else (r["end"] or "n/a")
        tag = " (retired)" if r.get("retired") else ("" if r.get("refreshable", True) else " (frozen)")
        parts.append(f"{r.get('short', r['source'])} {end}{tag}")
    return "Data to: " + " · ".join(parts) + f" | built {man['built_utc'][:10]}"


@st.cache_data(show_spinner=False)
def gics_info() -> tuple[pd.DataFrame | None, pd.DataFrame | None, pd.DataFrame | None]:
    g = PROCESSED / "gics.csv"
    s = PROCESSED / "gics_sectors_daily.parquet"
    p = PROCESSED / "sp500_free_daily.parquet"
    gics = pd.read_csv(g, index_col=0) if g.exists() else None
    sect = pd.read_parquet(s) if s.exists() else None
    panel = pd.read_parquet(p) if p.exists() else None
    for d in (sect, panel):
        if d is not None:
            d.index = pd.DatetimeIndex(d.index)
    return gics, sect, panel


@st.cache_data(show_spinner=False)
def parse_inputs(hold_bytes: bytes, ret_bytes: bytes, kind: str):
    R, rrep = read_returns_csv(io.BytesIO(ret_bytes), kind=kind)
    H, hrep = read_holdings_csv(io.BytesIO(hold_bytes))
    return R, H, rrep.text(), hrep.text()


def sample_bytes(name: str) -> tuple[bytes, bytes]:
    if name == "ind":
        return (SAMPLES / "industries49_holdings.csv").read_bytes(), (SAMPLES / "industries49_returns.csv").read_bytes()
    return (LOCAL / "sp500_stocks_holdings.csv").read_bytes(), (LOCAL / "sp500_stocks_returns.csv").read_bytes()


# ---------------------------------------------------------------------------------------------
# cached analytics
# ---------------------------------------------------------------------------------------------

@st.cache_data(show_spinner="Factor regressions...")
def run_exposures(Rh: pd.DataFrame, w: pd.Series, lib: pd.DataFrame, names: tuple, periods: int):
    rp = (Rh * w).sum(axis=1).rename("portfolio")
    A, F = fl.align(pd.concat([rp, Rh], axis=1), lib, list(names) + ["RF"])
    rf = F.pop("RF") if "RF" in F else pd.Series(0.0, index=F.index)
    y = A["portfolio"] - rf
    lags = 5 if periods == 252 else 3
    tab, stats = exposures.factor_regression(y, F, hac_lags=lags, periods=periods)
    ab = exposures.asset_betas(A[Rh.columns].sub(rf, axis=0), F)
    dec = exposures.factor_risk_decomposition(w, ab["B"], F.cov(), ab["resid_var"], periods=periods)
    return tab, stats, dec, ab["B"], F, y


@st.cache_data(show_spinner="Principal components...")
def run_pca(X: pd.DataFrame, w: pd.Series, k: int, n_perm: int, periods: int):
    corr = exposures.pca_decomposition(X, None, k=k, standardize=True)
    cov = exposures.pca_decomposition(X, w.reindex(X.columns).fillna(0.0), k=k, standardize=False, periods=periods)
    T, N = X.shape
    kmax = max(1, min(20, N - 7))
    crit = nfactors.all_criteria(X.to_numpy(), kmax=kmax, n_perm=0)
    pa_thr = None
    if n_perm:
        crit["PA"], pa_thr = nfactors.parallel_analysis(X.to_numpy(), n_perm=n_perm, kmax=kmax)
    return corr, cov, crit, pa_thr


@st.cache_data(show_spinner="Hidden-factor scan...")
def run_hidden(X: pd.DataFrame, known: pd.DataFrame, k: int):
    return exposures.residual_pca(X, known, k=k)


@st.cache_data(show_spinner="Rolling analysis...")
def run_rolling(y: pd.Series, F: pd.DataFrame, X: pd.DataFrame, w: pd.Series, window: int, step: int, k: int):
    rb = dynamics.rolling_betas(y, F, window, step)
    rs = dynamics.rolling_structure(X, w.reindex(X.columns).fillna(0.0), window, step, k=k)
    return rb, rs


@st.cache_data(show_spinner="Kalman smoother...")
def run_kalman(y: pd.Series, F: pd.DataFrame):
    return dynamics.kalman_betas(y, F)


@st.cache_data(show_spinner="Scanning for emerging factors...")
def run_emerging(X: pd.DataFrame, known: pd.DataFrame, window: int, step: int, groups: pd.Series):
    return dynamics.emerging_factors(X, known, window, step, groups=groups)


@st.cache_data(show_spinner="Correlation breakdown tests...")
def run_breakdowns(X: pd.DataFrame, window: int):
    return dynamics.correlation_breakdowns(X, window)


def table_view(df: pd.DataFrame, label: str = "Table view", fmt: str | None = None) -> None:
    with st.expander(label):
        st.dataframe(df.style.format(fmt) if fmt else df, width="stretch")


def pct(x: float, d: int = 1) -> str:
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{100 * x:.{d}f}%"


# ---------------------------------------------------------------------------------------------
# sidebar: data and the one filter row
# ---------------------------------------------------------------------------------------------

st.sidebar.title("Hidden Factor Detector")
lib = factor_library()
gics, gics_sect, sp_panel = gics_info()
options = ["Sample: 49 industries (Ken French)"]
if (LOCAL / "sp500_stocks_returns.csv").exists():
    options.append("Sample: 20 S&P 500 stocks (local)")
options.append("Upload CSV files")
source = st.sidebar.radio("Data", options)
kind = "auto"
group_map = pd.Series(dtype=object)
if source.startswith("Sample: 49") and (SAMPLES / "industries49_groups.csv").exists():
    group_map = pd.read_csv(SAMPLES / "industries49_groups.csv").set_index("asset")["group"]
if source == "Upload CSV files":
    hf = st.sidebar.file_uploader("Holdings CSV (asset, weight | value | quantity+price, optional sector)", type=["csv", "txt"])
    rf_ = st.sidebar.file_uploader("Returns or prices CSV (wide or long)", type=["csv", "txt"])
    gf = st.sidebar.file_uploader("Optional: asset groups CSV (asset, group) for assets you do not hold", type=["csv", "txt"])
    kind = st.sidebar.selectbox("Values are", ["auto", "returns", "prices"])
    if gf is not None:
        try:
            gm = pd.read_csv(io.BytesIO(gf.getvalue()))
            group_map = gm.set_index(gm.columns[0])[gm.columns[1]].astype(str)
        except Exception as exc:
            st.sidebar.warning(f"Groups file not read: {exc}")
    if hf is None or rf_ is None:
        st.title("Hidden Factor Detector")
        st.info("Upload a holdings file and a returns (or prices) file, or pick a sample in the sidebar. "
                "Formats are described in docs/csv_format.md.")
        st.stop()
    hb, rb_ = hf.getvalue(), rf_.getvalue()
else:
    hb, rb_ = sample_bytes("ind" if source.startswith("Sample: 49") else "sp")
try:
    R_all, H, rrep_text, hrep_text = parse_inputs(hb, rb_, kind)
except Exception as exc:
    st.error(f"Could not read the files: {exc}")
    st.stop()

freq = infer_frequency(R_all.index)
periods = PERIODS_PER_YEAR.get(freq, 252)
w_full, arep = align_portfolio(H, R_all)
groups_h = H.set_index("asset")["group"] if "group" in H else pd.Series(dtype=object)

universe_opts = ["Assets in the returns file"]
if sp_panel is not None and freq == "daily" and np.mean([a in sp_panel.columns for a in w_full.index]) > 0.5:
    universe_opts.append("Returns file + local S&P 500 panel")
universe = st.sidebar.radio("Universe for statistical factors", universe_opts,
                            help="Principal components are estimated on this universe; the portfolio is decomposed on them.")

d0, d1 = R_all.index.min().to_pydatetime(), R_all.index.max().to_pydatetime()
period = st.sidebar.slider("Sample period", min_value=d0, max_value=d1, value=(d0, d1), format="YYYY-MM-DD")
included = st.sidebar.multiselect("Included holdings", list(w_full.index), default=list(w_full.index))
if not included:
    st.warning("Select at least one holding.")
    st.stop()
fac_avail = [c for c in (lib.columns if lib is not None else []) if c != "RF"]
# since 2026-12-16 OIL is the EIA spot series (OIL_EIA): offer it once. In the research vintage OIL is
# still the Yahoo futures series, and both are offered.
oil_is_spot = lib is not None and {"OIL", "OIL_EIA"} <= set(lib.columns) and lib["OIL"].equals(lib["OIL_EIA"])
if oil_is_spot:
    fac_avail = [c for c in fac_avail if c != "OIL_EIA"]


def factor_label(f: str) -> str:
    if f == "OIL" and lib is not None and "OIL" in lib.columns and not oil_is_spot:
        return "OIL - Oil (WTI front-month futures, Yahoo; research vintage)"
    return f"{f} - {fl.FACTOR_INFO.get(f, {}).get('label', f)}"


default_f = [f for f in fl.F_DASHBOARD if f in fac_avail]
if lib is not None:
    cover = lib.loc[pd.Timestamp(period[0]):pd.Timestamp(period[1]), default_f].notna().mean()
    default_f = [f for f in default_f if cover.get(f, 0) > 0.95]
factor_names = st.sidebar.multiselect("Identified factors", fac_avail, default=default_f, format_func=factor_label)
k = st.sidebar.slider("Statistical components (k)", 1, 10, 5)
man = data_manifest()
with st.sidebar.expander("Data end dates and sources"):
    if not man or "series_end" not in man:
        st.caption("No manifest with end dates: run python -u scripts/refresh_data.py.")
    else:
        st.markdown("\n".join(f"- **{r['source']}**: {r['end'] or 'n/a'}" + ("" if r["status"] == "fetched" else f" ({r['status']})")
                              + f"  \n  {r['feeds']}" for r in man["series_end"]))
        st.caption(f"Built {man['built_utc'].replace('T', ' ')[:16]} UTC in {PROCESSED}. Refresh: python -u "
                   "scripts/refresh_data.py (weekly task 'hfd data refresh'). The published research results use the "
                   "frozen vintage data/vintages/research-2026-11-28 (set HFD_PROCESSED to reproduce them).")

# ---------------------------------------------------------------------------------------------
# prepared data
# ---------------------------------------------------------------------------------------------

lo, hi = pd.Timestamp(period[0]), pd.Timestamp(period[1])
R = R_all.loc[lo:hi]
w = w_full.reindex(included)
w = w / w.sum()
Rh = R[included].dropna(how="any")
if universe.startswith("Returns file +"):
    extra = sp_panel.loc[lo:hi]
    X = pd.concat([R, extra.drop(columns=[c for c in extra.columns if c in R.columns])], axis=1)
else:
    X = R
X = X.dropna(how="all")
X = X.loc[:, X.notna().mean() >= 0.98].dropna(how="any")
groups = pd.Series(index=X.columns, dtype=object)
if gics is not None:
    groups.update(gics["gics_sector"].reindex(X.columns))
groups.update(group_map.reindex(X.columns).dropna())
groups.update(groups_h.reindex(X.columns).dropna())
groups = groups.fillna("Other")
rp = (Rh * w).sum(axis=1)

st.title("Hidden Factor Detector")
st.caption(f"{source} | {freq} | holdings {len(w)} | statistical universe {X.shape[1]} assets x {X.shape[0]} dates | "
           f"{Rh.index.min().date()} .. {Rh.index.max().date()}")
st.caption(data_end_line(man))

TAB_NAMES = ["Portfolio", "Exposures", "Statistical factors", "Correlations", "Hidden factors", "Dynamics",
             "Shock simulator", "Research"]
# deep link: ?tab=Exposures opens that tab first (the order of the others is kept)
_want = st.query_params.get("tab")
_order = ([n for n in TAB_NAMES if n.lower().replace(" ", "") == str(_want).lower().replace(" ", "")]
          + [n for n in TAB_NAMES if n.lower().replace(" ", "") != str(_want).lower().replace(" ", "")]) if _want else TAB_NAMES
_objs = dict(zip(_order, st.tabs(_order)))
tabs = [_objs[n] for n in TAB_NAMES]

# ---------------------------------------------------------------------------------------------
# 1 Portfolio
# ---------------------------------------------------------------------------------------------
with tabs[0]:
    c = st.columns(5)
    ann = (1 + rp).prod() ** (periods / len(rp)) - 1
    vol = rp.std(ddof=1) * np.sqrt(periods)
    from hfd.stats import max_drawdown
    c[0].metric("Annualised return", pct(ann))
    c[1].metric("Volatility", pct(vol))
    c[2].metric("Max drawdown", pct(max_drawdown(rp.to_numpy())))
    c[3].metric("Holdings", f"{len(w)}")
    c[4].metric("Effective names (1/sum w^2)", f"{1 / np.sum(w.to_numpy() ** 2):.1f}")
    cum = (1 + rp).cumprod().rename("growth of 1").to_frame()
    st.plotly_chart(ch.lines(cum, DARK, "Portfolio growth (constant weights, rebalanced each period)", ytitle="value"),
                    width="stretch", theme=None)
    hold = pd.DataFrame({"weight": w, "group": groups_h.reindex(w.index)})
    st.dataframe(hold.style.format({"weight": "{:.2%}"}), width="stretch")
    with st.expander("Import report"):
        st.text(rrep_text + "\n\n" + hrep_text + "\n\n" + arep.text())

# ---------------------------------------------------------------------------------------------
# 2 Exposures
# ---------------------------------------------------------------------------------------------
exp_ok = lib is not None and len(factor_names) > 0
with tabs[1]:
    if not exp_ok:
        st.info("No factor library (run scripts/build_data.py) or no factors selected.")
    else:
        try:
            tab, stats_, dec, B, F, y = run_exposures(Rh, w, lib, tuple(factor_names), periods)
        except Exception as exc:
            st.error(f"Regression failed ({exc}). Try fewer factors or a period where all of them exist.")
            exp_ok = False
    if exp_ok:
        c = st.columns(4)
        c[0].metric("R-squared", f"{stats_['r2']:.2f}")
        c[1].metric("Alpha (annualised)", pct(stats_["alpha_ann"]), help=f"t = {stats_['alpha_t']:.2f}")
        c[2].metric("Residual volatility", pct(stats_["resid_vol_ann"]))
        c[3].metric("Observations", f"{stats_['n']}", help=f"{stats_['start']} .. {stats_['end']}")
        left, right = st.columns(2)
        left.plotly_chart(ch.beta_bars(tab, DARK), width="stretch", theme=None)
        shares = dec["by_factor_share"].copy()
        shares["specific"] = dec["specific_var"] / dec["total_var"]
        right.plotly_chart(ch.signed_bars(shares, DARK, f"Variance decomposition (total vol {pct(dec['total_vol'])})",
                                          "share of portfolio variance"), width="stretch", theme=None)
        table_view(tab.join(shares.rename("variance_share")), "Betas and variance shares (table)")
        top = dec["by_asset_share"].sort_values(ascending=False)
        st.plotly_chart(ch.signed_bars(top.head(20), DARK, "Risk contribution by holding (top 20)", "share of variance"),
                        width="stretch", theme=None)
        st.caption("Economically identified factors only. Betas from a time-series regression of the portfolio's "
                   "excess return on the selected factor returns; contributions are Euler allocations and can be "
                   "negative when factors hedge each other.")

# ---------------------------------------------------------------------------------------------
# 3 Statistical factors
# ---------------------------------------------------------------------------------------------
with tabs[2]:
    do_pa = st.checkbox("Parallel analysis (20 permutations, slower)", value=X.shape[1] <= 100)
    corr, cov, crit, pa_thr = run_pca(X, w, k, 20 if do_pa else 0, periods)
    c = st.columns(7)
    for i, key in enumerate(["MP", "BN_ICp2", "ER", "GR", "Onatski", "Kaiser", "PA"]):
        v = crit.get(key)
        c[i].metric({"MP": "Marchenko-Pastur", "BN_ICp2": "Bai-Ng ICp2", "ER": "Eigenvalue ratio", "GR": "Growth ratio",
                     "Onatski": "Onatski", "Kaiser": "Kaiser (>1)", "PA": "Parallel analysis"}[key],
                    "-" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{int(v)}")
    st.plotly_chart(ch.scree(corr["eigenvalues"], DARK, edge=corr["mp_edge"], pa=pa_thr), width="stretch", theme=None)
    rot = st.radio("Rotation of the loadings", ["none (principal components)", "varimax", "promax"], horizontal=True)
    L = corr["loadings"]
    if rot.startswith("varimax") and L.shape[1] > 1:
        Lr, _ = rotation.varimax(L.to_numpy())
        L = pd.DataFrame(Lr, index=L.index, columns=[f"F{j + 1}" for j in range(L.shape[1])])
    elif rot.startswith("promax") and L.shape[1] > 1:
        Lr, _, phi = rotation.promax(L.to_numpy())
        L = pd.DataFrame(Lr, index=L.index, columns=[f"F{j + 1}" for j in range(L.shape[1])])
    order = pd.DataFrame({"g": groups.reindex(L.index), "l": L.iloc[:, 0]}).sort_values(["g", "l"]).index
    Ls = L.loc[order]
    Ls.index = [f"{a} ({groups.get(a, '')})" for a in Ls.index]
    if len(Ls) > 120:
        st.caption(f"Showing the 120 assets with the largest loadings of {len(Ls)}.")
        Ls = Ls.loc[Ls.abs().max(axis=1).sort_values(ascending=False).index[:120]]
    st.plotly_chart(ch.heatmap(Ls, DARK, "Factor loadings (correlation of each asset with each component)", zmax=1.0),
                    width="stretch", theme=None)
    if exp_ok:
        comp, fac, cc = exposures.identify_components(corr["scores"], fl.align(corr["scores"], lib, factor_names)[1])
        st.subheader("Statistical components vs identified factors")
        st.dataframe(comp.style.format({"r2": "{:.2f}", "best_corr": "{:+.2f}"}), width="stretch")
        st.caption("A component is 'identified' when the selected factors explain at least half of its variance "
                   "(R2 >= 0.5), 'partly identified' at 0.2-0.5, otherwise 'latent'. Canonical correlations between the "
                   f"component space and the factor space: {', '.join(f'{x:.2f}' for x in cc[:5])}.")
    sh = cov["port_var_share"]
    st.plotly_chart(ch.signed_bars(sh, DARK, f"Portfolio variance by principal component (ENB {cov['port_enb']:.2f})",
                                   "share of variance"), width="stretch", theme=None)
    table_view(pd.DataFrame({"explained_variance": corr["explained"], "portfolio_exposure": cov["port_exposure"]}),
               "Explained variance and portfolio exposures (table)")

# ---------------------------------------------------------------------------------------------
# 4 Correlations
# ---------------------------------------------------------------------------------------------
with tabs[3]:
    ordering = st.radio("Order assets by", ["group, then first loading", "angle in the PC2-PC3 plane (clusters)"], horizontal=True)
    C = X.corr()
    if ordering.startswith("angle") and corr["loadings"].shape[1] >= 3:
        ang = np.arctan2(corr["loadings"].iloc[:, 2], corr["loadings"].iloc[:, 1])
        idx = ang.sort_values().index
    else:
        idx = pd.DataFrame({"g": groups.reindex(C.index), "l": corr["loadings"].iloc[:, 0].reindex(C.index)}).sort_values(["g", "l"]).index
    show = list(idx)[:150]
    Cm = C.loc[show, show]
    n = len(C)
    st.metric("Average pairwise correlation", f"{(C.to_numpy().sum() - n) / (n * (n - 1)):.2f}")
    st.plotly_chart(ch.heatmap(Cm, DARK, "Asset correlation matrix", zmax=1.0, height=min(900, 12 * len(Cm) + 160)),
                    width="stretch", theme=None)
    win = st.select_slider("Window for correlation-breakdown tests", [21, 63, 126, 252], value=63 if periods == 252 else 21)
    if X.shape[1] <= 60:
        bd = run_breakdowns(X, win)
        if len(bd):
            st.plotly_chart(ch.lines(bd[["mean_corr"]], DARK, "Mean correlation by window", ytitle="correlation"),
                            width="stretch", theme=None)
            flagged = bd[bd["flag"]]
            st.write(f"{len(flagged)} of {len(bd)} windows flagged (Jennrich p < 0.01 and mean correlation moved >= 0.10).")
            table_view(bd, "Breakdown tests (table)")
    else:
        st.caption("Jennrich tests run on at most 60 assets (choose the returns-file universe or fewer assets).")

# ---------------------------------------------------------------------------------------------
# 5 Hidden factors
# ---------------------------------------------------------------------------------------------
with tabs[4]:
    st.markdown("Residual structure **beyond the market and the obvious sector classification**: each asset's return is "
                "regressed on a market factor and group (sector) factors, and the residuals are searched for common "
                "components. Eigenvalues above the Marchenko-Pastur edge are shared risks that the classification misses.")
    mk = lib["MKT_SPY"].reindex(X.index) if lib is not None and "MKT_SPY" in lib else None
    if mk is None or mk.isna().mean() > 0.02:
        mk = X.mean(axis=1).rename("MKT_EW")
    gnames = sorted(groups.reindex(X.columns).unique())
    external = gics_sect is not None and all(f"G:{g}" in gics_sect.columns for g in gnames if g != "Other")
    if external:
        known = pd.concat([mk.rename("MKT"), gics_sect.reindex(X.index)[[f"G:{g}" for g in gnames if g != "Other"]]], axis=1).dropna()
        st.caption("Sector factors: GICS sectors built from all current S&P 500 members (external to the portfolio).")
    else:
        known = pd.concat([mk.rename("MKT"), exposures.group_factors(X, groups, market=mk)], axis=1).dropna()
        st.warning("Group factors are built from this universe itself. With few assets per group they absorb part of any "
                   "theme concentrated in a group and push residual eigenvalues above the edge (see docs/methods.md).")
    Xk = X.loc[known.index]
    try:
        res = run_hidden(Xk, known, min(k, 5))
    except Exception as exc:
        st.error(f"Residual PCA failed: {exc}")
        res = None
    if res is not None:
        c = st.columns(3)
        c[0].metric("Residual components above the edge", f"{res['n_above_edge']}")
        c[1].metric("Median R2 of market + groups", f"{res['r2_known'].median():.2f}")
        c[2].metric("Marchenko-Pastur edge", f"{res['mp_edge']:.2f}")
        st.plotly_chart(ch.scree(res["eigenvalues"], DARK, edge=res["mp_edge"], k_show=20), width="stretch", theme=None)
        comp = st.selectbox("Residual component", list(res["loadings"].columns))
        dsc = exposures.describe_component(res["loadings"][comp], groups, top=12)
        sp_pos = exposures.group_spread(res["loadings"][comp], groups, top=20, sign=1)
        sp_neg = exposures.group_spread(res["loadings"][comp], groups, top=20, sign=-1)
        st.write(f"The 20 largest positive loadings come from **{sp_pos['n_groups']}** groups, the 20 largest negative "
                 f"from **{sp_neg['n_groups']}**.")
        left, right = st.columns(2)
        left.dataframe(dsc.style.format({"loading": "{:+.3f}"}), width="stretch")
        ov = exposures.overlap_table(w, res["loadings"], groups)
        ov = ov.loc[ov.abs().sum(axis=1) > 0]
        right.plotly_chart(ch.heatmap(ov, DARK, "Portfolio exposure to residual components, by group", fmt=".3f",
                                      height=max(300, 28 * len(ov) + 120)), width="stretch", theme=None)
        if exp_ok:
            Fr = fl.align(res["scores"], lib, factor_names)[1]
            comp_id, _, _ = exposures.identify_components(res["scores"], Fr)
            st.subheader("Do the identified factors explain the residual components?")
            st.dataframe(comp_id.style.format({"r2": "{:.2f}", "best_corr": "{:+.2f}"}), width="stretch")

# ---------------------------------------------------------------------------------------------
# 6 Dynamics
# ---------------------------------------------------------------------------------------------
with tabs[5]:
    default_win = 252 if periods == 252 else 36
    window = st.select_slider("Rolling window", [21, 63, 126, 252, 504, 756] if periods == 252 else [12, 24, 36, 60],
                              value=default_win)
    step = max(1, window // 6)
    if exp_ok:
        show_f = st.multiselect("Factors to plot", factor_names, default=factor_names[: min(5, len(factor_names))])
        rbet, rs = run_rolling(y, F, X, w, window, step, k)
        if show_f:
            colors = {f: i for i, f in enumerate(factor_names)}
            st.plotly_chart(ch.lines(rbet[show_f], DARK, f"Rolling betas ({window}-period window)", ytitle="beta",
                                     colors=colors), width="stretch", theme=None)
        if st.checkbox("Kalman-smoothed (random-walk) betas for the plotted factors"):
            kb, kse, q = run_kalman(y, F[show_f])
            st.plotly_chart(ch.lines(kb[show_f], DARK, f"Kalman betas (state-noise ratio q = {q:.1e})", ytitle="beta",
                                     colors={f: i for i, f in enumerate(factor_names)}), width="stretch", theme=None)
        split = st.date_input("Test for a change in betas at", value=y.index[len(y) // 2].date(),
                              min_value=y.index[20].date(), max_value=y.index[-20].date())
        bt = dynamics.beta_change_test(y, F, pd.Timestamp(split))
        st.write(f"Wald test that no beta changed: chi2 = {bt.attrs['wald']:.1f}, p = {bt.attrs['p']:.4f}")
        table_view(bt, "Betas before / after (table)", "{:+.3f}")
    else:
        rs = dynamics.rolling_structure(X, w, window, step, k=k)
    if len(rs):
        share_cols = [c for c in ["mean_corr", "pc1_share", "absorption", "port_pc1_share"] if c in rs]
        st.plotly_chart(ch.lines(rs[share_cols], DARK, "Concentration: correlation, PC1 share, absorption ratio",
                                 ytitle="share / correlation"), width="stretch", theme=None)
        if "port_enb" in rs:
            st.plotly_chart(ch.lines(rs[["port_enb"]], DARK, "Portfolio effective number of bets (all principal components)",
                                     ytitle="bets"), width="stretch", theme=None)
    if res is not None and st.checkbox("Scan for emerging latent factors (residual PCA in rolling windows)"):
        em = run_emerging(Xk, known, window, step, groups)
        if len(em):
            st.plotly_chart(ch.lines(em[["n_above_edge"]], DARK, "Residual components above the Marchenko-Pastur edge",
                                     ytitle="count"), width="stretch", theme=None)
            st.dataframe(em[em["new"]], width="stretch")

# ---------------------------------------------------------------------------------------------
# 7 Shock simulator
# ---------------------------------------------------------------------------------------------
with tabs[6]:
    if not exp_ok:
        st.info("The shock simulator needs the factor library and at least one identified factor.")
    else:
        betas = tab["beta"]
        st.markdown("Factor moves over past episodes applied to **today's** betas (first-order: ignores alpha, specific "
                    "risk and compounding). Where your return history covers an episode, the realised return is shown.")
        hist = shocks.all_episodes(betas, lib[betas.index], rp)
        if len(hist):
            show = hist.copy()
            for col in ("predicted", "partial", "realised"):
                show[col] = show[col].map(lambda v: "" if pd.isna(v) else f"{100 * v:+.1f}%")
            st.dataframe(show, width="stretch")
            st.caption("'partial' = sum over the factors that existed at the time; shown only when a factor is missing, "
                       "because the missing factor's contribution (often the market itself) is not in it.")
            ep = st.selectbox("Episode", list(hist.index))
            r = shocks.simulate_episode(betas, lib[betas.index], hist.loc[ep, "start"], hist.loc[ep, "end"], rp)
            st.plotly_chart(ch.signed_bars(r["contributions"].dropna().sort_values(), DARK,
                                           f"{ep}: predicted {r['predicted']:+.1%} by factor", "return contribution"),
                            width="stretch", theme=None)
        st.subheader("Custom shock (in standard deviations of each factor's daily return)")
        sig = F.std()
        cols = st.columns(4)
        shock = {}
        for i, f in enumerate(betas.index):
            shock[f] = cols[i % 4].slider(f, -5.0, 5.0, 0.0, 0.5, key=f"shock_{f}")
        contrib = shocks.custom_shock(betas, sig, shock)
        st.metric("Predicted portfolio return", pct(float(contrib.sum()), 2))
        if (contrib != 0).any():
            st.plotly_chart(ch.signed_bars(contrib[contrib != 0], DARK, "Contribution by factor", "return", fmt=".2%"),
                            width="stretch", theme=None)
        st.subheader("Principal-component shock")
        pcs = list(cov["loadings"].columns)
        pc = st.selectbox("Component", pcs)
        size = st.slider("Size (standard deviations of the component's daily score)", -5.0, 5.0, -3.0, 0.5)
        moves, port = shocks.pc_shock(cov["loadings"], w, pc, size)
        st.metric("Portfolio return", pct(port, 2))
        table_view(moves.sort_values().to_frame("asset move"), "Asset moves (table)", "{:+.2%}")

# ---------------------------------------------------------------------------------------------
# 8 Research
# ---------------------------------------------------------------------------------------------
with tabs[7]:
    rep = ROOT / "reports" / "REPORT.md"
    if rep.exists():
        st.markdown(rep.read_text(encoding="utf-8"))
    else:
        st.info("The research report (reports/REPORT.md) has not been written yet.")
