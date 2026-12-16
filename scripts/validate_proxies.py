"""Which public series may stand in for a local-only exposure in the web terminal (docs/public_proxies.md).

Rule, fixed before any number was computed (commit 5422260): a candidate is accepted when its daily
correlation with the local series is at least 0.71 in absolute value (R^2 >= 0.5) from 2016-01-04 to
the last day both exist; of several passing candidates the highest |corr| wins; otherwise the exposure
stays local-only. Writes results/tables/proxy_validation.csv and prints the table. The decision of
the first run (2026-12-10) is fixed in code as hfd.factors.WEB_FACTORS; a later run on refreshed data
updates the numbers in the table (shown in the web terminal), not the shipped set.

    python scripts/validate_proxies.py [--processed DIR]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hfd.paths import PROCESSED, RESULTS   # noqa: E402

START = "2016-01-04"
BAR = 0.71
# exposure -> (local factor, [(candidate name, expression)])
CANDIDATES = {
    "Inflation": ("INFLATION", [("INFL_TSY", "INFL_TSY")]),
    "Energy": ("OIL", [("OIL_EIA", "OIL_EIA")]),
    "Semiconductor demand": ("SEMIS", [("SEMIS_EQ", "SEMIS_EQ")]),
    "AI infrastructure": ("AI_INFRA", [("HARDW_EQ", "HARDW_EQ"), ("TECHHW_EQ", "TECHHW_EQ")]),
    "Electricity demand": ("POWER", [("UTIL_EQ", "UTIL_EQ"), ("POWERHW_EQ", "POWERHW_EQ")]),
    "Growth": ("GROWTH", [("GROWTH_BM", "GROWTH_BM"), ("-HML", "-HML")]),
}


def series(lib: pd.DataFrame, expr: str) -> pd.Series:
    return -lib[expr[1:]] if expr.startswith("-") else lib[expr]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--processed", type=Path, default=PROCESSED)
    a = ap.parse_args()
    lib = pd.read_parquet(a.processed / "factors_daily.parquet")
    lib.index = pd.DatetimeIndex(lib.index)
    # since 2026-12-16 the local OIL is the EIA spot series itself (the Yahoo futures were retired): the
    # energy test cannot be re-run, so its last result (against the futures) is carried over unchanged
    same_oil = {"OIL", "OIL_EIA"} <= set(lib.columns) and lib["OIL"].equals(lib["OIL_EIA"])
    prev_p = RESULTS / "tables" / "proxy_validation.csv"
    carried = pd.DataFrame()
    if same_oil and prev_p.exists():
        prev = pd.read_csv(prev_p)
        carried = prev[prev["exposure"] == "Energy"]
    rows = []
    for exposure, (local, cands) in CANDIDATES.items():
        if exposure == "Energy" and same_oil:
            continue
        for name, expr in cands:
            d = pd.concat([lib[local], series(lib, expr)], axis=1, keys=["local", "cand"]).loc[START:].dropna()
            c = float(d["local"].corr(d["cand"]))
            rows.append({"exposure": exposure, "local": local, "candidate": name, "corr": round(c, 4),
                         "r2": round(c * c, 4), "n_days": len(d), "start": str(d.index.min().date()),
                         "end": str(d.index.max().date()), "passes": abs(c) >= BAR})
    out = pd.DataFrame(rows)
    out["accepted"] = False
    for exposure, g in out.groupby("exposure"):
        ok = g[g["passes"]]
        if len(ok):
            out.loc[ok["corr"].abs().idxmax(), "accepted"] = True
    if len(carried):
        order = {e: i for i, e in enumerate(CANDIDATES)}
        out = pd.concat([out, carried[out.columns]], ignore_index=True)
        out = out.sort_values("exposure", key=lambda s: s.map(order), kind="stable").reset_index(drop=True)
    # context for the accepted ones: correlation with the factors already in the terminal
    ctx = {}
    for _, r in out[out["accepted"]].iterrows():
        s = series(lib, "-HML" if r["candidate"] == "-HML" else r["candidate"]).loc[START:]
        ctx[r["candidate"]] = {f: round(float(s.corr(lib[f].loc[START:])), 3) for f in ["MKT", "SMB", "HML", "MOM", "RATES"]
                               if f != r["candidate"]}
    (RESULTS / "tables").mkdir(parents=True, exist_ok=True)
    out.to_csv(RESULTS / "tables" / "proxy_validation.csv", index=False, lineterminator="\n")
    pd.set_option("display.width", 200)
    print(out.to_string(index=False))
    print("correlations of accepted candidates with terminal factors:", ctx)
    if same_oil:
        print("Energy: OIL is the EIA spot series since 2026-12-16; the futures-based result is carried over"
              + ("" if len(carried) else " (no earlier table found)"))
        return
    # robustness detail only (the rule above decides): without 2020-04-20..22 (negative WTI settlement)
    d = pd.concat([lib["OIL"], lib["OIL_EIA"]], axis=1).loc[START:].dropna()
    d = d.drop(d.loc["2020-04-20":"2020-04-22"].index)
    print("OIL vs OIL_EIA without 2020-04-20..22:", round(float(d.corr().iloc[0, 1]), 4))


if __name__ == "__main__":
    main()
