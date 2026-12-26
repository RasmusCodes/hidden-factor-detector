"""Make the corrected copy of the research vintage (corrections of 2026-12-24 and 2026-12-26, docs/data.md).

    python -u scripts/correct_vintage.py

data/vintages/research-2026-11-28 holds the processed files the published results were computed on.
Three of its inputs were wrong:
  * the local factors MKT_SPY, GROWTH, SEMIS, AI_INFRA, POWER and the GICS sector factors subtracted
    SPY's log return (or used IWF / IWD log returns) where the rest of the engine uses simple returns
    (correction of 2026-12-24);
  * the stock panel kept the spin-off days that Yahoo left unadjusted (docs/spinoff_days.md; 2026-12-24).
    Since the second correction of 2026-12-26 (Amendment 2), each of these days is checked against its
    listed terms and takes the listed-terms return when Alpaca's value is 1 point or more away from it;
  * the stock panel added CoreSite Realty's dividends to COR's (Cencora's) return on 12 days
    (docs/frozen_cor_days.md; correction of 2026-12-26).

The script first checks that the frozen Yahoo data (data/raw/local/yahoo_frozen) with the vintage's own
GICS labels reproduces the vintage exactly under the old construction, so the inputs are the same. It
then writes data/vintages/research-2026-11-28-corrected-2026-12-26b: the vintage with those factors
rebuilt from simple returns (hfd.build.local_factors), the spin-off days replaced in the panel
(hfd.spinoffs.apply, the checked values written by scripts/value_spinoff_days.py), COR's 12 days
replaced (hfd.frozenfix.apply, the values written by scripts/fix_frozen_cor.py) and the monthly factors
recomputed for the changed columns. Every other file and column is the vintage's own. The copies of
2026-12-24 and 2026-12-26 are left as they were. Local data only, never committed.
"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hfd import alpaca as AL                 # noqa: E402
from hfd import factors as fl                # noqa: E402
from hfd import frozen, frozenfix            # noqa: E402
from hfd import sources as S                 # noqa: E402
from hfd import spinoffs                     # noqa: E402
from hfd.build import group_factor, local_factors  # noqa: E402
from hfd.paths import ALPACA_DIR, FIXES_DIR, FROZEN_DIR, VINTAGES  # noqa: E402

OLD = VINTAGES / "research-2026-11-28"
NEW = VINTAGES / "research-2026-11-28-corrected-2026-12-26b"
LOCAL = ["MKT_SPY", "GROWTH", "SEMIS", "AI_INFRA", "POWER"]


def max_diff(a: pd.DataFrame | pd.Series, b: pd.DataFrame | pd.Series) -> float:
    """Largest absolute difference; inf when the missing values are not in the same places."""
    a, b = a.align(b, join="outer")
    if not (a.isna() == b.isna()).all(axis=None):
        return float("inf")
    d = (a - b).abs()
    return float(np.nanmax(d.to_numpy())) if d.notna().any(axis=None) else 0.0


def checked_days(feed: str | None) -> list[str]:
    """Each spin-off day's check (Amendment 2): date, ticker, kind and handling, never a value."""
    p = ALPACA_DIR / spinoffs.checked_file(feed) if feed else None
    if p is None or not p.exists():
        return ["not checked: the days are set missing"]
    df = pd.read_parquet(p)
    return [f"{pd.Timestamp(r.date).date()} {r.ticker}: {r.kind} ({r.handling})" for r in df.itertuples(index=False)]


def old_construction(etf, tr, gics, cal, rf):
    """The vintage's construction: SPY's log return subtracted from simple stock returns."""
    spy = etf["SPY"]
    out = pd.DataFrame(index=cal)
    out["MKT_SPY"] = spy.reindex(cal) - rf
    out["GROWTH"] = (etf["IWF"] - etf["IWD"]).reindex(cal)
    semis = gics.index[gics["gics_sub_industry"].isin(fl.SEMIS_GICS)].tolist()
    for key, names in (("SEMIS", semis), ("AI_INFRA", fl.AI_INFRA_NAMES), ("POWER", fl.POWER_NAMES)):
        out[key] = group_factor(tr, names, spy)[0].reindex(cal)
    cur = gics[gics["gics_sector"].notna()]
    sect = {f"G:{s_}": group_factor(tr, list(m), spy)[0] for s_, m in cur.groupby("gics_sector").groups.items()}
    return out, pd.DataFrame(sect).loc["1999-01-04":]


def main() -> int:
    lib = pd.read_parquet(OLD / "factors_daily.parquet")
    mon = pd.read_parquet(OLD / "factors_monthly.parquet")
    sect_old = pd.read_parquet(OLD / "gics_sectors_daily.parquet")
    panel_old = pd.read_parquet(OLD / "sp500_free_daily.parquet")
    gics = pd.read_csv(OLD / "gics.csv", index_col=0)
    tr, _, etf = frozen.load(FROZEN_DIR)
    cal, rf = pd.DatetimeIndex(lib.index), lib["RF"]

    # 1. the frozen data reproduce the vintage under the old construction
    old, old_sect = old_construction(etf, tr, gics, cal, rf)
    checks = {c: max_diff(old[c], lib[c]) for c in LOCAL}
    checks["gics_sectors"] = max_diff(old_sect[sect_old.columns], sect_old)
    checks["panel"] = max_diff(tr.loc["2014-01-01":, panel_old.columns].reindex(panel_old.index), panel_old)
    print("reproduction of the vintage (max |diff|):", {k: float(f"{v:.3g}") for k, v in checks.items()}, flush=True)
    if any(v > 1e-12 for v in checks.values()):
        print("the frozen data do not reproduce the vintage; nothing written")
        return 2

    # 2. the corrected construction
    try:
        feed = AL.feed_setting()[0]
    except ValueError:
        feed = None
    tr2, spin = spinoffs.apply(tr, spinoffs.load_values(ALPACA_DIR, feed))
    tr2, cor = frozenfix.apply(tr2, frozenfix.load_values(FIXES_DIR))
    loc, sect, used = local_factors(etf, tr2, gics, cal, rf)
    lib2 = lib.copy()
    for c in LOCAL:
        lib2[c] = loc[c].reindex(lib.index)
    sect2 = sect.reindex(index=sect_old.index, columns=sect_old.columns)
    panel2 = tr2.loc["2014-01-01":, panel_old.columns].reindex(panel_old.index)
    mon2 = mon.copy()
    m = fl.to_monthly(lib2[LOCAL], min_days=10)
    for c in LOCAL:
        mon2[c] = m[c].reindex(mon.index)
    other = [c for c in lib.columns if c not in LOCAL]
    assert max_diff(lib2[other], lib[other]) == 0.0 and lib2.index.equals(lib.index)

    NEW.mkdir(parents=True, exist_ok=True)
    for p in sorted(OLD.glob("*")):
        if p.is_file() and p.name != "VINTAGE.txt":
            shutil.copy2(p, NEW / p.name)
    lib2.to_parquet(NEW / "factors_daily.parquet")
    mon2.to_parquet(NEW / "factors_monthly.parquet")
    sect2.to_parquet(NEW / "gics_sectors_daily.parquet")
    panel2.to_parquet(NEW / "sp500_free_daily.parquet")
    man = json.loads((OLD / "manifest.json").read_text(encoding="utf-8"))
    man["correction_2026_12_24"] = {
        "made_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "from": OLD.name,
        "what": "MKT_SPY, GROWTH, SEMIS, AI_INFRA, POWER and the GICS sector factors rebuilt from simple returns "
                "(SPY / IWF / IWD were log returns); spin-off days replaced in the stock panel; monthly factors "
                "recomputed for the changed columns. Everything else unchanged.",
        "reproduction_max_abs_diff": checks, "spinoff_days": spin, "spinoff_feed": feed,
        "basket_names": used, "script": "scripts/correct_vintage.py"}
    man["correction_2026_12_26"] = {
        "what": "COR's 12 CoreSite-dividend days in the stock panel replaced by Cencora's own return "
                "(docs/frozen_cor_days.md); GICS sector factors recomputed with them.",
        "cor_days": cor, "script": "scripts/correct_vintage.py"}
    man["correction_2026_12_26b"] = {
        "what": "The spin-off days checked against their listed terms (docs/spinoff_days.md, Amendment 2): a day "
                "1 point or more off takes the listed-terms return, a day within 1 point keeps Alpaca's value; "
                "GICS sector factors recomputed with them.",
        "spinoff_days": checked_days(feed), "script": "scripts/correct_vintage.py"}
    (NEW / "manifest.json").write_text(json.dumps(man, indent=2, default=str), encoding="utf-8")
    shas = {p.name: S.sha256(p) for p in sorted(NEW.glob("*")) if p.is_file() and p.name != "VINTAGE.txt"}
    (NEW / "VINTAGE.txt").write_text(
        f"Corrected copy of {OLD.name}, made {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC by scripts/correct_vintage.py "
        "(corrections of 2026-12-24 and 2026-12-26, docs/data.md).\nThe local factors are rebuilt from simple returns, "
        "the spin-off days of docs/spinoff_days.md (checked against their listed terms, Amendment 2) and COR's days "
        "of docs/frozen_cor_days.md are replaced; every other file and column is the vintage's own.\n"
        "Reproduce the corrected research with HFD_PROCESSED pointing here.\n" + json.dumps(shas, indent=1) + "\n",
        encoding="utf-8")

    # 3. what changed
    print(f"spin-off days: {spin['replaced']} replaced, missing {spin['set_missing'] or 'none'}, "
          f"not in the panel {spin['not_in_panel'] or 'none'}; checked: " + "; ".join(checked_days(feed)))
    print(f"COR days: {cor['replaced']} replaced, missing {cor['set_missing'] or 'none'}, "
          f"not in the panel {cor['not_in_panel'] or 'none'}")
    for c in LOCAL:
        d = (lib2[c] - lib[c]).dropna()
        print(f"  {c:9s} max |change| {d.abs().max():.2e}, mean change {d.mean():+.2e}/day ({d.mean() * 252:+.4f}/yr) "
              f"from {d.index.min().date()}")
    ds = (sect2 - sect_old).stack().dropna()
    print(f"  G:*       max |change| {ds.abs().max():.2e}, mean change {ds.mean():+.2e}/day")
    dp = (panel2 - panel_old).stack().dropna()
    print(f"  panel     {int((dp.abs() > 0).sum())} values changed; spin-off days: "
          + ", ".join(f"{t} {d}" for d, t, _ in spinoffs.DAYS) + f"; {frozenfix.TICKER}: {len(frozenfix.DAYS)} days")
    print(f"written: {NEW}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
