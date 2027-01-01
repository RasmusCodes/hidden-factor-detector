"""Publish the refreshed web bundle to GitHub and the site, under docs/web_publish_rule.md (web-publish-v1).

    python scripts/publish_web.py              # the checks, then the repository and the site
    python scripts/publish_web.py --dry-run    # the checks and the site plan only: nothing pushed or restored

The weekly task runs it after the refresh has exited 0 (scripts/run_refresh.ps1). It acts only when web/
differs from HEAD, and only in web/data/bundle.js (plus web/test/golden.json when the data moved).

Before anything goes out, every check must pass:
  - the allowlist of public-source series;
  - no configured key in what is sent;
  - the commit, built without moving the branch;
  - the leak scan of that commit (this machine's personal patterns come from the git-ignored
    leak_patterns.txt);
  - the JavaScript parity check on the web files at that commit;
  - the site plan on the live tree.

Then it pushes the commit (fast-forward only), updates the site with the stamp-only method, waits for the
Pages build and compares the live bytes with what was sent. A failed check restores the data files to HEAD.

Exit codes:
  0  published, or nothing to publish (or a dry run that passed);
  1  stopped before anything was published;
  2  another refresh or publish holds the lock;
  3  the repository was updated but the site was not;
  4  both were updated but the live check failed.
The record of each run: data/web_publish_attempts.json, data/processed/manifest.json (web_publish) and
the log.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hfd import webpublish as W   # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="checks and site plan only; nothing pushed or restored")
    a = ap.parse_args()
    rec = W.publish(W.Context.default(ROOT), dry_run=a.dry_run)
    return int(rec["exit"])


if __name__ == "__main__":
    sys.exit(main())
