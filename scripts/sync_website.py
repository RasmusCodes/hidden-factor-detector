"""Copy web/ to the personal site's app folder with cache-busting ?v= stamps.

    python scripts/sync_website.py --site ../website

Writes <site>/apps/hidden-factor-detector/ (index.html, app.js, engine.js, charts.js, style.css,
data/bundle.js). The stamp is a hash of the files' contents, so browsers reload changed modules.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
FILES = ["index.html", "app.js", "engine.js", "charts.js", "style.css", "data/bundle.js"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=str(ROOT.parent / "website"))
    a = ap.parse_args()
    dst = Path(a.site) / "apps" / "hidden-factor-detector"
    h = hashlib.sha256()
    for f in FILES:
        h.update((WEB / f).read_bytes())
    stamp = h.hexdigest()[:10]
    (dst / "data").mkdir(parents=True, exist_ok=True)
    for f in FILES:
        text = (WEB / f).read_text(encoding="utf-8")
        if f in ("index.html", "app.js"):
            text = re.sub(r"\?v=[0-9A-Za-z]+", f"?v={stamp}", text)
        (dst / f).write_text(text, encoding="utf-8", newline="\n")
    print("synced to", dst, "stamp", stamp)


if __name__ == "__main__":
    main()
