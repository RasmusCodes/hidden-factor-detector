"""Export the data bundle and parity golden values for the static web terminal (web/).

Only public data and aggregate results go into the bundle:
  - Ken French 49 industry portfolios and the public factor set hfd.factors.WEB_FACTORS, daily from
    2016-01-04 to the last day of the French data: French style and industry factors, the Fed GSW-based
    RATES factor, and the public-domain stand-ins that passed the proxy test of docs/public_proxies.md
    (GROWTH_BM from French portfolios, INFL_TSY from Treasury yields, OIL_EIA from the EIA spot price);
    French RF; returns quantised to 1e-6;
  - EIA-861M US retail electricity sales growth (monthly), the electricity-demand macro proxy;
  - each public source's end date and download date (data/processed/manifest.json), the proxy test
    results (results/tables/proxy_validation.csv) and the exposures that stay local-only, with reasons;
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
from hfd.factors import FACTOR_INFO, LOCAL_ONLY, WEB_DEFAULT, WEB_FACTORS  # noqa: E402
from hfd.paths import PROCESSED, RESULTS, SAMPLES               # noqa: E402
from hfd.pca import fit_pca                                     # noqa: E402

WEB = ROOT / "web"
PUBLIC_FACTORS = WEB_FACTORS
FACTOR_LABELS = {"MKT": "Market", "SMB": "Size", "HML": "Value", "RMW": "Profitability", "CMA": "Investment",
                 "MOM": "Momentum", "GROWTH_BM": "Growth (book-to-market)", "RATES": "Interest rates (10y zero)",
                 "INFL_TSY": "Inflation (Treasury breakeven)", "OIL_EIA": "Oil (WTI spot, EIA)",
                 "ENERGY_EQ": "Energy equities", "SEMIS_EQ": "Semiconductors (FF49 Chips)"}
FRENCH = "Ken French data library"
GSW = "Federal Reserve GSW zero curve"
TSY = "U.S. Treasury par yields (nominal and TIPS)"
WTI = "EIA WTI spot price"
ELEC = "EIA-861M electricity sales"
# source groups of the manifest that feed the terminal: what they feed here, their public pages, short names
PUBLIC_SOURCES = {
    FRENCH: ("49 industries; MKT, SMB, HML, RMW, CMA, MOM, GROWTH_BM, ENERGY_EQ, SEMIS_EQ; risk-free rate",
             "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html", "Ken French"),
    GSW: ("RATES", "https://www.federalreserve.gov/data/nominal-yield-curve.htm", "Fed GSW curve"),
    TSY: ("INFL_TSY", "https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics",
          "Treasury yields"),
    WTI: ("OIL_EIA", "https://www.eia.gov/dnav/pet/hist/RWTCD.htm", "EIA WTI"),
    ELEC: ("electricity demand (monthly)", "https://www.eia.gov/electricity/data/eia861m/", "EIA-861M"),
}
FACTOR_SOURCE = {f: FRENCH for f in WEB_FACTORS} | {"RATES": GSW, "INFL_TSY": TSY, "OIL_EIA": WTI}
START = "2016-01-04"
ELEC_FROM = "2015-01-01"        # chart months; the regression uses the months of the selected period
MONTH_MIN_DAYS, MONTH_HAC = 15, 3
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


def quantise(df):
    return (df * Q).round().astype("int64") / Q


def load_public():
    ind = pd.read_parquet(PROCESSED / "industries49_daily.parquet")
    ind.index = pd.DatetimeIndex(ind.index)
    lib = pd.read_parquet(PROCESSED / "factors_daily.parquet")
    lib.index = pd.DatetimeIndex(lib.index)
    X = ind.loc[START:].dropna(axis=1, how="any")
    F = lib.reindex(X.index)[PUBLIC_FACTORS + ["RF"]]
    ok = F.notna().all(axis=1)
    end = ok[ok].index.max()            # last day with the 49 industries and every public factor (French end)
    X, F = X.loc[:end], F.loc[:end]
    assert F.notna().all().all(), "public factors must be complete on the bundle dates"
    return quantise(X), quantise(F), lib


def load_electricity() -> pd.DataFrame:
    el = pd.read_parquet(PROCESSED / "electricity_monthly.parquet")
    el.index = pd.DatetimeIndex(el.index)
    el = el.loc[ELEC_FROM:, ["yoy_log_growth", "news"]].dropna(how="all")
    el.index = el.index.strftime("%Y-%m")
    return quantise(el.fillna(0.0)).where(el.notna())


def monthly_regression(dates: pd.DatetimeIndex, rp: pd.Series, rf: pd.Series, mkt: pd.Series, news: pd.Series) -> dict:
    """Calendar-month regression of the portfolio's excess return on the market and electricity-demand news,
    exactly as the terminal computes it: daily returns compounded within each month (months with at least
    MONTH_MIN_DAYS days), excess = compounded total return minus compounded RF, Newey-West with MONTH_HAC lags."""
    df = pd.DataFrame({"rp": rp.to_numpy(), "rf": rf.to_numpy(), "mt": (mkt + rf).to_numpy()}, index=dates)
    key = df.index.strftime("%Y-%m")
    comp = (1.0 + df).groupby(key).prod() - 1.0
    n = df.groupby(key).size()
    comp = comp[n >= MONTH_MIN_DAYS]
    nw = news.reindex(comp.index)
    comp, nw = comp[nw.notna()], nw[nw.notna()]
    months = list(comp.index)
    ix = pd.PeriodIndex(months, freq="M").to_timestamp(how="end").normalize()
    y = pd.Series((comp["rp"] - comp["rf"]).to_numpy(), index=ix)
    F = pd.DataFrame({"MKT": (comp["mt"] - comp["rf"]).to_numpy(), "ELEC_NEWS": nw.to_numpy()}, index=ix)
    tab, st = exposures.factor_regression(y, F, hac_lags=MONTH_HAC, periods=12)
    return {"n": int(st["n"]), "first": months[0], "last": months[-1],
            "betas": tab["beta"].tolist(), "se": tab["se"].tolist(), "alpha_ann": st["alpha_ann"], "r2": st["r2"]}


def golden(X: pd.DataFrame, F: pd.DataFrame, groups: pd.Series, hold: pd.DataFrame, elec: pd.DataFrame) -> dict:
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
    out["monthly"] = monthly_regression(X.index, rp, F["RF"], F["MKT"], elec["news"])
    return out


def sources_meta(man: dict) -> list[dict]:
    rows = {r["source"]: r for r in man.get("series_end", [])}
    out = []
    for name, (feeds, url, short) in PUBLIC_SOURCES.items():
        r = rows.get(name)
        if r is None:
            raise KeyError(f"manifest has no source group {name!r}: rebuild data/processed")
        end = r["end"][:7] if name == ELEC else r["end"]          # monthly source: show the month
        out.append({"name": name, "short": short, "feeds": feeds, "url": url, "end": end,
                    "checked": (r.get("fetched_utc") or "")[:10] or None, "status": r["status"]})
    return out


def factors_meta(val: pd.DataFrame) -> list[dict]:
    out = []
    for f in PUBLIC_FACTORS:
        fi = FACTOR_INFO[f]
        row = {"code": f, "label": FACTOR_LABELS[f], "source": fi["source"], "units": fi["units"],
               "sourceGroup": FACTOR_SOURCE[f], "url": PUBLIC_SOURCES[FACTOR_SOURCE[f]][1], "proxy": None}
        if fi.get("proxy_for"):
            v = val[(val["candidate"] == f) & (val["local"] == fi["proxy_for"])]
            if v.empty:
                raise ValueError(f"{f} is marked as a proxy but has no row in proxy_validation.csv")
            v = v.iloc[0]
            loc = FACTOR_INFO[fi["proxy_for"]]
            # the local series as it was when the proxy test ran (OIL was Yahoo futures then)
            row["proxy"] = {"for": v["exposure"], "local": fi["proxy_for"], "localSource": loc.get("tested_as", loc["source"]),
                            "corr": float(v["corr"]), "days": int(v["n_days"]), "start": v["start"], "end": v["end"]}
        out.append(row)
    return out


def local_only_meta(val: pd.DataFrame) -> list[dict]:
    out = []
    for d in LOCAL_ONLY:
        v = val[val["local"] == d["local"]]
        best = v.loc[v["corr"].abs().idxmax()] if len(v) else None
        out.append({"exposure": d["exposure"], "local": d["local"], "localSource": FACTOR_INFO[d["local"]]["source"],
                    "candidate": None if best is None else best["candidate"],
                    "corr": None if best is None else float(best["corr"]), "reason": d["reason"]})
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
    man = json.loads((PROCESSED / "manifest.json").read_text(encoding="utf-8"))
    val = pd.read_csv(RESULTS / "tables" / "proxy_validation.csv")
    elec = load_electricity()
    groups = pd.read_csv(SAMPLES / "industries49_groups.csv").set_index("asset")["group"].reindex(X.columns).fillna("Other")
    hold = pd.read_csv(SAMPLES / "industries49_holdings.csv")
    hold["weight"] = hold["weight"] / hold["weight"].sum()
    episodes = []
    for name, s, e in shocks.EPISODES:
        mv, days = shocks.episode_moves(lib[PUBLIC_FACTORS], s, e)
        if days:
            episodes.append({"name": name, "start": s, "end": e, "days": int(days),
                             "moves": {k: (None if pd.isna(v) else round(float(v), 6)) for k, v in mv.items()}})
    start, end = X.index[0].strftime("%Y-%m-%d"), X.index[-1].strftime("%Y-%m-%d")
    yoy = elec["yoy_log_growth"]
    bundle = {
        "meta": {"start": start, "end": end, "T": int(X.shape[0]), "N": int(X.shape[1]),
                 "built": man["built_utc"][:10], "units": "returns and growth rates in units of 1e-6",
                 "sources": sources_meta(man), "factorInfo": factors_meta(val), "localOnly": local_only_meta(val),
                 "defaultFactors": WEB_DEFAULT, "proxyBar": 0.71},
        "dates": [d.strftime("%Y-%m-%d") for d in X.index],
        "assets": list(X.columns), "groups": groups.tolist(),
        "returns": (X * Q).round().astype("int64").to_numpy().tolist(),
        "factors": {"names": PUBLIC_FACTORS, "labels": [FACTOR_LABELS[f] for f in PUBLIC_FACTORS],
                    "values": (F[PUBLIC_FACTORS] * Q).round().astype("int64").to_numpy().tolist(),
                    "rf": (F["RF"] * Q).round().astype("int64").tolist()},
        "electricity": {"months": list(elec.index), "end": yoy.dropna().index[-1],
                        "yoy": [None if pd.isna(v) else int(round(v * Q)) for v in yoy],
                        "news": [None if pd.isna(v) else int(round(v * Q)) for v in elec["news"]],
                        "minDays": MONTH_MIN_DAYS, "hacLags": MONTH_HAC},
        "holdings": hold[["asset", "weight", "sector"]].rename(columns={"sector": "group"}).to_dict(orient="records"),
        "episodes": episodes,
        "research": research(),
    }
    (WEB / "data").mkdir(parents=True, exist_ok=True)
    txt = json.dumps(clean(bundle), separators=(",", ":"), allow_nan=False)
    (WEB / "data" / "bundle.js").write_text("export const BUNDLE = " + txt + ";\n", encoding="utf-8", newline="\n")
    (WEB / "test").mkdir(parents=True, exist_ok=True)
    gold = golden(X, F, groups, hold, elec)
    (WEB / "test" / "golden.json").write_text(json.dumps(clean_full(gold), indent=1, allow_nan=False), encoding="utf-8",
                                              newline="\n")
    print(f"bundle {len(txt) / 1e6:.2f} MB, {start} .. {end}, {X.shape[0]} days x {X.shape[1]} industries, "
          f"{len(PUBLIC_FACTORS)} factors, electricity to {bundle['electricity']['end']}; {len(episodes)} episodes; "
          f"golden keys {list(gold)}")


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
