"""One-off repair of results/e1/bfa.csv written before Checkpoint handled new columns: the four
stock rows carry an extra trailing value (N_universe) that the header did not name."""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hfd.research import read_checkpoint  # noqa: E402

p = Path(__file__).resolve().parents[1] / "results" / "e1" / "bfa.csv"
rows = read_checkpoint(p)
with open(p, newline="") as f:
    header = next(csv.reader(f))
for r in rows:
    r["N_universe"] = r.pop("extra_1", "")
with open(p, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=header + ["N_universe"])
    w.writeheader()
    w.writerows(rows)
print(len(rows), "rows rewritten with", len(header) + 1, "columns")
