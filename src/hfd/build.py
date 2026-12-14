"""Build the processed data: factor library (daily and monthly), 49 industries, market, the local S&P
panel and GICS factors, the samples, and manifest.json.

Public series are read from data/raw/public, downloaded by scripts/refresh_data.py (see hfd.sources):
Ken French factors, momentum, 49 industries and 6 size / book-to-market portfolios; the Fed GSW zero
curve; Treasury nominal and real par yields; the EIA WTI spot price and EIA-861M electricity sales;
FRED BAA10Y and T10YIE when a copy exists (FRED is intermittent: of this project's copy and
contagion-lab's, the one with the later end date is used).
Local-only series come from sibling projects' caches when they exist and are skipped otherwise: Yahoo
SPY / IWF / IWD / WTI futures (contagion-lab) and the statarb Yahoo S&P 500 panel with GICS labels.
Neither has an allowed refresh source (Yahoo's robots.txt disallows scripts), so they stay frozen at
their cache date; the manifest says so.

The published research results were computed on the frozen vintage data/vintages/research-2026-11-28
(the same sources as cached by other projects on 2026-11-28; see docs/data.md).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import factors as fl
from . import sources as S
from .paths import LOCAL_SAMPLES, PUBLIC_RAW, SAMPLES, SRC

GAP_LIMIT_DAYS = 10        # a longer gap inside a recent daily source means a missing download
GAP_CHECK_FROM = "2003-01-01"
LOCAL_SAMPLE_NAMES = ["NVDA", "AVGO", "MSFT", "VST", "CEG", "NEE", "ETN", "PWR", "GE", "EQIX", "DLR", "PLD", "ANET",
                      "JPM", "UNH", "PG", "KO", "XOM", "AMZN", "COST"]
NO_REFRESH = "not refreshed: Yahoo's robots.txt disallows scripts and no other allowed source is set up"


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


def folder_sha(folder: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(Path(folder).glob("*")):
        if p.is_file():
            h.update(p.name.encode())
            h.update(S.sha256(p).encode())
    return h.hexdigest()


def _end(x) -> str | None:
    x = x.dropna(how="all") if isinstance(x, pd.DataFrame) else x.dropna()
    return None if x.empty else str(pd.Timestamp(x.index.max()).date())


def _max_gap(idx) -> int:
    idx = pd.DatetimeIndex(idx).sort_values()
    idx = idx[idx >= pd.Timestamp(GAP_CHECK_FROM)]
    return int(idx.to_series().diff().dt.days.max()) if len(idx) > 1 else 0


def _write_csv(df: pd.DataFrame, path: Path, **kw) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, lineterminator="\n", **kw)


def build(out: Path, raw: Path = PUBLIC_RAW, samples: Path | None = SAMPLES,
          local_samples: Path | None = LOCAL_SAMPLES, log=print) -> dict:
    out, raw = Path(out), Path(raw)
    out.mkdir(parents=True, exist_ok=True)
    flog_p = raw / "fetch_log.json"
    flog = json.loads(flog_p.read_text(encoding="utf-8")) if flog_p.exists() else {}
    man: dict = {"built_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "sources": {}, "outputs": {},
                 "checks": {}, "zero_filled_days": {}}

    def source(key, path, end, fetch_keys=(), note=None, sha=None):
        e = {"path": str(path), "sha256": sha or S.sha256(Path(path)), "end": end}
        got = [flog[k] for k in fetch_keys if k in flog]
        if got:
            st = [g.get("status") for g in got]
            e["fetch_status"] = "failed" if "failed" in st else ("updated" if "updated" in st else "unchanged")
            e["fetched_utc"] = max(g.get("fetched_utc", "") for g in got)
            ok = [g["last_success_utc"] for g in got if g.get("last_success_utc")]
            if ok:
                e["last_success_utc"] = min(ok)
            if len(got) == 1:
                e["url"] = got[0].get("url")
        else:
            e["fetch_status"] = "not fetched by this project"
        if note:
            e["note"] = note
        man["sources"][key] = e

    # ---- Ken French: factors, momentum, 49 industries, 6 size / book-to-market portfolios ---------
    FF = {k: raw / "french" / n for k, n in S.FRENCH_FILES.items()}
    missing = [str(p) for p in FF.values() if not p.exists()]
    if missing:
        raise FileNotFoundError("public source files missing (run scripts/refresh_data.py): " + ", ".join(missing))
    ff3, ff5, mom = (S.parse_french_zip(FF[k]) for k in ("ff3", "ff5", "mom"))
    i49 = S.parse_french_zip(FF["ind49"], 0)           # table 0 = value-weighted returns
    six = S.parse_french_zip(FF["six"], 0)
    for k, df in (("ff3", ff3), ("ff5", ff5), ("mom", mom), ("ind49", i49), ("six", six)):
        source(f"french_{k}", FF[k], _end(df), (f"french_{k}",))
    both = ff5.index.intersection(ff3.index)
    man["checks"]["max_abs_diff_MktRF_ff5_vs_ff3_overlap"] = float((ff5.loc[both, "Mkt-RF"] - ff3.loc[both, "Mkt-RF"]).abs().max())
    mktrf = ff3["Mkt-RF"].combine_first(ff5["Mkt-RF"])
    rf_fr = ff3["RF"].combine_first(ff5["RF"])
    fdays = mktrf.dropna().index
    french_end = fdays.max()
    mkt_total = (mktrf + rf_fr).rename("MKT_TOTAL")

    # ---- other public daily sources -----------------------------------------------------------
    gsw = S.parse_gsw(raw / "fed" / "feds200628.csv")
    source("fed_gsw", raw / "fed" / "feds200628.csv", _end(gsw["10.0"]), ("fed_gsw",))
    tsy = {}
    for kind in ("nominal", "real"):
        folder = raw / "treasury" / kind
        tsy[kind] = S.parse_treasury(folder)
        years = sorted(p.stem for p in folder.glob("*.csv"))
        if tsy[kind].empty:
            raise FileNotFoundError(f"no Treasury {kind} files in {folder} (run scripts/refresh_data.py)")
        col = "10 Yr" if kind == "nominal" else "10 YR"
        source(f"treasury_{kind}", folder, _end(tsy[kind][col]), (f"treasury_{kind}_{years[-1]}",), sha=folder_sha(folder),
               note=f"{len(years)} yearly files {years[0]}..{years[-1]}")
    nom, real = tsy["nominal"], tsy["real"]
    wti = S.parse_eia_wti(raw / "eia" / "RWTCd.xls")
    source("eia_wti", raw / "eia" / "RWTCd.xls", _end(wti), ("eia_wti",))
    sales = S.parse_eia_861m(raw / "eia" / "sales_revenue.xlsx")
    source("eia_861m", raw / "eia" / "sales_revenue.xlsx", _end(sales), ("eia_861m",))
    gaps = {"fed_gsw": _max_gap(gsw["10.0"].dropna().index), "treasury_nominal": _max_gap(nom["10 Yr"].dropna().index),
            "treasury_real": _max_gap(real["10 YR"].dropna().index), "eia_wti": _max_gap(wti.index)}
    man["checks"]["max_gap_days_since_2003"] = gaps
    bad = {k: v for k, v in gaps.items() if v > GAP_LIMIT_DAYS}
    if bad:
        raise ValueError(f"gap of more than {GAP_LIMIT_DAYS} days inside a daily source (a missing download?): {bad}")
    man["checks"]["wti_nonpositive_days"] = [str(d.date()) for d in wti.index[wti <= 0]]

    # FRED copies (local-only series): this project's or contagion-lab's, whichever ends later
    fred = {}
    for sid in S.FRED_IDS:
        cands = [p for p in (raw / "fred" / f"{sid}.csv", SRC["fred_dir"] / f"{sid}.csv") if p.exists()]
        if not cands:
            continue
        parsed = [(S.parse_fred(p), p) for p in cands]
        s, p = max(parsed, key=lambda sp: sp[0].dropna().index.max())
        fred[sid] = s
        source(f"fred_{sid}", p, _end(s), (f"fred_{sid}",),
               note=None if p.parent == raw / "fred" else "copy cached by contagion-lab (FRED did not answer this project)")

    # Yahoo series cached by contagion-lab (local only, frozen)
    cr = None
    if SRC["contagion_returns"].exists():
        cr = pd.read_parquet(SRC["contagion_returns"])
        cr.index = pd.DatetimeIndex(cr.index)
        source("yahoo_etfs_futures", SRC["contagion_returns"], _end(cr[["SPY", "IWF", "IWD", "WTI_F"]]), note=NO_REFRESH)
    tr = sec = None
    free = SRC["free_dir"]
    if cr is not None and (free / "panel_tr.parquet").exists() and (free / "securities.parquet").exists():
        tr = pd.read_parquet(free / "panel_tr.parquet")
        tr.index = pd.DatetimeIndex(tr.index)
        sec = pd.read_parquet(free / "securities.parquet")
        source("yahoo_sp500_panel", free / "panel_tr.parquet", _end(tr), note=NO_REFRESH)
        source("sp500_securities", free / "securities.parquet", None, note="GICS labels (Wikipedia, via statarb)")

    # ---- trading calendar: French days, then NYSE business days up to the last daily observation ---
    ends = [gsw["10.0"].dropna().index.max(), nom["10 Yr"].dropna().index.max(), wti.index.max()]
    if cr is not None:
        ends.append(cr["SPY"].dropna().index.max())
    last = max(ends)
    tail = S.nyse_days(french_end + pd.Timedelta(days=1), last) if last > french_end else pd.DatetimeIndex([])
    cal = fdays.union(tail)
    man["checks"]["calendar"] = {"french_end": str(french_end.date()), "tail_days": int(len(tail)),
                                 "tail_end": str(tail.max().date()) if len(tail) else None}
    if cr is not None:
        off = cr["SPY"].dropna().index.difference(cal)
        man["checks"]["yahoo_days_not_in_calendar"] = [str(d.date()) for d in off][:20]

    # risk-free: French 1-month bill; after the French data, the Treasury 3-month bill yield / 252
    rf = rf_fr.reindex(cal)
    ext, ext_src = None, None
    if "3 Mo" in nom.columns:
        ext, ext_src = nom["3 Mo"].dropna() / 100.0 / 252.0, "Treasury 3-month bill (par yield curve)"
    elif "DGS3MO" in fred:
        ext, ext_src = fred["DGS3MO"].dropna() / 100.0 / 252.0, "FRED DGS3MO"
    if ext is not None and len(tail):
        e = ext.reindex(ext.index.union(cal)).ffill().reindex(cal)
        rf.loc[tail] = e.loc[tail]
    man["checks"]["rf_after_french"] = ext_src

    # ---- factor library ---------------------------------------------------------------------------
    lib = pd.DataFrame(index=cal)
    lib["MKT"] = mktrf
    lib["SMB"] = ff5["SMB"].combine_first(ff3["SMB"])
    lib["HML"] = ff5["HML"].combine_first(ff3["HML"])
    lib["RMW"] = ff5["RMW"]
    lib["CMA"] = ff5["CMA"]
    lib["MOM"] = mom["Mom"]
    lib["GROWTH_BM"] = six["BIG LoBM"] - six["BIG HiBM"]
    rel = {"ENERGY_EQ": ["Oil"], "SEMIS_EQ": ["Chips"], "HARDW_EQ": ["Hardw"], "TECHHW_EQ": ["Chips", "Hardw"],
           "UTIL_EQ": ["Util"], "POWERHW_EQ": ["Util", "ElcEq"]}
    for name, cols in rel.items():
        lib[name] = i49[cols].mean(axis=1, skipna=False) - mkt_total
    z10, n = S.on_calendar(zero_coupon_return(gsw, 10.0), cal)
    man["zero_filled_days"]["RATES"] = n
    lib["RATES"] = z10 - rf
    be = (nom["10 Yr"] - real["10 YR"]).dropna()
    d_be, n = S.on_calendar_changes(be.diff().iloc[1:], cal)
    man["zero_filled_days"]["INFL_TSY"] = n
    lib["INFL_TSY"] = 7.0 * d_be / 100.0
    oil, n = S.on_calendar(S.price_returns(wti), cal)
    man["zero_filled_days"]["OIL_EIA"] = n
    lib["OIL_EIA"] = oil
    if cr is not None:
        lib["MKT_SPY"] = cr["SPY"].reindex(cal) - rf
        lib["GROWTH"] = (cr["IWF"] - cr["IWD"]).reindex(cal)
        lib["OIL"] = cr["WTI_F"].reindex(cal)
    if "T10YIE" in fred:
        d, n = S.on_calendar_changes(fred["T10YIE"].dropna().diff().iloc[1:], cal)
        man["zero_filled_days"]["INFLATION"] = n
        lib["INFLATION"] = 7.0 * d / 100.0
    if "BAA10Y" in fred:
        d, n = S.on_calendar_changes(fred["BAA10Y"].dropna().diff().iloc[1:], cal)
        man["zero_filled_days"]["CREDIT"] = n
        lib["CREDIT"] = -7.0 * d / 100.0
    gics = None
    if tr is not None:
        gics = sec.set_index("sid")[["name", "gics_sector", "gics_sub_industry", "is_current_member"]]
        spy = cr["SPY"]

        def basket(names):
            names = [x for x in names if x in tr.columns]
            b = tr[names].mean(axis=1, skipna=True)
            return b.where(tr[names].notna().sum(axis=1) >= 3), names

        semis_names = gics.index[gics["gics_sub_industry"].isin(fl.SEMIS_GICS)].tolist()
        for key, names in (("SEMIS", semis_names), ("AI_INFRA", fl.AI_INFRA_NAMES), ("POWER", fl.POWER_NAMES)):
            b, used = basket(names)
            lib[key] = (b - spy).reindex(cal)
            man["outputs"][f"basket_{key}"] = used
    lib = lib.loc["1926-07-01":]
    lib["RF"] = rf.loc["1926-07-01":]
    lib.index.name = None
    lib.to_parquet(out / "factors_daily.parquet")

    # ---- monthly library and electricity demand ----------------------------------------------------
    monthly = fl.to_monthly(lib.drop(columns=["RF"]), min_days=10)
    monthly["RF"] = fl.to_monthly(lib[["RF"]], min_days=10)["RF"]
    g = S.yoy_growth(sales)
    monthly["ELEC_DEMAND_YOY"] = g.reindex(monthly.index)
    monthly["ELEC_DEMAND_NEWS"] = g.diff().reindex(monthly.index)
    monthly.to_parquet(out / "factors_monthly.parquet")
    pd.DataFrame({"sales_mwh": sales, "yoy_log_growth": g, "news": g.diff()}).to_parquet(out / "electricity_monthly.parquet")

    # ---- market, industries, local panels -----------------------------------------------------------
    pd.DataFrame({"MKT_TOTAL": mkt_total, "RF": rf_fr}).to_parquet(out / "market_daily.parquet")
    i49.to_parquet(out / "industries49_daily.parquet")
    if tr is not None:
        cur = gics[gics["gics_sector"].notna()]
        sect = {}
        for s_, members in cur.groupby("gics_sector").groups.items():
            cols = [m for m in members if m in tr.columns]
            b = tr[cols].mean(axis=1, skipna=True).where(tr[cols].notna().sum(axis=1) >= 3)
            sect[f"G:{s_}"] = b - cr["SPY"]
        pd.DataFrame(sect).loc["1999-01-04":].to_parquet(out / "gics_sectors_daily.parquet")
        keep = [c for c in cur.index if c in tr.columns]
        panel = tr.loc["2014-01-01":, keep]
        panel.to_parquet(out / "sp500_free_daily.parquet")
        _write_csv(cur, out / "gics.csv")
        if local_samples is not None:
            names = [x for x in LOCAL_SAMPLE_NAMES if x in panel.columns]
            _write_csv(panel.loc["2019-01-01":, names].round(6).rename_axis("date"), Path(local_samples) / "sp500_stocks_returns.csv")
            _write_csv(pd.DataFrame({"ticker": names, "weight": 1 / len(names),
                                     "sector": [cur.loc[x, "gics_sector"] for x in names]}),
                       Path(local_samples) / "sp500_stocks_holdings.csv", index=False)
    if samples is not None:
        smp = i49.loc["2016-01-01":, :].dropna(axis=1, how="any")
        _write_csv(smp.round(6).rename_axis("date"), Path(samples) / "industries49_returns.csv")

    # ---- manifest ---------------------------------------------------------------------------------
    for f in sorted(out.glob("*.parquet")):
        df = pd.read_parquet(f)
        ix = pd.DatetimeIndex(df.index)
        man["outputs"][f.name] = {"rows": int(len(df)), "cols": int(df.shape[1]),
                                  "start": str(ix.min().date()) if len(df) else "", "end": str(ix.max().date()) if len(df) else ""}
    man["factor_coverage"] = {c: [str(lib[c].first_valid_index().date()), str(lib[c].last_valid_index().date())]
                              for c in lib.columns if lib[c].notna().any()}
    man["series_end"] = series_end_summary(man)
    (out / "manifest.json").write_text(json.dumps(man, indent=2, default=str), encoding="utf-8")
    log("factor end dates: " + ", ".join(f"{c} {v[1]}" for c, v in man["factor_coverage"].items()))
    return man


GROUPS = [  # (name, manifest source keys, what it feeds, refreshable, short name)
    ("Ken French data library", ["french_ff3", "french_ff5", "french_mom", "french_ind49", "french_six"],
     "MKT, SMB, HML, RMW, CMA, MOM, GROWTH_BM, the 49 industries and the industry factors", True, "Ken French"),
    ("Federal Reserve GSW zero curve", ["fed_gsw"], "RATES", True, "Fed GSW"),
    ("U.S. Treasury par yields (nominal and TIPS)", ["treasury_nominal", "treasury_real"],
     "INFL_TSY; the risk-free rate after the French data", True, "Treasury"),
    ("EIA WTI spot price", ["eia_wti"], "OIL_EIA", True, "EIA WTI"),
    ("EIA-861M electricity sales", ["eia_861m"], "electricity demand (monthly)", True, "EIA-861M"),
    ("FRED (BAA10Y, T10YIE)", ["fred_BAA10Y", "fred_T10YIE"], "CREDIT, INFLATION (local only)", True, "FRED"),
    ("Yahoo ETFs and WTI futures (contagion-lab cache)", ["yahoo_etfs_futures"], "MKT_SPY, GROWTH, OIL (local only)",
     False, "Yahoo ETFs"),
    ("Yahoo S&P 500 panel (statarb cache)", ["yahoo_sp500_panel"],
     "SEMIS, AI_INFRA, POWER, GICS sector factors, the 20-stock sample (local only)", False, "Yahoo S&P panel"),
]


def series_end_summary(man: dict) -> list[dict]:
    """One row per source group: end date (earliest end among its files), fetch status, what it feeds."""
    rows = []
    for name, keys, feeds, refreshable, short in GROUPS:
        src = [man["sources"][k] for k in keys if k in man["sources"]]
        if not src:
            continue
        ends = [s["end"] for s in src if s.get("end")]
        st = [s.get("fetch_status") for s in src]
        status = ("failed: previous copy used" if "failed" in st else "fetched" if any(x in ("updated", "unchanged") for x in st)
                  else src[0].get("note") or src[0].get("fetch_status"))
        if not refreshable:
            status = NO_REFRESH
        rows.append({"source": name, "short": short, "feeds": feeds, "end": min(ends) if ends else None, "status": status,
                     "refreshable": refreshable, "fetched_utc": max((s.get("fetched_utc") or "") for s in src) or None})
    return rows


__all__ = ["build", "zero_coupon_return", "series_end_summary", "GROUPS"]
