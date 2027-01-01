"""Refresh the data: download the public sources, rebuild data/processed, re-export the web bundle.

    python scripts/refresh_data.py              # download + build + checks + swap + web bundle
    python scripts/refresh_data.py --offline    # rebuild from the files already in data/raw/public
    python scripts/refresh_data.py --dry-run    # download + build into data/processed.new + checks only
    python scripts/refresh_data.py --no-export  # leave web/data/bundle.js and web/test/golden.json alone
    python scripts/refresh_data.py --no-fred    # skip FRED (it often times out from this machine)

Steps:
 1. Download every public source into data/raw/public (hfd.sources.fetch_all), including the two
    Wikipedia pages with the S&P 500 membership. A failed download keeps the previous copy;
    data/raw/public/fetch_log.json records each attempt and the last success.
    Electricity sales (hfd.eia_api, docs/eia_api_rule.md), handled first: while the EIA API match test
    has no result and a key is set (EIA_API_KEY), the run makes one attempt at it, sending each request
    once. A pass switches the series to EIA's API v2 in this run; a fail keeps the EIA-861M file for
    good; no result (refused, or a download or parse error) keeps the file, and the next run tries
    again. Each attempt is logged and recorded (data/raw/public/eia/api_match_attempts.json, the fetch
    log and the manifest). Once the test has passed and a key is set, the series comes from the API
    and the file is not downloaded. In every other case the file is downloaded as before (a failed
    download keeps the previous copy), and the log says why the API was not used.
 2. Alpaca (hfd.alpaca.refresh): only when both keys are set (APCA_API_KEY_ID, APCA_API_SECRET_KEY)
    and the overlap test of docs/alpaca_overlap_rule.md has passed for the configured feed
    (HFD_ALPACA_FEED: iex by default, sip with a full account), download the S&P 500 members, pending
    joiners, SPY, IWF and IWD from that feed since the last stored day, plus the last 10 days again,
    into data/raw/local/alpaca. Otherwise nothing is downloaded: those series stay at their last date
    and data/raw/local/alpaca/fetch_log.json and the manifest say why.
 3. The adjustment check (hfd.adjcheck, docs/alpaca_adjustment_check.md), under the same conditions:
    every stored Alpaca day after 2026-11-12 is checked against the dividends and spin-offs Alpaca
    lists; the flags go to data/raw/local/alpaca (local) and fetch_log.json. The build uses Alpaca days
    after 2026-11-12 only once a check has covered them, with the flagged days replaced or set missing.
    A failed check leaves the previous one in use.
 4. Build into data/processed.new (hfd.build.build).
 5. Check it against the current data/processed: no factor or output file lost, no end date moved
    backwards, no fewer industry rows. Revisions of past values are measured and recorded in the
    manifest, not refused (the French library revises history when it moves to a new CRSP vintage).
 6. Swap it in; the previous build is kept as data/processed.prev.
 7. Update the tracked sample samples/industries49_returns.csv (and the local 20-stock sample).
 8. Re-export the web bundle (scripts/export_web.py): web/data/bundle.js and web/test/golden.json.

Publishing is a separate step: the weekly task runs scripts/publish_web.py after a refresh that exited 0
(docs/web_publish_rule.md); a refresh run by hand publishes nothing. The published research results were
computed on the frozen vintage data/vintages/research-2026-11-28, which a refresh never touches.

Exit code 0 when the new build is in place (some downloads may have failed: see the summary), 1 when
the build, the checks or the export failed (the previous data/processed stays in place if the build or
the checks failed), 2 when another refresh holds the lock.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from datetime import date, datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hfd import adjcheck, eia_api                    # noqa: E402
from hfd import alpaca as AL                         # noqa: E402
from hfd import frozen, membership                   # noqa: E402
from hfd import sources as S                         # noqa: E402
from hfd.build import build, local_universe          # noqa: E402
from hfd.paths import ALPACA_DIR, DATA, LOCAL_SAMPLES, PUBLIC_RAW, SAMPLES  # noqa: E402

LIVE = DATA / "processed"
NEW = DATA / "processed.new"
PREV = DATA / "processed.prev"
LOCK = DATA / "refresh.lock"
# days after which a source's last observation looks stale (it usually updates faster than this);
# frozen and retired series are not flagged (their status says why they do not move)
STALE_DAYS = {"Ken French data library": 75, "Federal Reserve GSW zero curve": 21,
              "U.S. Treasury par yields (nominal and TIPS)": 7, "EIA WTI spot price": 16,
              "EIA-861M electricity sales": 120, "S&P 500 membership (Wikipedia)": 14,
              "SPY, IWF, IWD (Yahoo to 2026-11-12, then Alpaca)": 10,
              "S&P 500 stock panel (Yahoo to 2026-11-12, then Alpaca)": 10}


def say(msg: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def compare(old_dir: Path, new_dir: Path) -> tuple[list[str], list[str], dict]:
    """Errors (refuse the swap), warnings, and the size of revisions, new build vs current build."""
    errors, warnings, rev = [], [], {}
    om = json.loads((old_dir / "manifest.json").read_text(encoding="utf-8"))
    nm = json.loads((new_dir / "manifest.json").read_text(encoding="utf-8"))
    for f, o in om.get("outputs", {}).items():
        if not f.endswith(".parquet"):
            continue
        n = nm["outputs"].get(f)
        if n is None:
            errors.append(f"output {f} is missing from the new build")
            continue
        if n["end"] < o["end"]:
            errors.append(f"{f} now ends {n['end']}, before {o['end']}")
        if f == "industries49_daily.parquet" and n["rows"] < o["rows"]:
            errors.append(f"{f} has {n['rows']} rows, fewer than {o['rows']}")
    nc = nm.get("factor_coverage", {})
    for c, (_, e) in om.get("factor_coverage", {}).items():
        if c not in nc:
            errors.append(f"factor {c} is missing from the new build")
        elif nc[c][1] < e:
            errors.append(f"factor {c} now ends {nc[c][1]}, before {e}")
    # the GICS sector factors are built from today's members over their whole history, so a membership
    # change revises their past values: measured here like the French revisions
    for f in ("factors_daily.parquet", "industries49_daily.parquet", "gics_sectors_daily.parquet"):
        if not ((old_dir / f).exists() and (new_dir / f).exists()):
            continue
        a, b = pd.read_parquet(old_dir / f), pd.read_parquet(new_dir / f)
        a.index, b.index = pd.DatetimeIndex(a.index), pd.DatetimeIndex(b.index)
        common = a.index.intersection(b.index)
        cols = [c for c in a.columns if c in b.columns]
        A, B = a.loc[common, cols], b.loc[common, cols]
        d = (A - B).abs()
        flips = (A.isna() ^ B.isna()).sum()
        rev[f] = {"max_abs_diff": {c: round(float(d[c].max()), 8) if d[c].notna().any() else 0.0 for c in cols},
                  "days_changed": {c: int((d[c] > 1e-9).sum()) for c in cols},
                  "days_missing_in_one_build": {c: int(flips[c]) for c in cols if flips[c]}}
    big = {c: v for c, v in rev.get("factors_daily.parquet", {}).get("max_abs_diff", {}).items() if v > 0.01}
    if big:
        warnings.append(f"past factor values revised by more than 1 percentage point on some day: {big}")
    big = {c: v for c, v in rev.get("gics_sectors_daily.parquet", {}).get("max_abs_diff", {}).items() if v > 0.01}
    if big:
        warnings.append(f"past sector-factor values revised by more than 1 percentage point on some day "
                        f"(membership change): {big}")
    return errors, warnings, rev


def swap() -> None:
    if PREV.exists():
        shutil.rmtree(PREV)
    for attempt in range(3):
        try:
            if LIVE.exists():
                LIVE.rename(PREV)
            NEW.rename(LIVE)
            return
        except OSError as exc:                         # a file held open by a running dashboard, say
            say(f"rename failed ({exc}); retrying")
            time.sleep(5)
    # last resort: copy the files over (keeps a copy of the old build first)
    if LIVE.exists() and not PREV.exists():
        shutil.copytree(LIVE, PREV)
    LIVE.mkdir(exist_ok=True)
    for p in NEW.rglob("*"):
        if p.is_file():
            q = LIVE / p.relative_to(NEW)
            q.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, q)
    shutil.rmtree(NEW)


def install_samples() -> list[str]:
    done = []
    for sub, dest in (("_samples", SAMPLES), ("_samples_local", LOCAL_SAMPLES)):
        folder = LIVE / sub
        if not folder.exists():
            continue
        dest.mkdir(parents=True, exist_ok=True)
        for p in folder.glob("*.csv"):
            shutil.copy2(p, dest / p.name)
            done.append(str((dest / p.name).relative_to(ROOT)))
        shutil.rmtree(folder)
    return done


def summary(man: dict) -> list[str]:
    lines, today = [], date.today()
    for row in man["series_end"]:
        end = row["end"]
        age = (today - date.fromisoformat(end)).days if end else None
        lim = STALE_DAYS.get(row["source"]) if row.get("refreshable", True) else None
        flag = "  <- older than usual" if (lim and age is not None and age > lim) else ""
        lines.append(f"  {row['source']}: data to {end} ({age} days ago); {row['status']}{flag}")
    return lines


def alpaca_step() -> dict:
    """Step 2: the Alpaca download for the local panels. Skipped, with the reason logged, without keys
    or before the overlap test has passed; a failure keeps the stored data."""
    meta = frozen.ensure(log=say)
    yahoo, sec = set(), None
    if meta is not None:
        tr, sec, _ = frozen.load()
        yahoo = set(tr.columns[tr.notna().any()])
    today = pd.Timestamp(datetime.now(AL.ET).date())
    try:
        m = membership.load(PUBLIC_RAW / "wikipedia", today)
        members, pending = list(m["members"].index), [p["added"] for p in m["pending"] if p.get("added")]
    except (FileNotFoundError, ValueError) as exc:
        say(f"  membership: {exc}; using the members of 2026-11-12")
        members = list(sec.loc[sec["is_current_member"] == True, "sid"]) if sec is not None else []  # noqa: E712
        pending = []
    return AL.refresh(ALPACA_DIR, local_universe(members, pending), yahoo, log=say)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--offline", action="store_true", help="no downloads; rebuild from data/raw/public")
    ap.add_argument("--dry-run", action="store_true", help="build and check only (no swap, no export)")
    ap.add_argument("--no-export", action="store_true", help="do not re-export the web bundle")
    ap.add_argument("--no-fred", action="store_true", help="skip the FRED downloads")
    ap.add_argument("--force", action="store_true", help="swap in the new build even if a check fails")
    a = ap.parse_args()
    if os.environ.get("HFD_PROCESSED"):
        say("note: HFD_PROCESSED is set; the refresh still writes data/processed")
    DATA.mkdir(parents=True, exist_ok=True)
    if LOCK.exists() and time.time() - LOCK.stat().st_mtime < 3 * 3600:
        say(f"another refresh holds {LOCK} ({LOCK.read_text(encoding='utf-8').strip()}); exiting")
        return 2
    LOCK.write_text(f"pid {os.getpid()} since {datetime.now().isoformat(timespec='seconds')}", encoding="utf-8")
    try:
        say(f"refresh started ({'offline' if a.offline else 'downloading'}; root {ROOT})")
        if not a.offline:
            # electricity sales first: the week's attempt at the EIA API match test decides whether the
            # EIA-861M file is downloaded in this run (docs/eia_api_rule.md, "Weekly retry")
            eia_skip_file, eia_entries = eia_api.refresh_step(PUBLIC_RAW, log=say)
            entries = S.fetch_all(PUBLIC_RAW, fred=not a.no_fred, log=say, eia_861m=not eia_skip_file)
            entries.update(eia_entries)
            S.write_fetch_log(PUBLIC_RAW, entries)
            failed = sorted(k for k, e in entries.items() if e["status"] == "failed")
            upd = sorted(k for k, e in entries.items() if e["status"] == "updated")
            say(f"downloads: {len(entries)} attempted, {len(upd)} updated, {len(failed)} failed"
                + (f" ({', '.join(failed)}; previous copies kept)" if failed else ""))
            try:
                alpaca_step()
            except Exception as exc:                   # the build goes on with the stored data
                say(f"alpaca step failed ({type(exc).__name__}: {str(exc)[:200]}); stored Alpaca data unchanged")
            try:                                       # step 3: the adjustment check of the stored Alpaca days
                adjcheck.refresh(ALPACA_DIR, log=say)
            except Exception as exc:                   # the build keeps using the previous check
                say(f"adjustment check failed ({type(exc).__name__}: {str(exc)[:200]}); the previous check stays in use")
        if NEW.exists():
            shutil.rmtree(NEW)
        say("building into data/processed.new")
        try:
            man = build(NEW, samples=NEW / "_samples", local_samples=NEW / "_samples_local", log=say)
        except Exception as exc:
            say(f"BUILD FAILED: {exc!r}; data/processed is unchanged")
            traceback.print_exc()
            return 1
        if (LIVE / "manifest.json").exists():
            errors, warnings, rev = compare(LIVE, NEW)
            man["checks"]["revision_vs_previous"] = rev
            man["checks"]["previous_build_utc"] = json.loads((LIVE / "manifest.json").read_text(encoding="utf-8")).get("built_utc")
            (NEW / "manifest.json").write_text(json.dumps(man, indent=2, default=str), encoding="utf-8")
            for w in warnings:
                say("warning: " + w)
            if errors:
                for e in errors:
                    say("CHECK FAILED: " + e)
                if not a.force:
                    say("the new build stays in data/processed.new; data/processed is unchanged (use --force to swap anyway)")
                    return 1
        for line in summary(man):
            say(line)
        if a.dry_run:
            say("dry run: data/processed.new built and checked; nothing swapped or exported")
            return 0
        swap()
        for p in install_samples():
            say(f"updated {p}")
        say("data/processed updated (previous build in data/processed.prev)")
        if not a.no_export:
            env = {k: v for k, v in os.environ.items() if k != "HFD_PROCESSED"}
            r = subprocess.run([sys.executable, "-u", str(ROOT / "scripts" / "export_web.py")], cwd=ROOT, env=env)
            if r.returncode != 0:
                say(f"WEB EXPORT FAILED (exit {r.returncode}); data/processed is updated, the web bundle is not")
                return 1
            say("web bundle re-exported (web/data/bundle.js, web/test/golden.json); publishing is a separate step")
        say("refresh done")
        return 0
    finally:
        LOCK.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
