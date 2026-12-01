"""Build the processed data used by the experiments and the dashboard.

Reads cached copies that other projects on this machine already downloaded (no network access):
  French factors and 49 industries, the Fed GSW zero curve, FRED BAA10Y / T10YIE / DGS3MO,
  Yahoo SPY / IWF / IWD / WTI (contagion-lab), the statarb Yahoo S&P panel with GICS labels,
  EIA-861M electricity sales, and (for the stock-level research) the statarb CRSP build.
Writes data/processed/*.parquet + manifest.json (sha256 of every source), and sample CSVs.

    python scripts/build_data.py
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hfd import factors as fl                     # noqa: E402
from hfd.paths import PROCESSED, ROOT, SAMPLES, SRC  # noqa: E402

LOCAL_SAMPLES = ROOT / "data" / "samples_local"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fred(name: str) -> pd.Series:
    d = pd.read_csv(SRC["fred_dir"] / f"{name}.csv")
    s = pd.to_numeric(d.iloc[:, 1], errors="coerce")
    s.index = pd.to_datetime(d.iloc[:, 0])
    return s.rename(name)


def french_zip(path: Path) -> pd.DataFrame:
    """Parse a Ken French daily CSV zip (percent -> decimal; -99.99 / -999 -> NaN)."""
    import io
    import zipfile
    with zipfile.ZipFile(path) as z:
        text = z.read(z.namelist()[0]).decode("latin-1")
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if "Mkt-RF" in ln or "Mom" in ln)
    rows = [lines[start]]
    for ln in lines[start + 1:]:
        head = ln.split(",")[0].strip()
        if not (head.isdigit() and len(head) == 8):
            break
        rows.append(ln)
    df = pd.read_csv(io.StringIO("\n".join(rows)))
    df = df.rename(columns={df.columns[0]: "date"})
    df["date"] = pd.to_datetime(df["date"].astype(str).str.strip(), format="%Y%m%d")
    df = df.set_index("date").apply(pd.to_numeric, errors="coerce")
    df.columns = [c.strip() for c in df.columns]
    return df.where(df > -99.0) / 100.0


def zero_coupon_return(y: pd.DataFrame, mat: float = 10.0) -> pd.Series:
    """Daily return of a constant-maturity zero from continuously compounded zero yields (percent).
    Held from t-1 (maturity mat) to t (maturity mat - dt); the t yield at mat - dt is interpolated
    linearly between the (mat-1)-year and mat-year points."""
    lo, hi = f"{mat - 1:.1f}", f"{mat:.1f}"
    z = y[[lo, hi]].dropna() / 100.0
    dt = z.index.to_series().diff().dt.days.to_numpy() / 365.25
    y_prev = z[hi].shift(1).to_numpy()
    y_t = z[hi].to_numpy() - dt * (z[hi].to_numpy() - z[lo].to_numpy())
    r = np.exp(-(mat - dt) * y_t + mat * y_prev) - 1.0
    return pd.Series(r, index=z.index).iloc[1:]


def main() -> None:
    PROCESSED.mkdir(parents=True, exist_ok=True)
    SAMPLES.mkdir(parents=True, exist_ok=True)
    LOCAL_SAMPLES.mkdir(parents=True, exist_ok=True)
    manifest = {"built_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "sources": {}, "outputs": {}}

    # ---- French factors (decimal) and the risk-free rate -------------------------------------
    fr = pd.read_parquet(SRC["french_daily"])          # 5-factor (1963-07+) + momentum (1926+)
    fr.index = pd.DatetimeIndex(fr.index)
    manifest["sources"]["french_daily"] = {"path": str(SRC["french_daily"]), "sha256": sha256(SRC["french_daily"])}
    ff3 = french_zip(SRC["french3_zip"])                # 3-factor daily, 1926-07+
    manifest["sources"]["french3_daily_zip"] = {"path": str(SRC["french3_zip"]), "sha256": sha256(SRC["french3_zip"])}
    both = fr.index.intersection(ff3.index)
    gap = float((fr.loc[both, "Mkt-RF"] - ff3.loc[both, "Mkt-RF"]).abs().max())
    manifest["checks"] = {"max_abs_diff_MktRF_ff5_vs_ff3_overlap": gap}
    mktrf = ff3["Mkt-RF"].combine_first(fr["Mkt-RF"])
    rf_fr = ff3["RF"].combine_first(fr["RF"])
    dgs3 = fred("DGS3MO")
    rf_ext = (dgs3 / 100.0 / 252.0).rename("RF")
    rf = rf_fr.combine_first(rf_ext.loc[rf_ext.index > rf_fr.index.max()])
    lib = pd.DataFrame({"MKT": mktrf, "SMB": fr["SMB"].combine_first(ff3["SMB"]),
                        "HML": fr["HML"].combine_first(ff3["HML"]), "RMW": fr["RMW"],
                        "CMA": fr["CMA"], "MOM": fr["Mom"]})
    fr = fr.assign(**{"Mkt-RF": mktrf.reindex(fr.index.union(ff3.index))}).reindex(fr.index.union(ff3.index))
    fr["RF"] = rf_fr
    # ---- 49 industries ------------------------------------------------------------------------
    i49 = pd.read_csv(SRC["ind49_daily"], index_col=0, parse_dates=True)
    i49.index = pd.DatetimeIndex(i49.index)
    manifest["sources"]["ind49_daily"] = {"path": str(SRC["ind49_daily"]), "sha256": sha256(SRC["ind49_daily"])}
    mkt_total = (fr["Mkt-RF"] + fr["RF"]).rename("MKT_TOTAL")
    lib["ENERGY_EQ"] = i49["Oil"] - mkt_total
    lib["SEMIS_EQ"] = i49["Chips"] - mkt_total
    # ---- rates: 10y zero from GSW --------------------------------------------------------------
    gsw = pd.read_parquet(SRC["gsw_zero"])
    gsw.index = pd.DatetimeIndex(gsw.index)
    manifest["sources"]["gsw_zero"] = {"path": str(SRC["gsw_zero"]), "sha256": sha256(SRC["gsw_zero"])}
    z10 = zero_coupon_return(gsw, 10.0)
    # ---- FRED macro: credit and inflation, changes on forward-filled levels ---------------------
    baa = fred("BAA10Y").ffill()
    be = fred("T10YIE").ffill()
    for n in ("BAA10Y", "T10YIE", "DGS3MO"):
        p = SRC["fred_dir"] / f"{n}.csv"
        manifest["sources"][f"fred_{n}"] = {"path": str(p), "sha256": sha256(p)}
    # ---- Yahoo market series (contagion-lab) ---------------------------------------------------
    cr = pd.read_parquet(SRC["contagion_returns"])
    cr.index = pd.DatetimeIndex(cr.index)
    manifest["sources"]["contagion_returns"] = {"path": str(SRC["contagion_returns"]), "sha256": sha256(SRC["contagion_returns"])}
    # ---- free S&P panel with GICS: theme baskets and sector factors ----------------------------
    tr = pd.read_parquet(SRC["free_dir"] / "panel_tr.parquet")
    tr.index = pd.DatetimeIndex(tr.index)
    sec = pd.read_parquet(SRC["free_dir"] / "securities.parquet")
    for n in ("panel_tr.parquet", "securities.parquet"):
        p = SRC["free_dir"] / n
        manifest["sources"][f"free_{n}"] = {"path": str(p), "sha256": sha256(p)}
    gics = sec.set_index("sid")[["name", "gics_sector", "gics_sub_industry", "is_current_member"]]
    spy = cr["SPY"]

    def basket(names):
        names = [n for n in names if n in tr.columns]
        b = tr[names].mean(axis=1, skipna=True)
        cnt = tr[names].notna().sum(axis=1)
        return b.where(cnt >= 3), names

    semis_names = gics.index[gics["gics_sub_industry"].isin(fl.SEMIS_GICS)].tolist()
    themes = {}
    for key, names in (("SEMIS", semis_names), ("AI_INFRA", fl.AI_INFRA_NAMES), ("POWER", fl.POWER_NAMES)):
        b, used = basket(names)
        themes[key] = (b - spy).rename(key)
        manifest["outputs"][f"basket_{key}"] = used

    # assemble the daily library on the union of trading days
    lib = lib.join(pd.DataFrame({"MKT_SPY": spy - rf.reindex(spy.index),
                                 "GROWTH": cr["IWF"] - cr["IWD"],
                                 "OIL": cr["WTI_F"]}), how="outer")
    lib["RATES"] = z10 - rf.reindex(z10.index)
    lib["INFLATION"] = 7.0 * be.diff() / 100.0
    lib["CREDIT"] = -7.0 * baa.diff() / 100.0
    for k, s in themes.items():
        lib[k] = s
    lib["RF"] = rf
    # keep trading days only (days on which the US market return exists or the SPY trades)
    trading = fr.index.union(spy.dropna().index)
    lib = lib.loc[lib.index.isin(trading)].sort_index()
    lib = lib.loc["1926-07-01":]
    # days on which stocks traded but the bond market was closed (Columbus Day, Veterans Day...):
    # the 10y zero price is unchanged, so its return is 0 (the next bond day's return spans both
    # days, with the roll-down measured in calendar time); the excess return is then -RF.
    z_days = (lib.index >= z10.index.min()) & (lib.index <= z10.index.max())
    z_full = z10.reindex(lib.index)
    z_full[z_days & z_full.isna()] = 0.0
    lib["RATES"] = z_full - lib["RF"]
    manifest["checks"]["rates_zero_filled_days"] = int((z_days & z10.reindex(lib.index).isna()).sum())
    lib.to_parquet(PROCESSED / "factors_daily.parquet")
    monthly = fl.to_monthly(lib.drop(columns=["RF"]), min_days=10)
    monthly["RF"] = fl.to_monthly(lib[["RF"]], min_days=10)["RF"]
    # electricity demand (macro, not a return): YoY log growth of US retail sales
    try:
        eia = pd.read_parquet(SRC["eia861m"])
        manifest["sources"]["eia861m"] = {"path": str(SRC["eia861m"]), "sha256": sha256(SRC["eia861m"])}
        tot = eia[eia["measure"] == "total_sales"].groupby("month")["value"].sum()
        tot.index = pd.DatetimeIndex(tot.index).to_period("M").to_timestamp("M")
        monthly["ELEC_DEMAND_YOY"] = np.log(tot).diff(12).reindex(monthly.index)
    except Exception as exc:                       # pragma: no cover - optional source
        print("EIA electricity sales not available:", exc)
    monthly.to_parquet(PROCESSED / "factors_monthly.parquet")

    # US market and industries
    pd.DataFrame({"MKT_TOTAL": mkt_total, "RF": fr["RF"]}).to_parquet(PROCESSED / "market_daily.parquet")
    i49.to_parquet(PROCESSED / "industries49_daily.parquet")

    # GICS sector factors from current S&P 500 members (equal weight minus SPY) for present-day work
    cur = gics[gics["gics_sector"].notna()]
    sect = {}
    for s, members in cur.groupby("gics_sector").groups.items():
        cols = [m for m in members if m in tr.columns]
        b = tr[cols].mean(axis=1, skipna=True).where(tr[cols].notna().sum(axis=1) >= 3)
        sect[f"G:{s}"] = b - spy
    sect = pd.DataFrame(sect).loc["1999-01-04":]
    sect.to_parquet(PROCESSED / "gics_sectors_daily.parquet")
    # present-day stock panel for the case study and the local S&P sample
    keep = [c for c in cur.index if c in tr.columns]
    panel = tr.loc["2014-01-01":, keep]
    panel.to_parquet(PROCESSED / "sp500_free_daily.parquet")
    cur.to_csv(PROCESSED / "gics.csv")

    # ---- samples ---------------------------------------------------------------------------
    # public sample: FF49 industries (Ken French data; redistributable with attribution)
    smp = i49.loc["2016-01-01":, :].dropna(axis=1, how="any")
    smp.round(6).rename_axis("date").to_csv(SAMPLES / "industries49_returns.csv")
    hold = pd.DataFrame({"asset": ["Chips", "Hardw", "Softw", "Util", "ElcEq", "Oil", "Banks", "Drugs", "Food", "Rtail", "RlEst", "Aero"],
                         "weight": [10, 8, 10, 8, 8, 8, 10, 8, 8, 8, 6, 8],
                         "sector": ["Tech", "Tech", "Tech", "Utilities", "Industrials", "Energy", "Financials", "Health",
                                    "Staples", "Discretionary", "Real estate", "Industrials"]})
    hold.to_csv(SAMPLES / "industries49_holdings.csv", index=False)
    # local-only sample (Yahoo-derived, not redistributable): a "sector-diversified" stock portfolio
    names = ["NVDA", "AVGO", "MSFT", "VST", "CEG", "NEE", "ETN", "PWR", "GE", "EQIX", "DLR", "PLD", "ANET",
             "JPM", "UNH", "PG", "KO", "XOM", "AMZN", "COST"]
    names = [n for n in names if n in panel.columns]
    loc = panel.loc["2019-01-01":, names]
    loc.round(6).rename_axis("date").to_csv(LOCAL_SAMPLES / "sp500_stocks_returns.csv")
    pd.DataFrame({"ticker": names, "weight": 1 / len(names),
                  "sector": [cur.loc[n, "gics_sector"] for n in names]}).to_csv(LOCAL_SAMPLES / "sp500_stocks_holdings.csv", index=False)

    for f in sorted(PROCESSED.glob("*.parquet")):
        df = pd.read_parquet(f)
        manifest["outputs"][f.name] = {"rows": int(len(df)), "cols": int(df.shape[1]),
                                       "start": str(pd.DatetimeIndex(df.index).min().date()) if len(df) else "",
                                       "end": str(pd.DatetimeIndex(df.index).max().date()) if len(df) else ""}
    cov = {c: [str(lib[c].first_valid_index().date()), str(lib[c].last_valid_index().date())] for c in lib.columns}
    manifest["factor_coverage"] = cov
    (PROCESSED / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str))
    print(json.dumps(cov, indent=1))
    print("baskets:", {k: manifest["outputs"][f"basket_{k}"] for k in themes})


if __name__ == "__main__":
    main()
