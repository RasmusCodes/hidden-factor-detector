"""The frozen Yahoo caches, copied once into data/raw/local/yahoo_frozen.

Yahoo's robots.txt disallows scripts, so the S&P 500 stock panel (statarb's panel_tr.parquet, with the
GICS labels of 2026-11-12 in securities.parquet) and SPY / IWF / IWD (contagion-lab's returns.parquet,
log returns of the adjusted close) end on 2026-11-12. The build used to read them from those projects'
folders; it now reads this copy, so a later change in another project cannot move this project's
history or the overlap test that was run against it. snapshot.json records where each file came from
and its sha256; the build notes in its manifest when a source has changed since the copy.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import sources as S
from .paths import FROZEN_DIR, SRC

ETF_COLUMNS = ["SPY", "IWF", "IWD"]
END = "2026-11-12"


def _sources(src: dict) -> dict[str, Path]:
    return {"panel_tr.parquet": src["free_dir"] / "panel_tr.parquet",
            "securities.parquet": src["free_dir"] / "securities.parquet",
            "etf_returns.parquet": src["contagion_returns"]}


def ensure(folder: Path = FROZEN_DIR, src: dict = SRC, log=print) -> dict | None:
    """The snapshot's metadata; copies the caches first if there is no snapshot yet. None when neither
    a snapshot nor the caches exist (no local-only panels are built then)."""
    folder = Path(folder)
    meta_p = folder / "snapshot.json"
    if meta_p.exists():
        return json.loads(meta_p.read_text(encoding="utf-8"))
    srcs = _sources(src)
    if not all(p.exists() for p in srcs.values()):
        return None
    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, p in srcs.items():
        tmp = folder / (name + ".part")
        if name == "etf_returns.parquet":
            df = pd.read_parquet(p)[ETF_COLUMNS]
            df.index = pd.DatetimeIndex(df.index)
            df.to_parquet(tmp)
        else:
            shutil.copyfile(p, tmp)
        tmp.replace(folder / name)
        files[name] = {"from": str(p), "source_sha256": S.sha256(p), "sha256": S.sha256(folder / name)}
        if name != "etf_returns.parquet" and files[name]["sha256"] != files[name]["source_sha256"]:
            raise OSError(f"copy of {p} does not match its source (was it being written?)")
    meta = {"created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "end": END, "files": files,
            "note": "Yahoo caches of statarb and contagion-lab, frozen on 2026-11-12 (Yahoo's robots.txt disallows scripts)"}
    meta_p.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    log(f"  copied the frozen Yahoo caches to {folder}")
    return meta


def load(folder: Path = FROZEN_DIR) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(stock returns, securities with GICS labels, SPY / IWF / IWD log returns)."""
    folder = Path(folder)
    tr = pd.read_parquet(folder / "panel_tr.parquet")
    tr.index = pd.DatetimeIndex(tr.index)
    sec = pd.read_parquet(folder / "securities.parquet")
    etf = pd.read_parquet(folder / "etf_returns.parquet")
    etf.index = pd.DatetimeIndex(etf.index)
    return tr, sec, etf


def drift(meta: dict, src: dict = SRC) -> list[str]:
    """Source caches whose content changed after the snapshot was taken (the snapshot is kept)."""
    out = []
    for name, p in _sources(src).items():
        f = meta.get("files", {}).get(name, {})
        if p.exists() and f.get("source_sha256") and S.sha256(p) != f["source_sha256"]:
            out.append(str(p))
    return out


__all__ = ["ensure", "load", "drift", "ETF_COLUMNS", "END"]
