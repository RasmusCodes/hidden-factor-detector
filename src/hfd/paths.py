"""Where the data live. Public sources are downloaded into data/raw/public by scripts/refresh_data.py;
local-only caches (CRSP, Yahoo) belong to sibling projects on this machine (read-only; override their
base folder with HFD_SOURCES). The Yahoo caches are copied once into data/raw/local/yahoo_frozen, and
Alpaca prices are stored in data/raw/local/alpaca. HFD_PROCESSED points the code at another processed folder, e.g. the
frozen research vintage data/vintages/research-2026-11-28 that the published results were computed on."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]                 # hidden-factor-detector/
SOURCES = Path(os.environ.get("HFD_SOURCES", ROOT.parent))  # the folder that holds this repository
DATA = ROOT / "data"
RAW = DATA / "raw"
PUBLIC_RAW = RAW / "public"
LOCAL_RAW = RAW / "local"                    # licensed or account-bound data: never committed or published
ALPACA_DIR = LOCAL_RAW / "alpaca"            # Alpaca returns store, fetch log, overlap-test result
FROZEN_DIR = LOCAL_RAW / "yahoo_frozen"      # snapshot of the Yahoo caches that end on 2026-11-12
FIXES_DIR = LOCAL_RAW / "frozen_fixes"       # corrected values of listed days of the frozen panel (hfd.frozenfix)
PROCESSED = Path(os.environ.get("HFD_PROCESSED", DATA / "processed"))
VINTAGES = DATA / "vintages"
RESULTS = ROOT / "results"
REPORTS = ROOT / "reports"
SAMPLES = ROOT / "samples"
LOCAL_SAMPLES = DATA / "samples_local"
LOGS = ROOT / "logs"

SRC = {
    "crsp_dir": SOURCES / "statarb" / "data" / "processed_crsp",
    "french_daily": SOURCES / "statarb" / "data" / "processed_crsp" / "factors_daily.parquet",
    "french3_zip": SOURCES / "statarb" / "data" / "raw" / "french" / "F-F_Research_Data_Factors_daily_CSV.zip",
    "ind49_daily": SOURCES / "quant-portfolio-manager" / "data" / "processed" / "ind49_vw_daily.csv",
    "ind12_daily": SOURCES / "quant-portfolio-manager" / "data" / "processed" / "ind12_vw_daily.csv",
    "gsw_zero": SOURCES / "fixed-income-rv-engine" / "data" / "processed" / "us_gsw_zero.parquet",
    "fred_dir": SOURCES / "contagion-lab" / "data" / "raw" / "fred",
    "contagion_returns": SOURCES / "contagion-lab" / "data" / "processed" / "returns.parquet",
    "free_dir": SOURCES / "statarb" / "data" / "processed",
    "yahoo_raw_dir": SOURCES / "statarb" / "data" / "raw" / "yahoo",   # the cache statarb's panel was built from
    "eia861m": SOURCES / "industrial-intelligence" / "data" / "processed" / "eia861m.parquet",
}
