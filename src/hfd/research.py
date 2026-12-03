"""Helpers shared by the experiment scripts: CRSP panels, window universes, checkpointing."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .paths import PROCESSED, RESULTS, SRC

ERAS = {"A 1963-1979": (1963, 1979), "B 1980-1999": (1980, 1999), "C 2000-2012": (2000, 2012),
        "D 2013-2024": (2013, 2026)}


def era_of(year: int) -> str | None:
    for name, (a, b) in ERAS.items():
        if a <= year <= b:
            return name
    return None


def load_crsp_daily(float32: bool = True) -> tuple[pd.DataFrame, pd.DataFrame]:
    """CRSP daily total returns (incl. delisting returns) and the daily S&P 500 membership flags."""
    d = SRC["crsp_dir"]
    tr = pd.read_parquet(d / "panel_tr.parquet")
    if float32:
        tr = tr.astype(np.float32)
    mem = pd.read_parquet(d / "panel_member.parquet")
    tr.index = pd.DatetimeIndex(tr.index)
    mem.index = pd.DatetimeIndex(mem.index)
    return tr, mem


def load_crsp_monthly() -> pd.DataFrame:
    m = pd.read_parquet(SRC["crsp_dir"] / "monthly.parquet",
                        columns=["permno", "date", "mcap", "member", "alive", "ff12", "ff12_name"])
    m["permno"] = m["permno"].astype(str)
    return m


def window_universe(tr: pd.DataFrame, mem: pd.DataFrame, rows: np.ndarray, require_member: bool = True) -> tuple[np.ndarray, np.ndarray]:
    """Columns that are S&P 500 members on the first row of the window and have no missing return
    in the window. Returns (column positions, float64 block T x N)."""
    blk = tr.values[rows]
    ok = ~np.isnan(blk).any(axis=0)
    if require_member:
        ok &= mem.values[rows[0]]
    cols = np.where(ok)[0]
    return cols, blk[:, cols].astype(np.float64)


def year_rows(index: pd.DatetimeIndex) -> dict[int, np.ndarray]:
    years = index.year
    return {int(y): np.where(years == y)[0] for y in np.unique(years)}


def factor_library(freq: str = "daily") -> pd.DataFrame:
    df = pd.read_parquet(PROCESSED / f"factors_{freq}.parquet")
    df.index = pd.DatetimeIndex(df.index)
    return df


class Checkpoint:
    """Append-only CSV of result rows keyed by `key`; lets long runs resume."""

    def __init__(self, path: Path, key: str):
        self.path = Path(path)
        self.key = key
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.done = set()
        if self.path.exists():
            try:
                df = pd.read_csv(self.path)
                self.done = set(df[key].astype(str))
            except Exception:
                self.done = set()

    def has(self, k) -> bool:
        return str(k) in self.done

    def add(self, row: dict) -> None:
        new = not self.path.exists()
        if not new:
            with open(self.path, newline="") as f:
                header = next(csv.reader(f), [])
            extra = [c for c in row if c not in header]
            if extra:                                   # widen the header, keep old rows
                rows = read_checkpoint(self.path)
                rows.append({c: row.get(c, "") for c in header + extra})
                with open(self.path, "w", newline="") as f:
                    w = csv.DictWriter(f, fieldnames=header + extra)
                    w.writeheader()
                    w.writerows(rows)
                self.done.add(str(row[self.key]))
                return
            fields = header
        else:
            fields = list(row.keys())
        with open(self.path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            if new:
                w.writeheader()
            w.writerow(row)
        self.done.add(str(row[self.key]))


def read_checkpoint(path: Path) -> list[dict]:
    """Rows of a checkpoint CSV; rows longer than the header keep their extra values as extra_<i>."""
    out = []
    with open(path, newline="") as f:
        r = csv.reader(f)
        header = next(r, [])
        for vals in r:
            d = dict(zip(header, vals))
            for i, v in enumerate(vals[len(header):]):
                d[f"extra_{i + 1}"] = v
            out.append(d)
    return out


def save_json(obj, path: Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, indent=2, default=str))


def results_dir(name: str) -> Path:
    p = RESULTS / name
    p.mkdir(parents=True, exist_ok=True)
    return p
