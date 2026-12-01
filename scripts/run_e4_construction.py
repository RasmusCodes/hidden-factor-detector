"""E4 - Does factor-based diversification improve realised risk? (pre-registration section Q4)

Monthly rebalanced long-only books on CRSP S&P 500 members (or the FF49 industries with
--universe ind): EW, CW, MV, ERC, PRB (PCA risk budgeting = max effective number of bets over k
principal factors + specific risk), FC (minimum tracking variance to EW with zero exposure to
PC2..PCk). Risk model: PCA k-factor model on the trailing `cov_days` daily sample covariance.

    python scripts/run_e4_construction.py                       # primary: stocks, k=5, 252 days
    python scripts/run_e4_construction.py --universe ind        # replication on 49 industries
    python scripts/run_e4_construction.py --cov-days 504        # E5 sensitivity
    python scripts/run_e4_construction.py --k 3 / --k 10        # E5 sensitivity
Stage 1 (targets, resumable, one pickle per month) then stage 2 (simulation + metrics).
"""
from __future__ import annotations

import argparse
import pickle
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hfd import construction as C                  # noqa: E402
from hfd.backtest import simulate                  # noqa: E402
from hfd.paths import PROCESSED, SRC               # noqa: E402
from hfd.research import factor_library, load_crsp_daily, load_crsp_monthly, results_dir  # noqa: E402

STRATS = ["EW", "CW", "MV", "ERC", "PRB", "FC"]


def month_ends(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    s = pd.Series(index, index=index)
    return pd.DatetimeIndex(s.groupby(index.to_period("M")).max().to_numpy())


def realised_buckets(rm: C.RiskModel, w: np.ndarray, Rn: np.ndarray) -> float:
    """Ex-post ENB in the holding month: realised variances of the principal-factor returns and of
    the portfolio's specific return (diagonal approximation, formation-time eigenvectors)."""
    R = np.where(np.isnan(Rn), 0.0, Rn)
    F = R @ rm.V
    E = R - F @ rm.V.T
    f = rm.V.T @ w
    c = np.concatenate([f * f * F.var(axis=0, ddof=1), [float(np.var(E @ w, ddof=1))]])
    return C.enb(c)


def stage_targets(args, out: Path) -> None:
    tdir = out / "targets"
    tdir.mkdir(parents=True, exist_ok=True)
    if args.universe == "crsp":
        tr, mem = load_crsp_daily()
        mon = load_crsp_monthly()
        mon["ym"] = mon["date"].dt.to_period("M")
        ub, cap = 0.05, 0.30
        first, last = "1963-12", "2024-11"
    else:
        ind = pd.read_parquet(PROCESSED / "industries49_daily.parquet")
        tr = ind.astype(np.float32)
        mcap = pd.read_csv(SRC["ind49_daily"].parent / "ind49_mcap.csv", index_col=0, parse_dates=True)
        mcap.index = mcap.index.to_period("M")
        ub, cap = 0.10, None
        first, last = "1963-12", "2026-08"
    cols = np.asarray(tr.columns)
    vals = tr.values
    ends_all = month_ends(tr.index)
    ends = ends_all[(ends_all >= pd.Timestamp(first + "-01")) & (ends_all <= pd.Timestamp(last + "-01") + pd.offsets.MonthEnd(0))]
    if args.trial:
        ends = pd.DatetimeIndex([e for e in ends if (e.year, e.month) in ((1965, 6), (1995, 6), (2020, 6))])
    pos_of = {d: i for i, d in enumerate(tr.index)}
    for t in ends:
        f = tdir / f"{t.date()}.pkl"
        if f.exists():
            continue
        t0 = time.time()
        p = pos_of[t]
        if p + 1 < args.cov_days:
            continue
        rows = np.arange(p - args.cov_days + 1, p + 1)
        blk = vals[rows]
        ok = ~np.isnan(blk).any(axis=0)
        if args.universe == "crsp":
            m = mon[(mon["ym"] == t.to_period("M")) & mon["member"] & mon["alive"] & (mon["mcap"] > 0)]
            m = m.drop_duplicates("permno").set_index("permno")
            elig = np.array([c in m.index for c in cols]) & ok
            names = cols[elig]
            mc = m.loc[names, "mcap"].to_numpy(dtype=float)
            groups = m.loc[names, "ff12"].fillna(0).astype(int).to_numpy()
        else:
            names = cols[ok]
            mrow = mcap.loc[t.to_period("M")] if t.to_period("M") in mcap.index else None
            mc = mrow.reindex(names).to_numpy(dtype=float) if mrow is not None else np.full(len(names), np.nan)
            groups = None
        X = blk[:, np.isin(cols, names)].astype(np.float64)
        rm = C.risk_model_from_returns(X, k=args.k)
        n = len(names)
        w = {"EW": np.full(n, 1.0 / n)}
        w["CW"] = C.cap_weight(np.nan_to_num(mc, nan=0.0)) if np.nansum(mc) > 0 else w["EW"]
        w["MV"], st_mv = C.min_variance(rm, ub=ub, groups=groups, group_cap=cap)
        w_erc = C.erc(rm)
        erc_projected = bool(w_erc.max() > ub + 1e-9 or (groups is not None and
                             np.bincount(np.unique(groups, return_inverse=True)[1], weights=w_erc).max() > cap + 1e-9))
        w["ERC"] = C.project_feasible(w_erc, ub, groups, cap) if erc_projected else w_erc
        sd = np.sqrt(np.diag(rm.cov()))
        invvol = (1 / sd) / np.sum(1 / sd)
        w["PRB"], enb_prb = C.max_enb(rm, ub=ub, groups=groups, group_cap=cap, starts=[w["EW"], invvol, w["ERC"]])
        w["FC"], st_fc = C.factor_constrained(rm, w["EW"], neutral=list(range(1, args.k)), ub=ub, groups=groups, group_cap=cap)
        info = {"N": n, "mv_status": st_mv, "fc_status": st_fc, "erc_projected": erc_projected, "seconds": 0.0}
        for s in STRATS:
            b = rm.buckets(w[s])
            info[f"enb_exante_{s}"] = C.enb(b)
            info[f"vol_exante_{s}"] = float(np.sqrt(b.sum() * 252))
            info[f"pc1share_exante_{s}"] = float(b[0] / b.sum())
            info[f"maxw_{s}"] = float(w[s].max())
        # realised ENB in the holding month (formation-time eigenvectors)
        nxt = ends_all[ends_all > t]
        if len(nxt):
            hold = np.arange(p + 1, pos_of[nxt[0]] + 1)
            Rn = vals[hold][:, np.isin(cols, names)].astype(np.float64)
            for s in STRATS:
                info[f"enb_real_{s}"] = realised_buckets(rm, w[s], Rn)
        info["seconds"] = round(time.time() - t0, 2)
        with open(f, "wb") as fh:
            pickle.dump({"date": t, "names": names, "w": w, "info": info}, fh)
        print(f"{t.date()} N={n} MV={st_mv} FC={st_fc} ENB(PRB)={enb_prb:.2f} {info['seconds']}s", flush=True)


def stage_simulate(args, out: Path) -> None:
    tdir = out / "targets"
    files = sorted(tdir.glob("*.pkl"))
    recs = [pickle.load(open(f, "rb")) for f in files]
    if args.universe == "crsp":
        tr, _ = load_crsp_daily(float32=False)
        end = pd.Timestamp("2024-12-31")
    else:
        tr = pd.read_parquet(PROCESSED / "industries49_daily.parquet")
        end = pd.Timestamp("2026-09-30")
    used = sorted(set(np.concatenate([r["names"] for r in recs])))
    R = tr[used]
    rf = factor_library()["RF"]
    info = pd.DataFrame([{"date": r["date"], **r["info"]} for r in recs]).set_index("date")
    info.to_csv(out / "rebalance_info.csv")
    daily = {}
    reb = {}
    for s in STRATS:
        targets = {r["date"]: pd.Series(r["w"][s], index=r["names"]) for r in recs}
        res = simulate(R, rf, targets, cost_bps=10.0, end=end)
        daily[s] = res.daily
        reb[s] = res.rebalances
        print(s, "simulated", len(res.daily), "days", flush=True)
    gross = pd.DataFrame({s: daily[s]["gross"] for s in STRATS})
    net = pd.DataFrame({s: daily[s]["net"] for s in STRATS})
    turn = pd.DataFrame({s: reb[s]["turnover"] for s in STRATS})
    gross.to_parquet(out / "daily_gross.parquet")
    net.to_parquet(out / "daily_net10.parquet")
    turn.to_csv(out / "turnover.csv")
    # high-cost version from gross returns and turnover (25 bp one-way): on the first holding day
    # after each rebalance, net = (1 - c)(1 + gross) - 1; costs do not change the drifted weights
    net25 = gross.copy()
    for s in STRATS:
        c = reb[s]["turnover"].to_numpy() * 25e-4
        first_after = net25.index.searchsorted(reb[s].index, side="right")
        col = net25.columns.get_loc(s)
        for i, j in enumerate(first_after):
            if j < len(net25):
                net25.iloc[j, col] = (1 - c[i]) * (1 + gross.iloc[j, col]) - 1
    net25.to_parquet(out / "daily_net25.parquet")
    print("done", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", choices=["crsp", "ind"], default="crsp")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--cov-days", type=int, default=252)
    ap.add_argument("--stage", choices=["targets", "simulate", "all"], default="all")
    ap.add_argument("--trial", action="store_true", help="three months only, separate output folder")
    a = ap.parse_args()
    tag = a.universe + ("" if a.k == 5 else f"_k{a.k}") + ("" if a.cov_days == 252 else f"_cov{a.cov_days}")
    if a.trial:
        tag += "_trial"
        a.stage = "targets"
    out = results_dir("e4") / tag
    out.mkdir(parents=True, exist_ok=True)
    if a.stage in ("targets", "all"):
        stage_targets(a, out)
    if a.stage in ("simulate", "all"):
        stage_simulate(a, out)
