"""Export the data bundle and parity golden values for the static web terminal (web/).

Only public data and aggregate results go into the bundle:
  - Ken French 49 industry portfolios and factors (daily, 2016-01 .. 2026-09), the Fed GSW-based
    RATES factor, French RF; returns quantised to 1e-6;
  - factor moves over the historical episodes (aggregates of the same public factors);
  - aggregate research results (tables, key numbers, monthly forecast gains built from public data,
    the C1 timeline and top-loading lists - derived statistics, no price or return rows of
    licensed or Yahoo data).
Golden values are computed with the Python engine on the quantised bundle data.

    python scripts/export_web.py
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hfd import dynamics, exposures, nfactors, rotation, shocks  # noqa: E402
from hfd import linalg as la                                     # noqa: E402
from hfd.paths import PROCESSED, RESULTS, SAMPLES               # noqa: E402
from hfd.pca import fit_pca                                     # noqa: E402
from hfd.regression import multi_ols                            # noqa: E402

WEB = ROOT / "web"
PUBLIC_FACTORS = ["MKT", "SMB", "HML", "RMW", "CMA", "MOM", "ENERGY_EQ", "SEMIS_EQ", "RATES"]
FACTOR_LABELS = {"MKT": "Market", "SMB": "Size", "HML": "Value", "RMW": "Profitability", "CMA": "Investment",
                 "MOM": "Momentum", "ENERGY_EQ": "Energy equities", "SEMIS_EQ": "Semiconductors (FF49 Chips)",
                 "RATES": "Interest rates (10y zero)"}
START, END = "2016-01-04", "2026-09-30"
Q = 1e6


def clean(x):
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, (np.floating, float)):
        return None if not math.isfinite(float(x)) else round(float(x), 6)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.bool_,)):
        return bool(x)
    return x


def quantise(df: pd.DataFrame) -> pd.DataFrame:
    return (df * Q).round().astype("int64") / Q


def load_public():
    ind = pd.read_parquet(PROCESSED / "industries49_daily.parquet")
    ind.index = pd.DatetimeIndex(ind.index)
    lib = pd.read_parquet(PROCESSED / "factors_daily.parquet")
    lib.index = pd.DatetimeIndex(lib.index)
    X = ind.loc[START:END].dropna(axis=1, how="any")
    F = lib.loc[X.index, PUBLIC_FACTORS + ["RF"]]
    assert F.notna().all().all(), "public factors must be complete on the bundle dates"
    return quantise(X), quantise(F), lib


def golden(X: pd.DataFrame, F: pd.DataFrame, groups: pd.Series, hold: pd.DataFrame) -> dict:
    out = {}
    T, N = X.shape
    res = fit_pca(X.to_numpy(), n_components=5, standardize=True)
    out["eig10"] = res.eigenvalues[:10].tolist()
    out["explained5"] = res.explained_variance_ratio.tolist()
    out["loadings_first5"] = res.loadings[:5, :3].tolist()
    eigs = res.eigenvalues
    er, gr = nfactors.ahn_horenstein(eigs, N, T, 20)
    out["counts"] = {"MP": nfactors.mp_count(eigs, N, T), "BN_ICp2": nfactors.bai_ng(eigs, N, T, 20, "ICp2"),
                     "ER": er, "Kaiser": nfactors.kaiser(eigs), "edge": nfactors.mp_edge(N, T)}
    vm, _ = rotation.varimax(res.loadings)
    out["varimax_first5"] = vm[:5].tolist()
    w = hold.set_index("asset")["weight"].reindex(X.columns).fillna(0.0)
    rp = (X * w).sum(axis=1)
    y = rp - F["RF"]
    tab, st = exposures.factor_regression(y, F[PUBLIC_FACTORS], hac_lags=5)
    out["betas"] = tab["beta"].tolist()
    out["beta_se"] = tab["se"].tolist()
    out["alpha_ann"] = st["alpha_ann"]
    out["r2"] = st["r2"]
    S = la.sample_cov(X.to_numpy())
    lam, V = la.eigh(S)
    f = V.T @ w.to_numpy()
    c = np.clip(lam, 0, None) * f * f
    p = c / c.sum()
    out["pc_shares5"] = p[:5].tolist()
    out["enb"] = float(np.exp(-np.sum(p[p > 0] * np.log(p[p > 0]))))
    mkt_total = F["MKT"] + F["RF"]
    known = pd.concat([mkt_total.rename("MKT"), exposures.group_factors(X, groups, market=mkt_total)], axis=1)
    out["known_columns"] = list(known.columns)
    rr = exposures.residual_pca(X, known, k=3)
    out["resid_eig5"] = rr["eigenvalues"][:5].tolist()
    out["resid_above_edge"] = rr["n_above_edge"]
    rs = dynamics.rolling_structure(X, w, window=252, step=126, k=5)
    out["rolling"] = [{"pc1": r["pc1_share"], "absorption": r["absorption"], "meanCorr": r["mean_corr"],
                       "portPC1": r["port_pc1_share"], "portENB": r["port_enb"]} for _, r in rs.iterrows()]
    rb = dynamics.rolling_betas(y, F[PUBLIC_FACTORS], window=252, step=252)
    out["rolling_betas"] = rb.to_numpy().tolist()
    return out


def research() -> dict:
    key = json.loads((RESULTS / "key_numbers.json").read_text())
    tab = RESULTS / "tables"
    out = {}
    out["holm"] = key.get("holm", {})
    e1 = key["E1"]
    prof = pd.read_csv(tab / "e1_k_profile.csv")
    base1, base3 = prof.loc[prof.k == 1, "mean_lnM1"].iloc[0], prof.loc[prof.k == 1, "mean_lnM3"].iloc[0]
    out["e1"] = {"H1": e1["H1"], "H1_s1": e1["H1_s1"], "H1_s2": e1["H1_s2"], "H1_s3": e1["H1_s3"],
                 "H1_s4": e1["H1_s4"], "H1_s5": e1["H1_s5"], "bfa": key.get("E1_bfa"),
                 "profile": {"k": prof["k"].tolist(),
                             "gmv_pct": (100 * (np.exp(prof["mean_lnM1"] - base1) - 1)).tolist(),
                             "longonly_pct": (100 * (np.exp(prof["mean_lnM3"] - base3) - 1)).tolist()},
                 "by_era": pd.read_csv(tab / "e1_by_era.csv").to_dict(orient="records")}
    w = pd.read_csv(tab / "e1_windows.csv")
    out["e1"]["criteria"] = {c: w[c].tolist() for c in ["eval_year", "MP", "PA", "BN_ICp2", "ER", "Onatski", "lambda1_share", "identified_pcs"]}
    e2 = key["E2"]
    dec = pd.read_csv(tab / "e2_decay.csv")
    pairs = pd.read_csv(RESULTS / "e2" / "pairs.csv")
    g1 = pairs[pairs.gap == 1]
    out["e2"] = {k: e2[k] for k in ["H2", "H2_s1", "H2_s2", "H2_s3", "H2_s4", "H2_s5"]}
    out["e2"]["decay"] = {"gap": dec["gap"].tolist(), "S5": dec["S5"].tolist(), "S1": dec["S1"].tolist()}
    out["e2"]["median_cos_gap1"] = [float(g1[f"c{j}"].median()) for j in range(1, 11)]
    out["e2"]["by_era"] = pd.read_csv(tab / "e2_by_era.csv").to_dict(orient="records")
    out["e2"]["half"] = key.get("E2_half", {}).get("H2")
    fc = pd.read_csv(RESULTS / "e3" / "forecasts_H3_primary_ind_dAR.csv")
    gain = ((fc["y"] - fc["f_base"]) ** 2 - (fc["y"] - fc["f_aug"]) ** 2).cumsum() * 1e4
    out["e3"] = {"specs": pd.read_csv(tab / "e3_specs.csv").to_dict(orient="records"),
                 "by_era": pd.read_csv(tab / "e3_by_era.csv").to_dict(orient="records"),
                 "gain": {"month": fc["month"].tolist(), "cum": gain.tolist()}}
    out["e4"] = {}
    for t in ("crsp", "ind", "crsp_cov504", "crsp_k3", "crsp_k10"):
        e = key.get(f"E4_{t}")
        if e:
            out["e4"][t] = {"metrics": e["metrics"], "period": e["period"],
                            "tests": {h: e[h] for h in ("H4", "H4_s1", "H4_s2", "H4_s3_vol", "H4_s4")},
                            "by_era": e["by_era"]}
    out["e5"] = {t: {"H1": key[t]["H1"], "H1_s1": key[t]["H1_s1"], "H1_s3": key[t]["H1_s3"]}
                 for t in ("E1", "E1_est1y", "E1_est5y") if t in key}
    out["e5"]["E3_window250"] = key["E3"].get("E5_ind_window250_dAR")
    c1 = json.loads((RESULTS / "c1" / "summary.json").read_text())
    tl = pd.read_csv(RESULTS / "c1" / "timeline_exploratory.csv")
    out["c1"] = {"supported": c1["C1_supported"], "test": c1["C1_test_part"], "placebo": c1["C1_placebo_part"],
                 "corr": {w_: c1[w_]["corr"] for w_ in ("W1_test", "W0_placebo")},
                 "n_above_edge": {w_: c1[w_]["n_above_edge"] for w_ in ("W1_test", "W0_placebo")},
                 "top30": {pc: {"members": c1["W1_test"]["spreads"][pc]["top30"],
                                "sectors": c1["W1_test"]["spreads"][pc]["sector_counts"]} for pc in ("RPC1", "RPC2")},
                 "timeline": {"end": tl["end"].tolist(), "max_abs_corr": tl["max_abs_corr_ai_rpc123"].tolist(),
                              "n_above_edge": tl["n_above_edge"].tolist()},
                 "sample_betas": c1.get("sample_portfolio_exploratory", {}).get("factor_betas")}
    return out


def main() -> None:
    X, F, lib = load_public()
    groups = pd.read_csv(SAMPLES / "industries49_groups.csv").set_index("asset")["group"].reindex(X.columns).fillna("Other")
    hold = pd.read_csv(SAMPLES / "industries49_holdings.csv")
    hold["weight"] = hold["weight"] / hold["weight"].sum()
    episodes = []
    for name, s, e in shocks.EPISODES:
        mv, days = shocks.episode_moves(lib[PUBLIC_FACTORS], s, e)
        if days:
            episodes.append({"name": name, "start": s, "end": e, "days": int(days),
                             "moves": {k: (None if pd.isna(v) else round(float(v), 6)) for k, v in mv.items()}})
    bundle = {
        "meta": {"start": START, "end": END, "T": int(X.shape[0]), "N": int(X.shape[1]),
                 "sources": "Ken French data library (49 industries, Fama-French factors, momentum, RF); "
                            "Federal Reserve GSW zero curve (RATES). Returns in units of 1e-6."},
        "dates": [d.strftime("%Y-%m-%d") for d in X.index],
        "assets": list(X.columns), "groups": groups.tolist(),
        "returns": (X * Q).round().astype("int64").to_numpy().tolist(),
        "factors": {"names": PUBLIC_FACTORS, "labels": [FACTOR_LABELS[f] for f in PUBLIC_FACTORS],
                    "values": (F[PUBLIC_FACTORS] * Q).round().astype("int64").to_numpy().tolist(),
                    "rf": (F["RF"] * Q).round().astype("int64").tolist()},
        "holdings": hold[["asset", "weight", "sector"]].rename(columns={"sector": "group"}).to_dict(orient="records"),
        "episodes": episodes,
        "research": research(),
    }
    (WEB / "data").mkdir(parents=True, exist_ok=True)
    txt = json.dumps(clean(bundle), separators=(",", ":"), allow_nan=False)
    (WEB / "data" / "bundle.js").write_text("export const BUNDLE = " + txt + ";\n", encoding="utf-8", newline="\n")
    (WEB / "test").mkdir(parents=True, exist_ok=True)
    gold = golden(X, F, groups, hold)
    (WEB / "test" / "golden.json").write_text(json.dumps(clean_full(gold), indent=1, allow_nan=False), encoding="utf-8",
                                              newline="\n")
    print("bundle", round(len(txt) / 1e6, 2), "MB;", len(episodes), "episodes; golden keys", list(gold))


def clean_full(x):
    """Like clean() but keeps full precision for parity checks."""
    if isinstance(x, dict):
        return {str(k): clean_full(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean_full(v) for v in x]
    if isinstance(x, (np.floating, float)):
        return float(x) if math.isfinite(float(x)) else None
    if isinstance(x, np.integer):
        return int(x)
    return x


if __name__ == "__main__":
    main()
