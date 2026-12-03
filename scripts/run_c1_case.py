"""C1 - a hidden AI-infrastructure factor (pre-registration, case study).

Window W1 = 2023-01-03..2026-11-12 (test) and W0 = 2017-01-03..2019-12-31 (placebo), current S&P 500
members with GICS labels and complete returns (Yahoo panel, survivorship-biased by construction).
Excess returns are regressed on MKT_SPY and 11 GICS sector factors (equal-weighted sector return
minus SPY, from the window universe); residual correlation PCA; residual PCs 1-3 are correlated with
the frozen theme baskets (residualised on the same regressors).

Exploratory extras (labelled as such in the report): a rolling timeline of the residual structure
and of the AI-basket correlation, and the 20-stock local sample portfolio's hidden overlap.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hfd import exposures as ex                    # noqa: E402
from hfd import factors as fl                      # noqa: E402
from hfd import nfactors as nf                     # noqa: E402
from hfd.paths import PROCESSED, ROOT              # noqa: E402
from hfd.pca import fit_pca                        # noqa: E402
from hfd.regression import multi_ols               # noqa: E402
from hfd.research import results_dir               # noqa: E402

OUT = results_dir("c1")
WINDOWS = {"W1_test": ("2023-01-03", "2026-11-12"), "W0_placebo": ("2017-01-03", "2019-12-31")}


def load():
    panel = pd.read_parquet(PROCESSED / "sp500_free_daily.parquet")
    panel.index = pd.DatetimeIndex(panel.index)
    gics = pd.read_csv(PROCESSED / "gics.csv", index_col=0)
    lib = pd.read_parquet(PROCESSED / "factors_daily.parquet")
    lib.index = pd.DatetimeIndex(lib.index)
    return panel, gics, lib


def analyse_window(panel, gics, lib, start, end):
    blk = panel.loc[start:end]
    blk = blk.loc[:, blk.notna().all()]
    names = [c for c in blk.columns if c in gics.index and isinstance(gics.loc[c, "gics_sector"], str)]
    blk = blk[names]
    F = lib.loc[blk.index, ["MKT_SPY", "RF"]]
    ok = F.notna().all(axis=1)
    blk, F = blk.loc[ok], F.loc[ok]
    spy = F["MKT_SPY"] + F["RF"]
    sectors = gics.loc[names, "gics_sector"]
    sect = {f"G:{s}": blk[list(m)].mean(axis=1) - spy for s, m in sectors.groupby(sectors).groups.items()}
    known = pd.concat([F["MKT_SPY"], pd.DataFrame(sect)], axis=1)
    Rx = blk.sub(F["RF"], axis=0)
    res = ex.residual_pca(Rx, known, k=5)
    scores = res["scores"]
    Xk = known.to_numpy()

    def resid_basket(members):
        m = [x for x in members if x in blk.columns]
        if len(m) < 3:
            return None, m
        b = (blk[m].mean(axis=1) - spy).to_numpy()
        e = multi_ols(b[:, None], Xk)["resid"][:, 0]
        return e, m

    baskets = {"AI_INFRA": fl.AI_INFRA_NAMES, "POWER": fl.POWER_NAMES,
               "SEMIS": gics.index[gics["gics_sub_industry"].isin(fl.SEMIS_GICS)].tolist()}
    corr, members = {}, {}
    for b, lst in baskets.items():
        e, m = resid_basket(lst)
        members[b] = m
        corr[b] = {pc: (float(np.corrcoef(scores[pc], e)[0, 1]) if e is not None else np.nan) for pc in ["RPC1", "RPC2", "RPC3"]}
    spreads = {}
    for pc in ["RPC1", "RPC2", "RPC3"]:
        sign = np.sign(corr["AI_INFRA"][pc]) or 1.0
        sp = ex.group_spread(res["loadings"][pc] * sign, sectors, top=30)
        spreads[pc] = {"n_sectors": sp["n_groups"], "sector_counts": sp["counts"].to_dict(), "top30": sp["members"]}
    return {"N": len(names), "T": len(blk), "start": str(blk.index[0].date()), "end": str(blk.index[-1].date()),
            "n_above_edge": res["n_above_edge"], "mp_edge": res["mp_edge"],
            "top_resid_eigs": [float(x) for x in res["eigenvalues"][:8]],
            "corr": corr, "spreads": spreads, "basket_members": members,
            "median_r2_known": float(res["r2_known"].median())}, res, sectors


def timeline(panel, gics, lib, window=252, step=63):
    """Exploratory: rolling residual structure and AI-basket correlation (sector factors from all
    current members, so they are external to each window's residual panel only approximately)."""
    sect_all = pd.read_parquet(PROCESSED / "gics_sectors_daily.parquet")
    sect_all.index = pd.DatetimeIndex(sect_all.index)
    rows = []
    idx = panel.loc["2015-01-01":].index
    for end in range(window, len(idx) + 1, step):
        d0, d1 = idx[end - window], idx[end - 1]
        blk = panel.loc[d0:d1]
        blk = blk.loc[:, blk.notna().all()]
        F = lib.loc[blk.index, ["MKT_SPY", "RF"]]
        S = sect_all.loc[blk.index]
        ok = F.notna().all(axis=1) & S.notna().all(axis=1)
        blk, F, S = blk.loc[ok], F.loc[ok], S.loc[ok]
        if len(blk) < window * 0.9:
            continue
        known = pd.concat([F["MKT_SPY"], S], axis=1)
        Rx = blk.sub(F["RF"], axis=0)
        o = multi_ols(Rx.to_numpy(), known.to_numpy())
        pca = fit_pca(o["resid"], n_components=3, standardize=True)
        edge = nf.mp_edge(Rx.shape[1], Rx.shape[0])
        spy = F["MKT_SPY"] + F["RF"]
        m = [x for x in fl.AI_INFRA_NAMES if x in blk.columns]
        b = (blk[m].mean(axis=1) - spy).to_numpy()
        e = multi_ols(b[:, None], known.to_numpy())["resid"][:, 0]
        sc = pca.transform(o["resid"])
        cors = [float(np.corrcoef(sc[:, j], e)[0, 1]) for j in range(3)]
        rows.append({"end": d1, "N": Rx.shape[1], "n_above_edge": int(np.sum(pca.eigenvalues > edge)),
                     "rpc1_over_edge": float(pca.eigenvalues[0] / edge),
                     "max_abs_corr_ai_rpc123": float(np.max(np.abs(cors))), "best_rpc": int(np.argmax(np.abs(cors)) + 1)})
    return pd.DataFrame(rows).set_index("end")


def sample_portfolio(panel, gics, lib, res_w1, sectors_w1):
    """Exploratory illustration: the local 20-stock 'sector-diversified' sample portfolio."""
    p = ROOT / "data" / "samples_local" / "sp500_stocks_holdings.csv"
    if not p.exists():
        return {}
    h = pd.read_csv(p)
    w = h.set_index("ticker")["weight"]
    w = w[w.index.isin(res_w1["loadings"].index)]
    w = w / w.sum()
    ov = ex.overlap_table(w, res_w1["loadings"][["RPC1", "RPC2", "RPC3"]], sectors_w1)
    R = panel.loc["2023-01-03":"2026-11-12", w.index]
    F = lib.loc[R.index, fl.F_DASHBOARD].dropna()
    R = R.loc[F.index]
    y = (R * w).sum(axis=1) - lib.loc[R.index, "RF"]
    tab, stats = ex.factor_regression(y, F)
    return {"overlap_by_sector": ov.round(4).to_dict(), "factor_betas": tab.round(3).to_dict(), "fit": stats,
            "weights": w.round(4).to_dict()}


def main():
    panel, gics, lib = load()
    summary = {}
    keep = {}
    for name, (s, e) in WINDOWS.items():
        out, res, sectors = analyse_window(panel, gics, lib, s, e)
        summary[name] = out
        keep[name] = (res, sectors)
        res["loadings"].join(sectors.rename("sector")).to_csv(OUT / f"residual_loadings_{name}.csv")
        print(name, "N", out["N"], "T", out["T"], "above edge", out["n_above_edge"],
              "corr AI", {k: round(v, 3) for k, v in out["corr"]["AI_INFRA"].items()}, flush=True)
    w1, w0 = summary["W1_test"], summary["W0_placebo"]
    qualifying = [pc for pc, c in w1["corr"]["AI_INFRA"].items() if abs(c) >= 0.6 and w1["spreads"][pc]["n_sectors"] >= 3]
    placebo_hits = [pc for pc, c in w0["corr"]["AI_INFRA"].items() if abs(c) >= 0.6]
    summary["C1_test_part"] = {"qualifying_pcs": qualifying, "passed": bool(qualifying)}
    summary["C1_placebo_part"] = {"pcs_reaching_0.6": placebo_hits, "passed": not placebo_hits}
    summary["C1_supported"] = bool(qualifying) and not placebo_hits
    tl = timeline(panel, gics, lib)
    tl.to_csv(OUT / "timeline_exploratory.csv")
    summary["sample_portfolio_exploratory"] = sample_portfolio(panel, gics, lib, *keep["W1_test"])
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    print("C1 supported:", summary["C1_supported"], "| test:", summary["C1_test_part"], "| placebo:", summary["C1_placebo_part"])


if __name__ == "__main__":
    main()
