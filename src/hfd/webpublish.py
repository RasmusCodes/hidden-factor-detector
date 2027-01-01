"""Weekly publish of the refreshed web bundle, under docs/web_publish_rule.md (rule web-publish-v1).

The weekly task (scripts/run_refresh.ps1) runs scripts/publish_web.py once the refresh has exited 0, and that
calls publish(). It acts only when web/ differs from HEAD, and only when the change is confined to the data
files: web/data/bundle.js, plus web/test/golden.json when the data moved. It checks, before anything goes out:

  1. the lock (data/refresh.lock, the refresh's own);
  2. that nothing else changed under web/;
  3. that HEAD is origin/main, after a fetch;
  4. the bundle against an allowlist of public-source series, and its unchanged parts against the bundle at
     HEAD;
  5. that no configured key (EIA, Alpaca) appears in what is sent;
  6. the commit, built on a temporary index without moving the branch;
  7. the leak scan of that commit;
  8. the JavaScript engine against golden.json on the web files at that commit (headless Edge or Chrome,
     or Node);
  9. the site plan on the live tree: a stamp-only update of the app's data file, index.html and app.js, and
     of the iframe stamp in the page and its feed item.

Then it pushes the commit (fast-forward only) and updates the site: blobs, a tree on base_tree, a commit, and
a ref update with force=false, retried when the head moves. It waits for the Pages build, compares the live
bytes with what was sent, and copies the new app files into the local website/ folder. A failure before the
push restores the data files to HEAD.

Every run that holds the lock leaves a record in data/web_publish_attempts.json, the manifest and the log. No
key, token or matched text is written anywhere. git, the GitHub API, the web and the JavaScript run all go
through a Context, so the tests run offline with fakes.
"""
from __future__ import annotations

import base64
import functools
import hashlib
import html
import http.server
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from hfd.paths import ROOT

RULE_ID = "web-publish-v1"
BUNDLE = "web/data/bundle.js"
GOLDEN = "web/test/golden.json"
DATA_FILES = (BUNDLE, GOLDEN)              # the only files this step ever commits
PATTERNS_FILE = "leak_patterns.txt"        # git-ignored: this machine's personal leak-scan patterns
LEDGER = "data/web_publish_attempts.json"  # git-ignored: one record per run
RECORDS = "data/web_publish"               # git-ignored: <build date>/plan.json, pushed.json, out/
LOCK = "data/refresh.lock"
LOCK_HOURS = 3                             # as the refresh: an older lock file is stale

NOREPLY_NAME = "RasmusCodes"
NOREPLY_EMAIL = "95073323+RasmusCodes@users.noreply.github.com"
NOREPLY = {"name": NOREPLY_NAME, "email": NOREPLY_EMAIL}

# the site: a stamp-only update of the live page, the method of the manual publishes
SITE_REPO = "RasmusCodes/rasmuscodes.github.io"
SITE_URL = "https://rasmuscodes.github.io/"
APP = "apps/hidden-factor-detector/"
PAGE = "projects/hidden-factor-detector/index.html"
FEED = "feed.xml"
MD = "content/projects/hidden-factor-detector.md"
APP_FILES = ["index.html", "app.js", "engine.js", "charts.js", "style.css", "data/bundle.js"]  # sync_website.py
STAMPED = ("index.html", "app.js")
CODE_FILES = ("engine.js", "charts.js", "style.css")
PARITY_FILES = ["test/parity.html", "test/parity.mjs", "test/parity_core.mjs", "test/golden.json"]
STAMP_RX = re.compile(r"\?v=[0-9A-Za-z]+")
IFRAME = b"apps/hidden-factor-detector/index.html?embed=1&"   # the iframe URL ("&" or "&amp;" follows)
LISTINGS = ["index.html", "projects/index.html", "archive/index.html", "search.json", "sitemap.xml"]
WORDS = ["alpaca", "crsp", "wrds", "yahoo", "iex"]            # counts in what is sent must not grow
EMAIL = re.compile(rb"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+")
PHONE = re.compile(rb"\(?\b\d{3}\)?[-. ]\d{3}[-. ]\d{4}\b")
FIND_LIMIT = 100                           # versions of web/ searched for the one the site serves

# ---------------------------------------------------------------------------------------------
# the allowlist (docs/web_publish_rule.md, check 4)
# ---------------------------------------------------------------------------------------------

PREFIX, SUFFIX = b"export const BUNDLE = ", b";\n"
TOP_FIELDS = ["meta", "dates", "assets", "groups", "returns", "factors", "electricity", "holdings", "episodes",
              "research"]
META_FIELDS = ["start", "end", "T", "N", "built", "units", "sources", "factorInfo", "localOnly", "defaultFactors",
               "proxyBar"]
SOURCE_FIELDS = ["name", "short", "feeds", "url", "end", "checked", "status"]
FACTOR_FIELDS = ["names", "labels", "values", "rf"]
ELEC_FIELDS = ["months", "end", "yoy", "news", "minDays", "hacLags"]
EPISODE_FIELDS = ["name", "start", "end", "days", "moves"]
# name: (short name, what it feeds, public page); the same five as scripts/export_web.py PUBLIC_SOURCES
SOURCES = {
    "Ken French data library": (
        "Ken French", "49 industries; MKT, SMB, HML, RMW, CMA, MOM, GROWTH_BM, ENERGY_EQ, SEMIS_EQ; risk-free rate",
        "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html"),
    "Federal Reserve GSW zero curve": (
        "Fed GSW curve", "RATES", "https://www.federalreserve.gov/data/nominal-yield-curve.htm"),
    "U.S. Treasury par yields (nominal and TIPS)": (
        "Treasury yields", "INFL_TSY",
        "https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics"),
    "EIA WTI spot price": ("EIA WTI", "OIL_EIA", "https://www.eia.gov/dnav/pet/hist/RWTCD.htm"),
    "EIA-861M electricity sales": (
        "EIA-861M", "electricity demand (monthly)", "https://www.eia.gov/electricity/data/eia861m/"),
}
FACTORS = ["MKT", "SMB", "HML", "RMW", "CMA", "MOM", "GROWTH_BM", "RATES", "INFL_TSY", "OIL_EIA", "ENERGY_EQ",
           "SEMIS_EQ"]
ASSETS = ["Agric", "Food", "Soda", "Beer", "Smoke", "Toys", "Fun", "Books", "Hshld", "Clths", "Hlth", "MedEq",
          "Drugs", "Chems", "Rubbr", "Txtls", "BldMt", "Cnstr", "Steel", "FabPr", "Mach", "ElcEq", "Autos", "Aero",
          "Ships", "Guns", "Gold", "Mines", "Coal", "Oil", "Util", "Telcm", "PerSv", "BusSv", "Hardw", "Softw",
          "Chips", "LabEq", "Paper", "Boxes", "Trans", "Whlsl", "Rtail", "Meals", "Banks", "Insur", "RlEst", "Fin",
          "Other"]
# parts that must equal the bundle at HEAD: a change to them needs a manual publish
FROZEN = [("meta", "factorInfo"), ("meta", "localOnly"), ("meta", "defaultFactors"), ("meta", "proxyBar"),
          ("meta", "units"), ("groups",), ("holdings",), ("research",), ("factors", "labels"),
          ("electricity", "minDays"), ("electricity", "hacLags")]
BANNED = ["alpaca", "crsp", "wrds", "yahoo", "iex", "compustat", "bloomberg", "refinitiv", "factset", "ibkr"]
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
MONTH = re.compile(r"\d{4}-\d{2}")
_MISSING = object()

# the leak scan's generic patterns; this machine's personal ones come from PATTERNS_FILE
LEAK_PATTERNS = {
    "drive path": re.compile(r"(?i)\b[a-z]:[\\/]"),
    "user folder": re.compile(r"(?i)\busers[\\/]+[\w.-]+"),
    "local folder": re.compile(r"(?i)(?:desktop|documents|downloads|onedrive)[\\/]|appdata"),
    "e-mail address": re.compile(r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+"),
    "key id": re.compile(r"\b(?:PK|AK|CK)[A-Z0-9]{16,24}\b"),
    "key-like string": re.compile(
        r"\b(?=[A-Za-z0-9]*[a-z])(?=[A-Za-z0-9]*[A-Z])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{30,60}\b"),
    "key assignment": re.compile(
        r"(?i)(?:APCA_API_(?:KEY_ID|SECRET_KEY)|EIA_API_KEY|api[_-]?key|secret|token)\s*[=:]\s*['\"]?[A-Za-z0-9/+]{12,}"),
    "trailer": re.compile(r"(?i)co-authored-by|generated with"),
}

PARITY_RX = re.compile(r"(\d+) of (\d+) checks match")
BROWSER_FLAGS = ["--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                 "--disable-extensions", "--disable-background-networking", "--disable-component-update",
                 "--disable-sync", "--virtual-time-budget=60000", "--dump-dom"]


class Stopped(Exception):
    """A check failed: nothing is published."""


class GitError(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------------------------

_CREDENTIALS = re.compile(r"(?i)(https?://)[^/\s@]+@")


def plain(text, secrets=(), limit: int = 300) -> str:
    """text for a log or a record: one line, without URL credentials or configured keys, at most `limit`."""
    t = text.decode("utf-8", "replace") if isinstance(text, bytes) else str(text)
    t = _CREDENTIALS.sub(r"\1", t)
    for s in secrets or ():
        if s:
            t = t.replace(s, "[redacted]")
    return re.sub(r"\s+", " ", t).strip()[:limit]


def blob_sha(data: bytes) -> str:
    """git's object id of a blob with these bytes."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def say(msg: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} publish: {msg}", flush=True)


def http_get(url: str, timeout: float = 30) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as r:   # noqa: S310 (a fixed https site)
        return r.read()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


_FULL_ID = re.compile(r"[0-9a-f]{40}")


class Git:
    """git in one repository, bytes in and out. Files read at a full commit id are cached (they cannot change)."""

    def __init__(self, repo):
        self.repo = Path(repo)
        self._cache: dict = {}

    def run(self, *args, input: bytes | None = None, env: dict | None = None, check: bool = True):
        r = subprocess.run(["git", "-C", str(self.repo), *args], input=input, capture_output=True, env=env)
        if check and r.returncode:
            raise GitError(f"git {args[0]} failed (exit {r.returncode}): {plain(r.stderr)}")
        return r

    def out(self, *args, **kw) -> str:
        return self.run(*args, **kw).stdout.decode("utf-8", "replace").strip()

    def blobs(self, rev: str, paths) -> dict:
        """Several files at one revision, read by one `git cat-file --batch`."""
        paths = list(paths)
        got = {p: self._cache[(rev, p)] for p in paths if (rev, p) in self._cache}
        todo = [p for p in paths if p not in got]
        if todo:
            out = self.run("cat-file", "--batch", input="".join(f"{rev}:{p}\n" for p in todo).encode("utf-8")).stdout
            pos = 0
            for p in todo:
                nl = out.index(b"\n", pos)
                head = out[pos:nl].split()
                if len(head) != 3 or head[1] != b"blob":
                    raise GitError(f"{rev[:10]}:{p} is not a file in the repository")
                size, start = int(head[2]), nl + 1
                got[p] = out[start:start + size]
                pos = start + size + 1
                if _FULL_ID.fullmatch(rev):
                    self._cache[(rev, p)] = got[p]
        return {p: got[p] for p in paths}

    def blob(self, rev: str, path: str) -> bytes:
        return self.blobs(rev, [path])[path]


class GitHub:
    """`gh api` on one repository, with the GitHub CLI's own login (no token is read or stored here)."""

    def __init__(self, repo: str = SITE_REPO, exe: str | None = None, sleep=time.sleep):
        self.repo, self.exe, self.sleep = repo, exe or shutil.which("gh") or "gh", sleep

    def api(self, path: str, method: str = "GET", payload=None, tries: int = 4):
        cmd = [self.exe, "api", "-X", method, f"repos/{self.repo}/{path}"]
        if payload is not None:
            cmd += ["--input", "-"]
        for attempt in range(tries):
            r = subprocess.run(cmd, input=json.dumps(payload) if payload is not None else None, capture_output=True,
                               text=True, encoding="utf-8", errors="replace")
            if r.returncode == 0:
                return json.loads(r.stdout) if r.stdout.strip() else {}
            transient = any(s in r.stderr for s in ("malformed", "502", "500", "503")) or "timeout" in r.stderr.lower()
            if not transient or attempt == tries - 1:
                raise RuntimeError(f"gh api {method} {path} failed: {plain(r.stderr, limit=200)}")
            self.sleep(2 + attempt * 3)


def configured_secrets(log=say) -> list[str]:
    """The keys set on this machine (EIA_API_KEY, the Alpaca pair), read now the way the refresh reads them,
    so the checks can make sure none of them is sent. Never logged or stored."""
    from hfd import alpaca as AL        # imported here: they pull in pandas
    from hfd import eia_api
    out = []
    for name, load in (("EIA", lambda: [eia_api.load_key()]), ("Alpaca", lambda: list(AL.load_keys() or ()))):
        try:
            out += [k for k in load() if k]
        except Exception as exc:        # noqa: BLE001 - an unreadable setting only means one check less
            log(f"note: the {name} key setting could not be read ({type(exc).__name__}); the generic key patterns still apply")
    return [k for k in out if len(k) >= 8]


# ---------------------------------------------------------------------------------------------
# checks 2-5: what changed, the repository, the allowlist, keys
# ---------------------------------------------------------------------------------------------

def web_changes(git) -> list[str]:
    """Paths under web/ that differ from HEAD: modified, added, deleted or untracked."""
    raw = git.run("status", "--porcelain=v1", "-z", "--untracked-files=all", "--", "web").stdout
    parts, out, i = raw.split(b"\0"), [], 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        out.append(entry[3:].decode("utf-8", "replace"))
        if entry[:1] in (b"R", b"C"):       # the source path of a rename or copy follows
            i += 1
    return sorted(set(out))


def check_repo_state(git) -> str:
    """HEAD, once the checkout is on main and HEAD equals origin/main after a fetch (else Stopped)."""
    ref = git.run("symbolic-ref", "-q", "HEAD", check=False).stdout.decode("utf-8", "replace").strip()
    if ref != "refs/heads/main":
        raise Stopped(f"the checkout is on {ref or 'a detached HEAD'}, not main")
    r = git.run("fetch", "--quiet", "origin", "main", check=False)
    if r.returncode:
        raise Stopped(f"git fetch failed: {plain(r.stderr)}")
    head, origin = git.out("rev-parse", "HEAD"), git.out("rev-parse", "refs/remotes/origin/main")
    if head != origin:
        ahead = git.out("rev-list", "--count", f"{origin}..{head}")
        behind = git.out("rev-list", "--count", f"{head}..{origin}")
        raise Stopped(f"HEAD is not origin/main: {ahead} local commit(s) not on GitHub (someone's unpublished "
                      f"work is never pushed by this step), {behind} on GitHub not here")
    return head


def _no_constant(name):
    raise ValueError(f"{name} is not allowed")


def parse_bundle(data: bytes) -> dict:
    if not (data.startswith(PREFIX) and data.endswith(SUFFIX)):
        raise Stopped("the bundle is not in the export format (export const BUNDLE = {...};)")
    try:
        return json.loads(data[len(PREFIX):-len(SUFFIX)].decode("utf-8"), parse_constant=_no_constant)
    except (ValueError, UnicodeDecodeError) as exc:
        raise Stopped(f"the bundle is not valid JSON ({plain(exc, limit=120)})") from None


def _get(d, path):
    for k in path:
        if not isinstance(d, dict) or k not in d:
            return _MISSING
        d = d[k]
    return d


def _strings(x, skip=frozenset(), path=()):
    """Every key and string value, except under the paths in `skip` (lists do not extend the path)."""
    if path in skip:
        return
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for k, v in x.items():
            yield str(k)
            yield from _strings(v, skip, path + (k,))
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v, skip, path)


def _ints(v, n: int, empty_ok: bool = False) -> bool:
    return (isinstance(v, list) and len(v) == n
            and all(type(x) is int or (empty_ok and x is None) for x in v))


def _increasing(xs, rx) -> bool:
    return (isinstance(xs, list) and bool(xs) and all(isinstance(x, str) and rx.fullmatch(x) for x in xs)
            and all(a < b for a, b in zip(xs, xs[1:])))


def _episode_keys(es):
    if not isinstance(es, list) or not all(isinstance(e, dict) for e in es):
        return None
    return [(e.get("name"), e.get("start"), e.get("end")) for e in es]


def check_bundle(new: dict, old: dict, new_raw: bytes = b"", old_raw: bytes = b"") -> list[str]:
    """Problems with the new bundle (empty: it passes). `old` is the bundle at HEAD, the last one published."""
    if not isinstance(new, dict) or not isinstance(old, dict):
        return ["the bundle is not a JSON object"]
    p = []
    if sorted(new) != sorted(TOP_FIELDS):
        p.append(f"top-level fields {sorted(new)} are not the allowed ones")
    meta = new.get("meta") if isinstance(new.get("meta"), dict) else {}
    if sorted(meta) != sorted(META_FIELDS):
        p.append(f"meta fields {sorted(meta)} are not the allowed ones")
    # sources: the five public groups with their fixed names, descriptions and pages
    src = meta.get("sources") if isinstance(meta.get("sources"), list) else []
    if [s.get("name") if isinstance(s, dict) else None for s in src] != list(SOURCES):
        p.append("the sources are not the five allowed public source groups")
    for s in src:
        if not isinstance(s, dict) or sorted(s) != sorted(SOURCE_FIELDS):
            p.append("a source entry has fields other than the allowed ones")
            continue
        if s["name"] in SOURCES and (s["short"], s["feeds"], s["url"]) != SOURCES[s["name"]]:
            p.append(f"source {s['name']}: short name, description or page differs from the allowlist")
        for k in ("end", "checked"):
            v = s[k]
            if v is not None and not (isinstance(v, str) and (DATE.fullmatch(v) or MONTH.fullmatch(v))):
                p.append(f"source {s['name']}: {k} is not a date")
        if not isinstance(s["status"], str) or len(s["status"]) > 160:
            p.append(f"source {s['name']}: the status is not a short text")
    # series: dates, the 49 industries, the 12 public factors, RF, electricity
    dates = new.get("dates")
    T = len(dates) if isinstance(dates, list) else 0
    if not _increasing(dates, DATE):
        p.append("dates are not increasing ISO dates")
    elif (meta.get("start"), meta.get("end"), meta.get("T")) != (dates[0], dates[-1], T):
        p.append("meta start, end or T does not match the dates")
    if meta.get("start") != _get(old, ("meta", "start")):
        p.append("the start date differs from the published bundle")
    if not (isinstance(meta.get("built"), str) and DATE.fullmatch(meta["built"])):
        p.append("meta.built is not a date")
    if new.get("assets") != ASSETS or meta.get("N") != len(ASSETS):
        p.append("the assets are not the 49 Ken French industries")
    rets = new.get("returns")
    if not (isinstance(rets, list) and len(rets) == T and all(_ints(r, len(ASSETS)) for r in rets)):
        p.append("returns are not one row of 49 integers per date")
    fac = new.get("factors") if isinstance(new.get("factors"), dict) else {}
    if sorted(fac) != sorted(FACTOR_FIELDS):
        p.append("factor fields are not the allowed ones")
    if fac.get("names") != FACTORS:
        p.append(f"factors {fac.get('names')} are not the 12 public factors")
    vals = fac.get("values")
    if not (isinstance(vals, list) and len(vals) == T and all(_ints(r, len(FACTORS)) for r in vals)):
        p.append("factor values are not one row of 12 integers per date")
    if not _ints(fac.get("rf"), T):
        p.append("the risk-free rate is not one integer per date")
    el = new.get("electricity") if isinstance(new.get("electricity"), dict) else {}
    if sorted(el) != sorted(ELEC_FIELDS):
        p.append("electricity fields are not the allowed ones")
    months = el.get("months")
    if not _increasing(months, MONTH):
        p.append("electricity months are not increasing months")
    else:
        for k in ("yoy", "news"):
            if not _ints(el.get(k), len(months), empty_ok=True):
                p.append(f"electricity {k} is not one integer (or empty) per month")
        if el.get("end") not in months:
            p.append("electricity end is not one of its months")
    # episodes: the same list; the moves of public factors only (they may be revised with the data)
    eps = new.get("episodes")
    keys = _episode_keys(eps)
    if keys is None or keys != _episode_keys(old.get("episodes")):
        p.append("the episode list differs from the published bundle")
    else:
        for e in eps:
            moves = e.get("moves")
            if (sorted(e) != sorted(EPISODE_FIELDS) or type(e["days"]) is not int or not isinstance(moves, dict)
                    or not set(moves) <= set(FACTORS)
                    or not all(v is None or (isinstance(v, (int, float)) and not isinstance(v, bool))
                               for v in moves.values())):
                p.append(f"episode {e.get('name')}: fields or moves are not the allowed ones")
    # the parts that must not change without a manual publish
    for path in FROZEN:
        if _get(new, path) != _get(old, path):
            p.append(f"{'.'.join(path)} differs from the published bundle (that needs a manual publish)")
    # no licensed or local source named outside those parts; no word count grows in the whole file
    rest = " ".join(_strings(new, frozenset(FROZEN))).lower()
    for w in BANNED:
        if w in rest:
            p.append(f"'{w}' appears outside the unchanged parts")
    lo_new, lo_old = new_raw.lower(), old_raw.lower()
    for w in WORDS:
        a, b = lo_new.count(w.encode()), lo_old.count(w.encode())
        if a > b:
            p.append(f"'{w}' appears {a} times, {b} times in the published bundle")
    return p


def check_golden(new_raw: bytes, old_raw: bytes) -> list[str]:
    try:
        new, old = json.loads(new_raw.decode("utf-8")), json.loads(old_raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        return [f"golden.json is not valid JSON ({plain(exc, limit=120)})"]
    if not isinstance(new, dict) or not isinstance(old, dict) or sorted(new) != sorted(old):
        return ["golden.json's fields differ from the published file"]
    return []


# ---------------------------------------------------------------------------------------------
# checks 6-7: the commit and the leak scan
# ---------------------------------------------------------------------------------------------

def commit_message(bundle: dict, golden: bool) -> str:
    meta = bundle["meta"]
    lines = [f"Web bundle: weekly data refresh of {meta['built']}", "", "Public sources, data to:"]
    lines += [f"- {s['short']} {s['end']}" for s in meta["sources"]]
    lines.append("")
    if golden:
        lines.append("web/test/golden.json: the parity reference values for the new data.")
    lines.append("Published by the weekly task (scripts/publish_web.py, docs/web_publish_rule.md).")
    return "\n".join(lines) + "\n"


def site_message(built: str) -> str:
    return f"Hidden factor detector: terminal data from the weekly refresh of {built}"


def make_commit(git, head: str, new_bytes: dict, message: str) -> str:
    """A commit on top of `head` that changes exactly these files, built on a temporary index: the branch, the
    index and the working tree are not touched. Checked before it is returned."""
    blobs = {}
    for path, data in new_bytes.items():
        sha = git.out("hash-object", "-w", "--", path)
        if sha != blob_sha(data):
            raise Stopped(f"{path}: git would store other bytes than the exported file (line endings?)")
        blobs[path] = sha
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}
        git.run("read-tree", head, env=env)
        for path, sha in sorted(blobs.items()):
            mode = git.out("ls-tree", head, "--", path).split()[0]
            git.run("update-index", "--cacheinfo", f"{mode},{sha},{path}", env=env)
        tree = git.out("write-tree", env=env)
    names = sorted(git.out("diff-tree", "-r", "--name-only", head, tree).splitlines())
    if names != sorted(new_bytes):
        raise Stopped(f"the commit's tree changes {names}, expected {sorted(new_bytes)}")
    ident = {"GIT_AUTHOR_NAME": NOREPLY_NAME, "GIT_AUTHOR_EMAIL": NOREPLY_EMAIL,
             "GIT_COMMITTER_NAME": NOREPLY_NAME, "GIT_COMMITTER_EMAIL": NOREPLY_EMAIL}
    commit = git.out("commit-tree", tree, "-p", head, input=message.encode("utf-8"), env={**os.environ, **ident})
    problems = check_commit(git, commit, head, tree, message)
    if problems:
        raise Stopped("the commit is not as planned: " + "; ".join(problems))
    return commit


def check_commit(git, commit: str, head: str, tree: str, message: str) -> list[str]:
    raw = git.run("cat-file", "commit", commit).stdout.decode("utf-8", "replace")
    header, _, body = raw.partition("\n\n")
    fields = [line.split(" ", 1) for line in header.splitlines() if " " in line and not line.startswith(" ")]
    want = f"{NOREPLY_NAME} <{NOREPLY_EMAIL}>"
    who = {k: v.rsplit(" ", 2)[0] for k, v in fields if k in ("author", "committer")}
    p = []
    if [v for k, v in fields if k == "tree"] != [tree]:
        p.append("tree")
    if [v for k, v in fields if k == "parent"] != [head]:
        p.append("parent")
    if who.get("author") != want or who.get("committer") != want:
        p.append("author or committer is not the noreply identity")
    if body != message:
        p.append("message")
    if re.search(r"(?im)^[a-z-]+-by:", body):
        p.append("a trailer")
    return p


def load_patterns(path: Path) -> list:
    """This machine's personal leak-scan patterns: one regular expression per line, '#' starts a comment."""
    path = Path(path)
    if not path.exists():
        raise Stopped(f"{path.name} is missing: the leak scan's personal patterns are not set up "
                      "(docs/web_publish_rule.md, check 7)")
    pats = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        try:
            pats.append((f"personal pattern {len(pats) + 1}", re.compile(s)))
        except re.error as exc:
            raise Stopped(f"{path.name} line {i} is not a valid pattern ({exc.msg})") from None
    if not pats:
        raise Stopped(f"{path.name} holds no patterns: the leak scan is not set up")
    return pats


_DIFF_HEADERS = ("diff --git", "index ", "--- ", "new file mode", "deleted file mode", "old mode", "new mode",
                 "similarity index", "rename from", "rename to", "Binary files")


def leak_scan(git, base: str, tip: str, personal=(), secrets=()) -> list[str]:
    """The manual publishes' leak scan on base..tip: each commit's message, author, committer and added lines.
    Returns the hits as 'pattern in place (n times, commit c)', never the matched text."""
    text = git.run("log", "--format=COMMIT %H%nAUTHOR %an <%ae>%nCOMMITTER %cn <%ce>%n%B", "-p", "--no-color",
                   "--no-ext-diff", "--no-textconv", f"{base}..{tip}").stdout.decode("utf-8", "replace")
    patterns = list(LEAK_PATTERNS.items()) + list(personal)
    counts: dict = {}
    cur, path = None, None
    for line in text.split("\n"):
        if line.startswith("COMMIT "):
            cur, path = line[7:17], None
            continue
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else line[4:]
            continue
        if path is None:
            if line.startswith(_DIFF_HEADERS):
                continue
            where = "the message or identity"
        elif line.startswith("+"):
            where = path
        else:
            continue
        for name, rx in patterns:
            n = sum(1 for m in rx.finditer(line) if not (name == "e-mail address" and m.group(0) == NOREPLY_EMAIL))
            if n:
                counts[(cur, where, name)] = counts.get((cur, where, name), 0) + n
        for s in secrets:
            if s and s in line:
                counts[(cur, where, "a configured key")] = counts.get((cur, where, "a configured key"), 0) + 1
    return [f"{name} in {where} ({n}x, commit {c})" for (c, where, name), n in sorted(counts.items())]


# ---------------------------------------------------------------------------------------------
# check 8: the JavaScript engine against golden.json (CI's browser-engine job)
# ---------------------------------------------------------------------------------------------

def stage_web(git, commit: str, folder: Path) -> None:
    """The web files at `commit`, from git blobs: what the parity check runs on."""
    files = git.blobs(commit, ["web/" + rel for rel in APP_FILES + PARITY_FILES])
    for rel in APP_FILES + PARITY_FILES:
        dst = Path(folder) / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(files["web/" + rel])


def find_js_runner(environ=None):
    """('browser', path) for Edge or Chrome, else ('node', path), else None. HFD_PARITY_BROWSER comes first."""
    environ = os.environ if environ is None else environ
    cands = [environ.get("HFD_PARITY_BROWSER")]
    for var in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = environ.get(var)
        if base:
            cands += [os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                      os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")]
    cands += [shutil.which(n) for n in ("msedge", "microsoft-edge", "google-chrome", "google-chrome-stable",
                                        "chromium", "chromium-browser", "chrome")]
    for c in cands:
        if c and os.path.isfile(c):
            return ("browser", c)
    node = shutil.which("node")
    return ("node", node) if node else None


def parse_parity(text: str) -> tuple[bool, str]:
    """(every check matched, the result line) from the output of parity.mjs or parity.html."""
    m = PARITY_RX.search(text or "")
    if not m:
        return False, "no parity result: " + (plain(text, limit=200) or "empty output")
    ok = int(m.group(1)) == int(m.group(2)) > 0
    return ok, m.group(0) if ok else plain(text, limit=400)


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      ".js": "text/javascript", ".mjs": "text/javascript", ".json": "application/json"}

    def log_message(self, *args):
        pass


def _browser_parity(folder: Path, exe: str, timeout: float) -> tuple[bool, str]:
    handler = functools.partial(_QuietHandler, directory=str(folder))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
            url = f"http://127.0.0.1:{srv.server_address[1]}/test/parity.html"
            r = subprocess.run([exe, *BROWSER_FLAGS, f"--user-data-dir={profile}", url], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=timeout)
    finally:
        srv.shutdown()
        srv.server_close()
    m = re.search(r'<pre id="parity">(.*?)</pre>', r.stdout, re.S)
    if not m:
        return False, f"no parity result in the page (browser exit {r.returncode})"
    return parse_parity(html.unescape(m.group(1)))


def run_parity(folder: Path, runner=None, timeout: float = 300) -> tuple[bool, str]:
    """Run web/test/parity.html (headless Edge or Chrome, from a local server) or parity.mjs (Node) on the
    staged web files. (True, 'N of N checks match') when every check matches."""
    runner = runner or find_js_runner()
    if runner is None:
        return False, "no browser or Node found to run the JavaScript parity check"
    kind, exe = runner
    try:
        if kind == "node":
            r = subprocess.run([exe, "test/parity.mjs"], cwd=str(folder), capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=timeout)
            ok, text = parse_parity(r.stdout + "\n" + r.stderr)
            return ok and r.returncode == 0, text
        return _browser_parity(Path(folder), exe, timeout)
    except subprocess.TimeoutExpired:
        return False, f"the parity run took more than {timeout:.0f} s"


# ---------------------------------------------------------------------------------------------
# check 9 and steps 11-13: the site (stamp-only update of the live tree)
# ---------------------------------------------------------------------------------------------

def sync_output(git, commit: str) -> tuple[dict, str]:
    """What scripts/sync_website.py writes for web/ at `commit`: ({file: bytes}, stamp)."""
    got = git.blobs(commit, ["web/" + f for f in APP_FILES])
    raw = {f: got["web/" + f] for f in APP_FILES}
    h = hashlib.sha256()
    for f in APP_FILES:
        h.update(raw[f])
    stamp = h.hexdigest()[:10]
    out = {}
    for f in APP_FILES:
        text = raw[f].decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")   # read_text's newlines
        if f in STAMPED:
            text = STAMP_RX.sub(f"?v={stamp}", text)
        out[f] = text.encode("utf-8")
    return out, stamp


def live_tree(gh) -> tuple[str, str, dict]:
    head = gh.api("git/ref/heads/main")["object"]["sha"]
    tree_sha = gh.api(f"git/commits/{head}")["tree"]["sha"]
    t = gh.api(f"git/trees/{tree_sha}?recursive=1")
    if t.get("truncated"):
        raise RuntimeError("the live tree listing is truncated")
    return head, tree_sha, {e["path"]: e["sha"] for e in t["tree"] if e["type"] == "blob"}


class _Blobs:
    def __init__(self, gh):
        self.gh, self.cache = gh, {}

    def get(self, sha: str) -> bytes:
        if sha not in self.cache:
            self.cache[sha] = base64.b64decode(self.gh.api(f"git/blobs/{sha}")["content"])
        return self.cache[sha]


def find_published(git, live: dict, limit: int = FIND_LIMIT) -> str | None:
    """The newest commit (of the last `limit` that changed the app files) whose sync_website.py output equals
    every live app file: the version of web/ the site serves."""
    want = {f: live.get(APP + f) for f in APP_FILES}
    if not all(want.values()):
        return None
    revs = git.out("rev-list", f"--max-count={limit}", "HEAD", "--", *("web/" + f for f in APP_FILES)).split()
    for c in revs:
        try:
            data = git.blob(c, "web/data/bundle.js").replace(b"\r\n", b"\n").replace(b"\r", b"\n")
            if blob_sha(data) != want["data/bundle.js"]:
                continue
            out, _ = sync_output(git, c)
        except (GitError, UnicodeDecodeError):
            continue
        if all(blob_sha(out[f]) == want[f] for f in APP_FILES):
            return c
    return None


def patch_stamp(data: bytes, what: str, required: bool, problems: list, old: str, new: str) -> bytes | None:
    """The iframe stamp old -> new: the old stamp exactly once, inside the iframe URL, the new one absent."""
    ob, nb = old.encode(), new.encode()
    n_old, n_new = data.count(ob), data.count(nb)
    if n_new:
        problems.append(f"{what}: already holds the new stamp ({n_new}x)")
        return None
    if n_old != 1:
        if n_old > 1 or required:
            problems.append(f"{what}: the old stamp appears {n_old}x (expected exactly 1)")
        return None
    i = data.find(ob)
    before, after = data[max(0, i - 90):i], data[i + len(ob):i + len(ob) + 1]
    if not before.endswith(b"v=") or IFRAME not in before or (after and after.isalnum()):
        problems.append(f"{what}: the old stamp is not in the iframe URL")
        return None
    return data.replace(ob, nb)


def plan_site(ctx, new_commit: str) -> dict:
    """The site update for web/ at `new_commit`, planned on the live tree (read-only). Stopped on problems."""
    gh, git = ctx.github, ctx.git
    head, tree_sha, live = live_tree(gh)
    old_commit = find_published(git, live)
    if old_commit is None:
        raise Stopped(f"site plan: the live app files match none of the last {FIND_LIMIT} versions of web/ "
                      "(changed from elsewhere?): publish by hand")
    old_out, old_stamp = sync_output(git, old_commit)
    new_out, new_stamp = sync_output(git, new_commit)
    plan = {"head": head, "tree": tree_sha, "live": live, "old_commit": old_commit, "new_commit": new_commit,
            "stamps": [old_stamp, new_stamp], "out": {}, "paths": [], "sha": {}}
    if old_out == new_out:
        return plan                                  # the site already serves this version of web/
    blobs, problems, out = _Blobs(gh), [], {}
    extra = sorted(p for p in live if p.startswith(APP) and p[len(APP):] not in APP_FILES)
    if extra:
        problems.append(f"unexpected live app files: {extra}")
    for rel in CODE_FILES:
        if old_out[rel] != new_out[rel]:
            problems.append(f"{rel} changed since the last site publish ({old_commit[:7]}): code goes out by hand")
    for rel in STAMPED:
        if STAMP_RX.sub("?v=", old_out[rel].decode("utf-8")) != STAMP_RX.sub("?v=", new_out[rel].decode("utf-8")):
            problems.append(f"{rel} changed beyond its stamp since the last site publish: code goes out by hand")
    for rel in APP_FILES:
        if old_out[rel] != new_out[rel]:
            out[APP + rel] = new_out[rel]
    if PAGE not in live:
        problems.append(f"{PAGE} is not live")
    else:
        page = patch_stamp(blobs.get(live[PAGE]), PAGE, True, problems, old_stamp, new_stamp)
        if page is not None:
            out[PAGE] = page
    if FEED in live:
        feed = patch_stamp(blobs.get(live[FEED]), FEED, False, problems, old_stamp, new_stamp)
        if feed is not None:
            out[FEED] = feed
    for f in LISTINGS:
        if f in live and old_stamp.encode() in blobs.get(live[f]):
            problems.append(f"{f} holds the old stamp (not expected)")
    for w in WORDS:                                 # the live app files are old_out (find_published checked)
        before = sum(old_out[rel].lower().count(w.encode()) for rel in APP_FILES)
        after = sum(new_out[rel].lower().count(w.encode()) for rel in APP_FILES)
        if after > before:
            problems.append(f"'{w}' appears {after}x in the new app files, {before}x live")
    for path, data in out.items():
        before = old_out[path[len(APP):]] if path.startswith(APP) else blobs.get(live[path])
        for rx in (EMAIL, PHONE):
            if any(m.group(0) not in before for m in rx.finditer(data)):
                problems.append(f"{path}: an e-mail address or phone number that is not live")
    if problems:
        raise Stopped("site plan: " + "; ".join(problems))
    plan.update(out=out, paths=sorted(out), sha={p: blob_sha(d) for p, d in out.items()})
    return plan


def push_site(ctx, reviewed: dict, message: str, tries: int = 5) -> dict:
    """Send the planned files on the current live head: plan again (same paths, same app bytes; the page and
    feed re-patched in their current bytes), blobs, a tree on base_tree that changes exactly those paths, a
    commit (noreply), a head check and the ref update with force=false. Retried when the head moves."""
    gh, log = ctx.github, ctx.log
    for _ in range(tries):
        plan = plan_site(ctx, reviewed["new_commit"])
        if plan["paths"] != reviewed["paths"]:
            raise RuntimeError(f"the paths differ from the plan: {plan['paths']}")
        drift = [p for p in plan["paths"] if p.startswith(APP) and plan["sha"][p] != reviewed["sha"][p]]
        if drift:
            raise RuntimeError(f"app bytes differ from the plan: {drift}")
        live, shas = plan["live"], {}
        for p, data in sorted(plan["out"].items()):
            sha = gh.api("git/blobs", "POST", {"content": base64.b64encode(data).decode(), "encoding": "base64"})["sha"]
            if sha != blob_sha(data):
                raise RuntimeError(f"blob id mismatch for {p}")
            shas[p] = sha
        entries = [{"path": p, "mode": "100644", "type": "blob", "sha": s} for p, s in sorted(shas.items())]
        t = gh.api("git/trees", "POST", {"base_tree": plan["tree"], "tree": entries})
        new = {e["path"]: e["sha"] for e in gh.api(f"git/trees/{t['sha']}?recursive=1")["tree"] if e["type"] == "blob"}
        diff = sorted(p for p in set(live) | set(new) if live.get(p) != new.get(p))
        if diff != plan["paths"]:
            raise RuntimeError(f"the new tree changes {diff}, expected {plan['paths']}")
        c = gh.api("git/commits", "POST", {"message": message, "tree": t["sha"], "parents": [plan["head"]],
                                           "author": NOREPLY, "committer": NOREPLY})
        if gh.api("git/ref/heads/main")["object"]["sha"] != plan["head"]:
            log("site: the live head moved during the push; planning again")
            continue
        try:
            gh.api("git/refs/heads/main", "PATCH", {"sha": c["sha"], "force": False}, tries=1)
        except RuntimeError as exc:
            log(f"site: ref update refused ({plain(exc, limit=120)}); planning again")
            continue
        return {"commit": c["sha"], "parent": plan["head"], "paths": diff, "stamps": plan["stamps"], "sha": shas,
                "old": {p: live.get(p) for p in diff}, "out": plan["out"], "old_commit": plan["old_commit"]}
    raise RuntimeError(f"gave up after {tries} head moves")


def verify_live(ctx, pushed: dict) -> dict:
    """Wait for a successful Pages build whose tree holds the pushed blobs, then compare the live bytes."""
    gh = ctx.github
    build = None
    for _ in range(ctx.verify_polls):
        b = gh.api("pages/builds/latest")
        if b.get("status") == "built" and b.get("commit"):
            tree = gh.api(f"git/commits/{b['commit']}")["tree"]["sha"]
            have = {e["path"]: e["sha"] for e in gh.api(f"git/trees/{tree}?recursive=1")["tree"] if e["type"] == "blob"}
            if all(have.get(p) == s for p, s in pushed["sha"].items()):
                build = b["commit"]
                break
        ctx.sleep(ctx.poll_seconds)
    if build is None:
        raise RuntimeError(f"no successful Pages build with the pushed files after {ctx.verify_polls} checks")
    cb, bad = f"cb={int(ctx.clock())}", []
    for p in pushed["paths"]:
        url = SITE_URL + (p[:-len("index.html")] if p.endswith("index.html") else p)
        for attempt in range(3):
            try:
                data = ctx.fetch(f"{url}?{cb}")
                break
            except OSError:
                if attempt == 2:
                    raise
                ctx.sleep(5)
        if blob_sha(data) != pushed["sha"][p]:
            bad.append(p)
    if bad:
        raise RuntimeError(f"live bytes differ from what was sent: {bad}")
    n = len(pushed["paths"])
    return {"pages_build": build, "bytes_equal": f"{n}/{n}"}


def localize(ctx, pushed: dict) -> list[str]:
    """Copy what was pushed into the local website/ folder, only where it still holds the old live version."""
    site = ctx.site_dir
    if site is None or not Path(site).exists():
        return ["skipped: no website folder"]
    site, notes = Path(site), []
    for p in pushed["paths"]:
        if not p.startswith(APP):
            continue
        dst, data = site / p, pushed["out"][p]
        cur = blob_sha(dst.read_bytes()) if dst.exists() else None
        if cur == pushed["sha"][p]:
            notes.append(f"already {p}")
        elif cur != pushed["old"][p]:
            notes.append(f"skipped {p}: website/ holds another version")
        else:
            dst.write_bytes(data)
            notes.append(f"copied {p}")
    md = site / MD
    if md.exists():
        old_stamp, new_stamp = pushed["stamps"]
        text = md.read_bytes()
        if new_stamp.encode() in text and old_stamp.encode() not in text:
            notes.append(f"already {MD}")
        else:
            problems = []
            new_text = patch_stamp(text, MD, True, problems, old_stamp, new_stamp)
            if new_text is None:
                notes.append(f"skipped {MD}: {'; '.join(problems)}")
            else:
                md.write_bytes(new_text)
                notes.append(f"stamped {MD}")
    return notes


# ---------------------------------------------------------------------------------------------
# records
# ---------------------------------------------------------------------------------------------

def _record_dir(ctx, built: str | None) -> Path:
    d = Path(ctx.root) / RECORDS / (built or "undated")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write_out(d: Path, out: dict) -> None:
    for p, data in out.items():
        f = d / "out" / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)


def write_plan(ctx, built: str, plan: dict) -> None:
    d = _record_dir(ctx, built)
    _write_out(d, plan["out"])
    keep = {k: plan[k] for k in ("head", "tree", "old_commit", "new_commit", "stamps", "paths", "sha")}
    keep["live"] = {p: plan["live"].get(p) for p in plan["paths"]}
    (d / "plan.json").write_text(json.dumps(keep, indent=1) + "\n", encoding="utf-8")


def write_pushed(ctx, built: str, pushed: dict) -> None:
    d = _record_dir(ctx, built)
    _write_out(d, {p: pushed["out"][p] for p in pushed["paths"]})       # exactly what was pushed
    keep = {k: pushed[k] for k in ("commit", "parent", "paths", "stamps", "sha", "old", "old_commit")}
    (d / "pushed.json").write_text(json.dumps(keep, indent=1) + "\n", encoding="utf-8")


def write_record(ctx, rec: dict) -> None:
    """Append the run's record to the ledger and put it in the current build's manifest as web_publish."""
    ledger = Path(ctx.root) / LEDGER
    items = []
    if ledger.exists():
        try:
            items = json.loads(ledger.read_text(encoding="utf-8"))
            if not isinstance(items, list):
                raise ValueError("not a list")
        except (ValueError, OSError):
            ledger.replace(ledger.with_name(ledger.stem + ".unreadable.json"))
            items = []
    items.append(rec)
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(json.dumps(items, indent=1, default=str) + "\n", encoding="utf-8")
    man = Path(ctx.root) / "data" / "processed" / "manifest.json"
    if man.exists():
        try:
            m = json.loads(man.read_text(encoding="utf-8"))
            m["web_publish"] = rec
            man.write_text(json.dumps(m, indent=2, default=str), encoding="utf-8")
        except (ValueError, OSError) as exc:
            ctx.log(f"warning: the record could not be written into the manifest ({type(exc).__name__})")


# ---------------------------------------------------------------------------------------------
# the run
# ---------------------------------------------------------------------------------------------

@dataclass
class Context:
    root: Path
    git: object
    github: object
    site_dir: Path | None = None
    fetch: Callable = http_get
    parity: Callable = run_parity
    secrets: Callable = configured_secrets
    log: Callable = say
    sleep: Callable = time.sleep
    clock: Callable = time.time
    now: Callable = _utcnow
    patterns_file: Path | None = None
    verify_polls: int = 60
    poll_seconds: float = 15.0

    @classmethod
    def default(cls, root: Path = ROOT) -> "Context":
        root = Path(root)
        return cls(root=root, git=Git(root), github=GitHub(), site_dir=root.parent / "website")


def restore(git, paths) -> None:
    """The data files back to HEAD (index and working tree); nothing else is touched."""
    if paths:
        git.run("checkout", "HEAD", "--", *paths)


def push_repo(git, head: str, commit: str) -> None:
    """Fetch again, then push `commit` to main without force: GitHub accepts only a fast-forward."""
    r = git.run("fetch", "--quiet", "origin", "main", check=False)
    if r.returncode:
        raise Stopped(f"git fetch failed before the push: {plain(r.stderr)}")
    if git.out("rev-parse", "refs/remotes/origin/main") != head:
        raise Stopped("origin/main moved after the checks: nothing pushed")
    r = git.run("push", "--porcelain", "origin", f"{commit}:refs/heads/main", check=False)
    if r.returncode:
        raise Stopped(f"push refused, nothing published: {plain(r.stderr or r.stdout)}")


def fast_forward(git, commit: str, paths, log) -> str:
    """Move the local branch to the pushed commit: the data files back to HEAD, then `git merge --ff-only`
    writes the same bytes again, so the folder ends clean."""
    try:
        restore(git, paths)
        git.run("merge", "--ff-only", "--quiet", commit)
        if git.out("rev-parse", "HEAD") != commit:
            raise GitError("HEAD did not move")
        return "fast-forwarded"
    except (GitError, OSError) as exc:
        log(f"warning: the local branch did not move to the pushed commit ({plain(exc, limit=160)}); "
            "run: git merge --ff-only origin/main")
        return "not moved: run git merge --ff-only origin/main"


def publish(ctx: Context, dry_run: bool = False) -> dict:
    """One run of docs/web_publish_rule.md. Returns the record; record['exit'] is the exit code."""
    rec = {"rule": RULE_ID, "utc": ctx.now().isoformat(timespec="seconds"), "dry_run": dry_run, "outcome": None,
           "exit": None, "reason": None, "built": None, "changed": [], "checks": {}, "repo": {}, "site": {}}
    lock = Path(ctx.root) / LOCK
    lock.parent.mkdir(parents=True, exist_ok=True)
    if lock.exists() and ctx.clock() - lock.stat().st_mtime < LOCK_HOURS * 3600:
        rec.update(outcome="locked", exit=2, reason=f"another refresh or publish holds {LOCK}")
        ctx.log(f"locked (exit 2): {rec['reason']}; nothing touched")
        return rec
    lock.write_text(f"publish pid {os.getpid()} since {datetime.now().isoformat(timespec='seconds')}",
                    encoding="utf-8")
    try:
        return _run(ctx, rec, dry_run, list(ctx.secrets()))
    finally:
        lock.unlink(missing_ok=True)


def _run(ctx: Context, rec: dict, dry_run: bool, secrets: list) -> dict:
    git, log = ctx.git, ctx.log

    def finish(outcome: str, code: int, reason: str) -> dict:
        rec.update(outcome=outcome, exit=code, reason=plain(reason, secrets, 600))
        log(f"{outcome} (exit {code}): {rec['reason']}")
        try:
            write_record(ctx, rec)
        except OSError as exc:
            log(f"warning: the record could not be written ({type(exc).__name__})")
        return rec

    data_changed: list[str] = []
    try:
        changed = web_changes(git)
        rec["changed"] = changed
        if not changed:
            return finish("unchanged", 0, "web/ equals HEAD: nothing to publish")
        log(f"web/ differs from HEAD: {', '.join(changed)}")
        data_changed = [p for p in DATA_FILES if p in changed]
        other = [p for p in changed if p not in DATA_FILES]
        if other:
            raise Stopped("web/ has other changes, which this step never publishes: " + ", ".join(other))
        head = check_repo_state(git)
        rec["repo"]["before"] = head
        new_bytes = {p: (Path(ctx.root) / p).read_bytes() for p in data_changed}
        published = git.blobs(head, DATA_FILES)
        old_bundle = published[BUNDLE]
        new_bundle = new_bytes.get(BUNDLE, old_bundle)
        new = parse_bundle(new_bundle)
        problems = check_bundle(new, parse_bundle(old_bundle), new_bundle, old_bundle)
        if GOLDEN in new_bytes:
            problems += check_golden(new_bytes[GOLDEN], published[GOLDEN])
        rec["checks"]["allowlist"] = problems or "passed"
        if problems:
            raise Stopped("allowlist: " + "; ".join(problems[:8]))
        log("allowlist: passed (public-source series only; the unchanged parts equal the published bundle)")
        rec["built"] = new["meta"]["built"]
        message = commit_message(new, golden=GOLDEN in new_bytes)
        where = [p for p, b in new_bytes.items() if any(s.encode() in b for s in secrets)]
        if any(s in message for s in secrets):
            where.append("the commit message")
        rec["checks"]["keys"] = f"{len(secrets)} configured key(s) checked: " + (
            f"found in {', '.join(where)}" if where else "none in what is sent")
        if where:
            raise Stopped("a configured key appears in " + ", ".join(where))
        log(f"keys: {rec['checks']['keys']}")
        commit = make_commit(git, head, new_bytes, message)
        rec["repo"]["commit"] = commit
        log(f"commit {commit[:10]} built on {head[:10]} without moving the branch: {', '.join(sorted(new_bytes))}")
        personal = load_patterns(ctx.patterns_file or Path(ctx.root) / PATTERNS_FILE)
        hits = leak_scan(git, head, commit, personal, secrets)
        rec["checks"]["leak_scan"] = hits or "clean"
        if hits:
            raise Stopped("leak scan: " + "; ".join(hits[:8]))
        log(f"leak scan: clean ({len(LEAK_PATTERNS)} generic and {len(personal)} personal patterns)")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            stage_web(git, commit, Path(tmp) / "web")
            ok, text = ctx.parity(Path(tmp) / "web")
        rec["checks"]["parity"] = text
        if not ok:
            raise Stopped(f"JavaScript parity: {text}")
        log(f"JavaScript parity: {text}")
        plan = plan_site(ctx, commit)
        rec["site"].update(live_head=plan["head"], published_commit=plan["old_commit"], stamps=plan["stamps"],
                           paths=plan["paths"])
        write_plan(ctx, rec["built"], plan)
        log(f"site plan: live {plan['head'][:10]} serves web/ at {plan['old_commit'][:7]}; "
            + (f"{len(plan['paths'])} files to send ({', '.join(plan['paths'])}), stamp {plan['stamps'][0]} -> "
               f"{plan['stamps'][1]}" if plan["paths"] else "the site already serves this version"))
        if dry_run:
            return finish("dry-run", 0, "every check passed; nothing pushed and nothing restored (dry run)")
        push_repo(git, head, commit)
    except Stopped as exc:
        if not dry_run:
            _restore_logged(git, data_changed, log)
        return finish("stopped", 1, str(exc))
    except Exception as exc:                          # noqa: BLE001 - an error before the push is a stop too
        if not dry_run:
            _restore_logged(git, data_changed, log)
        return finish("stopped", 1, f"{type(exc).__name__}: {exc}")
    # from here on GitHub has the commit: a failure is reported, never undone
    rec["repo"]["pushed"] = commit
    log(f"repository: pushed {commit[:10]} to origin/main (fast-forward)")
    rec["repo"]["local"] = fast_forward(git, commit, data_changed, log)
    if not plan["paths"]:
        return finish("published", 0, f"repository {commit[:7]}; the site already serves this version of web/")
    try:
        pushed = push_site(ctx, plan, site_message(rec["built"]))
    except Exception as exc:                          # noqa: BLE001
        return finish("repo-only", 3, f"repository {commit[:7]} pushed; the site update failed: {exc}")
    rec["site"].update(commit=pushed["commit"], parent=pushed["parent"], paths=pushed["paths"])
    write_pushed(ctx, rec["built"], pushed)
    log(f"site: pushed {pushed['commit'][:10]} on {pushed['parent'][:10]} ({len(pushed['paths'])} files)")
    try:
        rec["site"]["verify"] = verify_live(ctx, pushed)
    except Exception as exc:                          # noqa: BLE001
        return finish("unverified", 4, f"repository {commit[:7]} and site {pushed['commit'][:7]} pushed; "
                                       f"the live check failed: {exc}")
    try:
        rec["site"]["localize"] = localize(ctx, pushed)
    except OSError as exc:
        rec["site"]["localize"] = [f"failed: {type(exc).__name__}"]
    return finish("published", 0, f"repository {commit[:7]}, site {pushed['commit'][:7]}; live bytes "
                                  f"{rec['site']['verify']['bytes_equal']} equal to what was sent")


def _restore_logged(git, paths, log) -> None:
    try:
        restore(git, paths)
        if paths:
            log(f"restored to HEAD: {', '.join(paths)}")
    except (GitError, OSError) as exc:
        log(f"warning: could not restore {', '.join(paths)} ({plain(exc, limit=160)})")


__all__ = ["RULE_ID", "DATA_FILES", "SOURCES", "FACTORS", "ASSETS", "FROZEN", "BANNED", "LEAK_PATTERNS",
           "Stopped", "Git", "GitHub", "Context", "publish", "check_bundle", "check_golden", "parse_bundle",
           "web_changes", "check_repo_state", "make_commit", "check_commit", "commit_message", "leak_scan",
           "load_patterns", "run_parity", "parse_parity", "find_js_runner", "stage_web", "sync_output",
           "find_published", "patch_stamp", "plan_site", "push_site", "verify_live", "localize", "write_record",
           "blob_sha", "plain", "configured_secrets"]
