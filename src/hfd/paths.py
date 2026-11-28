"""Where the data live. Source caches belong to sibling projects on this machine (read-only);
override the base folder with the HFD_SOURCES environment variable."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]                 # hidden-factor-detector/
SOURCES = Path(os.environ.get("HFD_SOURCES", ROOT.parent))  # RTS-HF/
DATA = ROOT / "data"
RAW = DATA / "raw"
PROCESSED = DATA / "processed"
RESULTS = ROOT / "results"
REPORTS = ROOT / "reports"
SAMPLES = ROOT / "samples"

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
    "eia861m": SOURCES / "industrial-intelligence" / "data" / "processed" / "eia861m.parquet",
}
