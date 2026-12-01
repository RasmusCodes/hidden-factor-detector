"""Delete result files of one experiment (e.g. after a trial run): python scripts/clean_results.py e1 [pattern]"""
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1] / "results"
name = sys.argv[1]
pattern = sys.argv[2] if len(sys.argv) > 2 else "*"
for p in sorted((root / name).glob(pattern)):
    if p.is_file():
        p.unlink()
        print("removed", p.relative_to(root.parent))
