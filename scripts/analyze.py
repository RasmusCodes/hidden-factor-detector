"""Turn experiment outputs into the pre-registered statistics (tables + key numbers JSON).

    python scripts/analyze.py            # every experiment whose results exist
    python scripts/analyze.py e1 e4      # selected experiments

Outputs: results/tables/*.csv and results/key_numbers.json (read by the reports and the README).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hfd import stats as st                        # noqa: E402
from hfd.research import ERAS, era_of              # noqa: E402
from hfd.paths import RESULTS                      # noqa: E402

TAB = RESULTS / "tables"
TAB.mkdir(parents=True, exist_ok=True)
KEY = RESULTS / "key_numbers.json"


def load_key() -> dict:
    return json.loads(KEY.read_text()) if KEY.exists() else {}


def save_key(d: dict) -> None:
    KEY.write_text(json.dumps(d, indent=2, default=lambda x: float(x) if isinstance(x, (np.floating, np.integer)) else str(x)))


def era_label_year(y: int) -> str | None:
    return era_of(int(y))


# ---------------------------------------------------------------------------------------------
# E1
# ---------------------------------------------------------------------------------------------

def e1(key: dict, tag: str = "") -> None:
    w = pd.read_csv(RESULTS / "e1" / f"windows{tag}.csv")
    k = pd.read_csv(RESULTS / "e1" / f"by_k{tag}.csv")
    k = k[k["Y"].isin(w["Y"])]                      # only windows that finished (runs may be in progress)
    full = k.groupby("Y")["k"].nunique()
    k = k[k["Y"].isin(full[full == full.max()].index)]
    w = w[w["Y"].isin(k["Y"].unique())]
    M1 = k.pivot(index="Y", columns="k", values="M1")
    M2 = k.pivot(index="Y", columns="k", values="M2")
    M3 = k.pivot(index="Y", columns="k", values="M3")
    lnM1, lnM3 = np.log(M1), np.log(M3)
    out = {}
    d = (lnM1[5] - lnM1[1]).to_numpy()
    h1 = st.nw_mean_test(d, lags=2)
    out["H1"] = {"stat": "mean ln(M1[k=5]/M1[k=1])", "mean": h1["mean"], "t": h1["t"], "p_one_sided": h1["p_less"],
                 "n": h1["n"], "share_years_k5_better": float(np.mean(d < 0)),
                 "M1_k1_mean": float(M1[1].mean()), "M1_k5_mean": float(M1[5].mean())}
    kmp = w.set_index("Y")["k_mp_used"]
    m1_mp = pd.Series([M1.loc[y, kmp[y]] for y in M1.index], index=M1.index)
    d2 = (np.log(m1_mp) - lnM1[5]).to_numpy()
    s1 = st.nw_mean_test(d2, lags=2)
    out["H1_s1"] = {"stat": "mean ln(M1[k=MP]/M1[k=5])", "mean": s1["mean"], "t": s1["t"], "p_two_sided": s1["p_two"],
                    "pct_of_vol": float(np.expm1(s1["mean"]) * 100), "median_kMP": float(kmp.median())}
    prof = pd.DataFrame({"mean_lnM1": lnM1.mean(), "mean_M1": M1.mean(), "mean_M2": M2.mean(), "mean_lnM3": lnM3.mean(),
                         "mean_M3": M3.mean()})
    prof.index.name = "k"
    prof.to_csv(TAB / f"e1_k_profile{tag}.csv")
    kbest = int(prof["mean_lnM1"].idxmin())
    out["H1_s2"] = {"k_min_mean_lnM1": kbest, "in_3_20": bool(3 <= kbest <= 20)}

    def practical(series: pd.Series, minimize: bool = True) -> int:
        best = series.min() if minimize else series.max()
        ok = (series <= best + 0.01) if minimize else (series >= best - 0.01)
        return int(series.index[ok.to_numpy()].min())
    out["H1_s3"] = {"practical_k_M1": practical(prof["mean_lnM1"]), "practical_k_M2": practical(prof["mean_M2"], False),
                    "practical_k_M3": practical(prof["mean_lnM3"]), "k_min_M3": int(prof["mean_lnM3"].idxmin()),
                    "k_max_M2": int(prof["mean_M2"].idxmax())}
    # by era (evaluation year)
    rows = []
    ev = w.set_index("Y")["eval_year"]
    for era, (a, b) in ERAS.items():
        ys = [y for y in M1.index if a <= ev[y] <= b]
        if not ys:
            continue
        pm = lnM1.loc[ys].mean()
        dd = (lnM1.loc[ys, 5] - lnM1.loc[ys, 1]).to_numpy()
        t = st.nw_mean_test(dd, lags=2)
        dm = (np.log(m1_mp.loc[ys]) - lnM1.loc[ys, 5]).to_numpy()
        tm = st.nw_mean_test(dm, lags=2)
        rows.append({"era": era, "n_years": len(ys), "H1_mean": t["mean"], "H1_t": t["t"], "H1_p_less": t["p_less"],
                     "H1s1_mean": tm["mean"], "H1s1_t": tm["t"], "H1s1_p_two": tm["p_two"],
                     "k_min_lnM1": int(pm.idxmin()), "practical_k_M1": practical(pm),
                     "median_MP": float(w.set_index("Y").loc[ys, "MP"].median()),
                     "median_PA": float(w.set_index("Y").loc[ys, "PA"].median()) if "PA" in w else np.nan,
                     "median_BN": float(w.set_index("Y").loc[ys, "BN_ICp2"].median()),
                     "median_lambda1_share": float(w.set_index("Y").loc[ys, "lambda1_share"].median())})
    pd.DataFrame(rows).to_csv(TAB / f"e1_by_era{tag}.csv", index=False)
    out["by_era"] = rows
    crit = ["MP", "BN_ICp2", "BN_ICp1", "ER", "GR", "Onatski", "Kaiser"] + (["PA"] if "PA" in w and w["PA"].notna().any() else [])
    desc = w[crit].describe().T[["mean", "50%", "min", "max"]]
    desc.to_csv(TAB / f"e1_criteria{tag}.csv")
    med = w[crit].median()
    out["H1_s4"] = {"medians": med.to_dict(),
                    "prediction_ER_le2": bool(med["ER"] <= 2), "prediction_GR_le2": bool(med["GR"] <= 2),
                    "prediction_MP_ge8": bool(med["MP"] >= 8), "prediction_Kaiser_ge_MP": bool(med["Kaiser"] >= med["MP"])}
    r2 = w[[f"r2_pc{j}" for j in range(1, 11)]]
    ident = (r2 >= 0.5).sum(axis=1)
    out["H1_s5"] = {"pc1_r2_min": float(r2["r2_pc1"].min()), "pc1_r2_ge_0.9_all": bool((r2["r2_pc1"] >= 0.9).all()),
                    "share_windows_pc1_ge_0.9": float((r2["r2_pc1"] >= 0.9).mean()),
                    "median_identified": float(ident.median()), "median_MP": float(w["MP"].median()),
                    "identified_lt_MP": bool(ident.median() < w["MP"].median()),
                    "mean_r2_by_pc": r2.mean().round(3).to_dict()}
    tab = w[["Y", "eval_year", "N", "N_eval", "MP", "BN_ICp2", "ER", "GR", "Onatski", "Kaiser", "lambda1_share", "k_mp_used"]
            + (["PA"] if "PA" in w else [])].copy()
    tab["identified_pcs"] = ident.to_numpy()
    tab["M1_k1"], tab["M1_k5"], tab["M1_kMP"] = M1[1].to_numpy(), M1[5].to_numpy(), m1_mp.to_numpy()
    tab.to_csv(TAB / f"e1_windows{tag}.csv", index=False)
    key[f"E1{tag}"] = out


def e1_bfa(key: dict) -> None:
    p = RESULTS / "e1" / "bfa.csv"
    if not p.exists():
        return
    b = pd.read_csv(p)
    key["E1_bfa"] = {u: {"n": int(len(g)), "median_k_eff": float(g["k_eff"].median()),
                         "min": int(g["k_eff"].min()), "max": int(g["k_eff"].max()),
                         "median_MP_same_window": float(g["MP"].median())} for u, g in b.groupby("universe")}


# ---------------------------------------------------------------------------------------------
# E2
# ---------------------------------------------------------------------------------------------

def e2(key: dict, tag: str = "") -> None:
    p = RESULTS / "e2" / f"pairs{tag}.csv"
    if not p.exists():
        return
    d = pd.read_csv(p)
    far = 10 if tag == "_half" else 5
    lag = 10 if tag == "_half" else 5
    g1 = d[d.gap == 1].set_index("a")
    gf = d[d.gap == far].set_index("a")
    common = g1.index.intersection(gf.index)
    D = (g1.loc[common, "S5"] - gf.loc[common, "S5"]).to_numpy()
    h2 = st.nw_mean_test(D, lags=lag)
    out = {"H2": {"stat": f"mean S5(gap1) - S5(gap{far})", "mean": h2["mean"], "t": h2["t"], "p_one_sided": h2["p_greater"],
                  "n": h2["n"], "mean_S5_gap1": float(g1["S5"].mean()), f"mean_S5_gap{far}": float(gf["S5"].mean())}}
    decay = d.groupby("gap")[["S5", "S3", "S10", "S1", "pca5_matched", "vmx5_matched"] + [f"c{j}" for j in range(1, 11)]].mean()
    decay.to_csv(TAB / f"e2_decay{tag}.csv")
    if tag == "":
        # H2-s1: Davis-Kahan, pooled j = 2..10 at gap 1, window-cluster bootstrap
        long = []
        for a, r in g1.iterrows():
            for j in range(2, 11):
                long.append((a, r[f"c{j}"], r[f"relgap{j}"]))
        L = pd.DataFrame(long, columns=["a", "cos", "gap"])
        rho = st.spearman(L["cos"].to_numpy(), L["gap"].to_numpy())
        rng = np.random.default_rng(7)
        wins = L["a"].unique()
        boots = []
        for _ in range(2000):
            pick = rng.choice(wins, size=len(wins), replace=True)
            S = pd.concat([L[L["a"] == x] for x in pick])
            boots.append(st.spearman(S["cos"].to_numpy(), S["gap"].to_numpy()))
        out["H2_s1"] = {"spearman": rho, "ci_lo": float(np.quantile(boots, 0.025)), "ci_hi": float(np.quantile(boots, 0.975)),
                        "share_boot_le0": float(np.mean(np.array(boots) <= 0))}
        dv = (g1["vmx5_matched"] - g1["pca5_matched"]).to_numpy()
        t = st.nw_mean_test(dv, lags=1)
        out["H2_s2"] = {"mean_diff": t["mean"], "t": t["t"], "p_one_sided": t["p_greater"],
                        "mean_vmx": float(g1["vmx5_matched"].mean()), "mean_pca": float(g1["pca5_matched"].mean())}
        out["H2_s3"] = {"median_c1_gap1": float(g1["c1"].median()),
                        **{f"median_c{j}_gap1": float(g1[f"c{j}"].median()) for j in range(2, 6)},
                        "prediction_c1_ge_0.95": bool(g1["c1"].median() >= 0.95),
                        "prediction_c2_5_lt_0.8": bool(all(g1[f"c{j}"].median() < 0.8 for j in range(2, 6)))}
        rb = g1.dropna(subset=["S5_robust"])
        if len(rb):
            dr = (rb["S5_robust"] - rb["S5"]).to_numpy()
            t = st.nw_mean_test(dr, lags=1)
            out["H2_s4"] = {"mean_diff": t["mean"], "t": t["t"], "p_one_sided": t["p_greater"],
                            "mean_S5_robust": float(rb["S5_robust"].mean()), "mean_S5": float(rb["S5"].mean()),
                            "median_pcp_rank": float(rb[["pcp_rank_a", "pcp_rank_b"]].stack().median())}
            nz = g1.dropna(subset=["S5_noise"])
            out["H2_s5"] = {"mean_S5_noise": float(nz["S5_noise"].mean()), "mean_ratio_obs_to_noise": float((nz["S5"] / nz["S5_noise"]).mean()),
                            "share_obs_below_noise": float((nz["S5"] < nz["S5_noise"]).mean())}
        rows = []
        for era, (lo, hi) in ERAS.items():
            sel = [a for a in common if lo <= a <= hi]
            if len(sel) < 5:
                continue
            Dd = (g1.loc[sel, "S5"] - gf.loc[sel, "S5"]).to_numpy()
            t = st.nw_mean_test(Dd, lags=lag)
            dv_e = (g1.loc[sel, "vmx5_matched"] - g1.loc[sel, "pca5_matched"]).to_numpy()
            tv = st.nw_mean_test(dv_e, lags=1)
            Le = L[L["a"].isin(sel)]
            rows.append({"era": era, "n": len(sel), "H2_mean": t["mean"], "H2_t": t["t"], "H2_p": t["p_greater"],
                         "H2s1_spearman": st.spearman(Le["cos"].to_numpy(), Le["gap"].to_numpy()),
                         "H2s2_mean": tv["mean"], "H2s2_t": tv["t"],
                         "mean_S5_gap1": float(g1.loc[sel, "S5"].mean()), "median_c1": float(g1.loc[sel, "c1"].median())})
        pd.DataFrame(rows).to_csv(TAB / "e2_by_era.csv", index=False)
        out["by_era"] = rows
    key[f"E2{tag}"] = out


# ---------------------------------------------------------------------------------------------
# E3
# ---------------------------------------------------------------------------------------------

def e3(key: dict) -> None:
    p = RESULTS / "e3" / "summary.json"
    if not p.exists():
        return
    s = json.loads(p.read_text())
    key["E3"] = s
    rows = []
    for lab, r in s.items():
        rows.append({"spec": lab, "n": r["n"], "cw_t": r["cw_t"], "p": r["p"], "oos_r2_vs_base": r["oos_r2_vs_base"],
                     "auc_base": r.get("auc_base"), "auc_aug": r.get("auc_aug"), "dauc": r.get("dauc"),
                     "dauc_lo": r.get("dauc_ci_lo"), "dauc_hi": r.get("dauc_ci_hi"),
                     "loss_after_dAR_gt1": r.get("mean_loss_after_dAR_gt1"), "loss_after_dAR_lt_m1": r.get("mean_loss_after_dAR_lt_m1"),
                     "loss_all": r.get("mean_loss_all"), "corr_dAR_RV": r.get("corr_dAR_RV")})
    pd.DataFrame(rows).to_csv(TAB / "e3_specs.csv", index=False)
    era = []
    for lab, r in s.items():
        for e, v in r.get("by_era", {}).items():
            era.append({"spec": lab, "era": e, **v})
    pd.DataFrame(era).to_csv(TAB / "e3_by_era.csv", index=False)


# ---------------------------------------------------------------------------------------------
# E4
# ---------------------------------------------------------------------------------------------

STRATS = ["EW", "CW", "MV", "ERC", "PRB", "FC"]


def perf(r: pd.Series, rf: pd.Series) -> dict:
    r = r.dropna()
    ex = r - rf.reindex(r.index).fillna(0.0)
    return {"vol": float(r.std(ddof=1) * math.sqrt(252)), "ann_ret": float((1 + r).prod() ** (252 / len(r)) - 1),
            "sharpe": float(ex.mean() / ex.std(ddof=1) * math.sqrt(252)), "mdd": st.max_drawdown(r.to_numpy()),
            "cvar5": st.cvar(r.to_numpy(), 0.05), "n_days": int(len(r))}


def vol_ratio_test(a: pd.Series, b: pd.Series, reps: int = 2000, block: int = 63, seed: int = 11) -> dict:
    x = pd.concat([a, b], axis=1).dropna().to_numpy()

    def stat(u, v):
        return math.log(np.std(u, ddof=1) / np.std(v, ddof=1))
    est = stat(x[:, 0], x[:, 1])
    boot = st.block_bootstrap(stat, [x[:, 0], x[:, 1]], block=block, reps=reps, seed=seed)
    return {"ln_vol_ratio": est, "pct": float(np.expm1(est) * 100), "p_less": st.bootstrap_pvalue_less(est, boot),
            "p_greater": st.bootstrap_pvalue_greater(est, boot), "ci_lo": float(np.quantile(boot, 0.025)),
            "ci_hi": float(np.quantile(boot, 0.975))}


def e4(key: dict, tag: str = "crsp") -> None:
    d = RESULTS / "e4" / tag
    if not (d / "daily_net10.parquet").exists():
        return
    net = pd.read_parquet(d / "daily_net10.parquet")
    net25 = pd.read_parquet(d / "daily_net25.parquet")
    gross = pd.read_parquet(d / "daily_gross.parquet")
    info = pd.read_csv(d / "rebalance_info.csv", index_col=0, parse_dates=True)
    turn = pd.read_csv(d / "turnover.csv", index_col=0, parse_dates=True)
    rf = pd.read_parquet(Path(RESULTS).parents[0] / "data" / "processed" / "factors_daily.parquet")["RF"]
    rows = []
    years = (net.index[-1] - net.index[0]).days / 365.25
    for s in STRATS:
        r = {"strategy": s, **perf(net[s], rf)}
        r["sharpe_gross"] = perf(gross[s], rf)["sharpe"]
        r["sharpe_net25"] = perf(net25[s], rf)["sharpe"]
        r["turnover_ann"] = float(turn[s].iloc[1:].sum() / years)
        r["enb_exante"] = float(info[f"enb_exante_{s}"].mean())
        r["enb_real"] = float(info[f"enb_real_{s}"].mean()) if f"enb_real_{s}" in info else np.nan
        r["pc1share_exante"] = float(info[f"pc1share_exante_{s}"].mean())
        rows.append(r)
    tab = pd.DataFrame(rows).set_index("strategy")
    tab.to_csv(TAB / f"e4_{tag}_metrics.csv")
    out = {"metrics": tab.round(5).to_dict(orient="index"), "period": [str(net.index[0].date()), str(net.index[-1].date())],
           "mv_status": info["mv_status"].value_counts().to_dict(), "fc_status": info["fc_status"].value_counts().to_dict(),
           "erc_projected_months": int(info["erc_projected"].sum())}
    out["H4"] = vol_ratio_test(net["PRB"], net["EW"])
    out["H4_s1"] = vol_ratio_test(net["PRB"], net["ERC"])
    out["H4_s2"] = vol_ratio_test(net["MV"], net["PRB"])
    out["H4_s3_vol"] = vol_ratio_test(net["FC"], net["EW"])
    out["H4_s3_mdd"] = {"FC": tab.loc["FC", "mdd"], "EW": tab.loc["EW", "mdd"]}
    out["H4_s4"] = vol_ratio_test(net["CW"], net["EW"])
    rows = []
    for era, (lo, hi) in ERAS.items():
        sel = (net.index.year >= lo) & (net.index.year <= hi)
        if sel.sum() < 250:
            continue
        rr = {"era": era, "n_days": int(sel.sum())}
        for nm, (a, b) in {"H4": ("PRB", "EW"), "H4s1": ("PRB", "ERC"), "H4s2": ("MV", "PRB"), "H4s3": ("FC", "EW")}.items():
            t = vol_ratio_test(net.loc[sel, a], net.loc[sel, b], reps=1000)
            rr[f"{nm}_ln_ratio"] = t["ln_vol_ratio"]
            rr[f"{nm}_p_less"] = t["p_less"]
            rr[f"{nm}_p_greater"] = t["p_greater"]
        for s in STRATS:
            rr[f"vol_{s}"] = float(net.loc[sel, s].std(ddof=1) * math.sqrt(252))
        rows.append(rr)
    pd.DataFrame(rows).to_csv(TAB / f"e4_{tag}_by_era.csv", index=False)
    out["by_era"] = rows
    key[f"E4_{tag}"] = out


# ---------------------------------------------------------------------------------------------

def holm_primaries(key: dict) -> None:
    p = {}
    if "E1" in key:
        p["H1"] = key["E1"]["H1"]["p_one_sided"]
    if "E2" in key:
        p["H2"] = key["E2"]["H2"]["p_one_sided"]
    if "E3" in key and "H3_primary_ind_dAR" in key["E3"]:
        p["H3"] = key["E3"]["H3_primary_ind_dAR"]["p"]
    if "E4_crsp" in key:
        p["H4"] = key["E4_crsp"]["H4"]["p_less"]
    if len(p) == 4:
        adj = st.holm(p)
        key["holm"] = {h: {"p": p[h], "p_holm": adj[h]} for h in p}


def main(which: list[str]) -> None:
    key = load_key()
    if "e1" in which:
        e1(key)
        for t in ("_est1y", "_est5y"):
            if (RESULTS / "e1" / f"windows{t}.csv").exists():
                e1(key, t)
        e1_bfa(key)
    if "e2" in which:
        e2(key)
        e2(key, "_half")
    if "e3" in which:
        e3(key)
    if "e4" in which:
        for t in ("crsp", "ind", "crsp_cov504", "crsp_k3", "crsp_k10"):
            e4(key, t)
    holm_primaries(key)
    save_key(key)
    print(json.dumps({k: v for k, v in key.items() if k in ("holm",)}, indent=1, default=str))


if __name__ == "__main__":
    args = [a.lower() for a in sys.argv[1:]] or ["e1", "e2", "e3", "e4"]
    main(args)
