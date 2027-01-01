"""hfd.webpublish: the weekly publish of the web bundle (docs/web_publish_rule.md). Offline: a local
repository with a bare repository as its GitHub, a fake site API, fake live pages, a fake JavaScript run and
a fake key. Nothing here reaches the network, the real site or a real key."""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from hfd import webpublish as W

ROOT = Path(__file__).resolve().parents[1]
KEY = "FAKEKEY1234567890abcdef"
PERSONAL = "janedoe"
IDENT = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
         "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid"}

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def git(cwd, *args) -> str:
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env={**os.environ, **IDENT})
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def make_bundle(built="2026-12-24", status="fetched", tweak=None) -> bytes:
    """A small bundle with the real structure: 5 days, the 49 industries, the 12 public factors."""
    dates = ["2026-10-26", "2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30"]
    b = {
        "meta": {"start": dates[0], "end": dates[-1], "T": len(dates), "N": 49, "built": built,
                 "units": "returns and growth rates in units of 1e-6",
                 "sources": [{"name": n, "short": s, "feeds": f, "url": u,
                              "end": "2026-09" if n.startswith("EIA-861M") else "2026-10-30",
                              "checked": built, "status": status} for n, (s, f, u) in W.SOURCES.items()],
                 # the unchanged parts may name local sources (the proxies were tested against them)
                 "factorInfo": [{"code": c, "localSource": "Yahoo CL=F" if c == "OIL_EIA" else None}
                                for c in W.FACTORS],
                 "localOnly": [{"exposure": "AI infrastructure", "local": "AI_INFRA", "reason": "below the bar"}],
                 "defaultFactors": ["MKT", "SMB"], "proxyBar": 0.71},
        "dates": dates, "assets": list(W.ASSETS), "groups": ["Other"] * 49,
        "returns": [[(i + 1) * (j + 1) for j in range(49)] for i in range(len(dates))],
        "factors": {"names": list(W.FACTORS), "labels": [c.title() for c in W.FACTORS],
                    "values": [[i - j for j in range(12)] for i in range(len(dates))], "rf": [1] * len(dates)},
        "electricity": {"months": ["2026-08", "2026-09"], "end": "2026-09", "yoy": [120, None],
                        "news": [None, -5], "minDays": 15, "hacLags": 3},
        "holdings": [{"asset": "Chips", "weight": 1.0, "group": "Tech"}],
        "episodes": [{"name": "Test episode", "start": "2026-10-26", "end": "2026-10-27", "days": 2,
                      "moves": {"MKT": -0.01, "RATES": None}}],
        "research": {"e4": {"crsp": {"metrics": [1, 2]}}},
    }
    if tweak:
        tweak(b)
    return W.PREFIX + json.dumps(b, separators=(",", ":")).encode() + W.SUFFIX


WEB = {
    "index.html": b'<link rel="stylesheet" href="style.css?v=1">\n<script type="module" src="app.js?v=1"></script>\n',
    "app.js": b'import * as E from "./engine.js?v=1";\nimport { BUNDLE } from "./data/bundle.js?v=1";\n',
    "engine.js": b"export const x = 1;\n",
    "charts.js": b"export const c = 1;\n",
    "style.css": b"body {}\n",
    "test/golden.json": b'{"eig10": [1.0, 2.0]}\n',
    "test/parity.html": b"<pre id=\"parity\">running...</pre>\n",
    "test/parity.mjs": b"// parity\n",
    "test/parity_core.mjs": b"// core\n",
}


def page(stamp) -> bytes:
    return (b'<html><div class="hfd-wrap"><iframe id="hfd-demo" src="/apps/hidden-factor-detector/index.html'
            b'?embed=1&amp;v=' + stamp.encode() + b'" title="terminal"></iframe></div></html>\n')


def feed(stamp) -> bytes:
    return (b'<feed><entry><content>&lt;iframe src="https://rasmuscodes.github.io/apps/hidden-factor-detector/'
            b'index.html?embed=1&v=' + stamp.encode() + b'"&gt;</content></entry></feed>\n')


class FakeSite:
    """The GitHub API of the site repository, in memory, plus its served pages."""

    def __init__(self, files):
        self.blobs, self.trees, self.commits, self.calls = {}, {}, {}, []
        self.fail_patch = False
        self.head = self._commit(self._tree({p: self._blob(d) for p, d in files.items()}), [], {})

    def _blob(self, data):
        sha = W.blob_sha(data)
        self.blobs[sha] = data
        return sha

    def _tree(self, entries):
        sha = hashlib.sha1(json.dumps(sorted(entries.items())).encode()).hexdigest()
        self.trees[sha] = dict(entries)
        return sha

    def _commit(self, tree, parents, meta):
        sha = hashlib.sha1(f"{tree}|{parents}|{len(self.commits)}".encode()).hexdigest()
        self.commits[sha] = {"tree": tree, "parents": parents, **meta}
        return sha

    def files(self, commit=None):
        return {p: self.blobs[s] for p, s in self.trees[self.commits[commit or self.head]["tree"]].items()}

    def writes(self):
        return [c for c in self.calls if c[0] != "GET"]

    def api(self, path, method="GET", payload=None, tries=4):
        self.calls.append((method, path, payload))
        last = path.split("/")[-1].split("?")[0]
        if method == "GET" and path == "git/ref/heads/main":
            return {"object": {"sha": self.head}}
        if method == "GET" and path.startswith("git/commits/"):
            return {"tree": {"sha": self.commits[last]["tree"]}}
        if method == "GET" and path.startswith("git/trees/"):
            return {"tree": [{"path": p, "type": "blob", "sha": s} for p, s in self.trees[last].items()],
                    "truncated": False}
        if method == "GET" and path.startswith("git/blobs/"):
            return {"content": W.base64.b64encode(self.blobs[last]).decode(), "encoding": "base64"}
        if method == "POST" and path == "git/blobs":
            return {"sha": self._blob(W.base64.b64decode(payload["content"]))}
        if method == "POST" and path == "git/trees":
            entries = dict(self.trees[payload["base_tree"]])
            entries.update({e["path"]: e["sha"] for e in payload["tree"]})
            return {"sha": self._tree(entries)}
        if method == "POST" and path == "git/commits":
            return {"sha": self._commit(payload["tree"], payload["parents"],
                                        {"author": payload["author"], "message": payload["message"]})}
        if method == "PATCH" and path == "git/refs/heads/main":
            if self.fail_patch or payload.get("force") is not False:
                raise RuntimeError("refused")
            if self.commits[payload["sha"]]["parents"] != [self.head]:
                raise RuntimeError("not a fast-forward")
            self.head = payload["sha"]
            return {}
        if method == "GET" and path == "pages/builds/latest":
            return {"status": "built", "commit": self.head}
        raise AssertionError(f"unexpected call {method} {path}")

    def fetch(self, url):
        assert url.startswith(W.SITE_URL)
        path = url[len(W.SITE_URL):].split("?")[0]
        if path == "" or path.endswith("/"):
            path += "index.html"
        return self.files()[path]


class RecGit(W.Git):
    """Real git on the test repository; records every call and can refuse the push like GitHub would."""

    def __init__(self, repo, refuse_push=False):
        super().__init__(repo)
        self.refuse_push, self.calls = refuse_push, []

    def run(self, *args, **kw):
        self.calls.append(args)
        if args and args[0] == "push" and self.refuse_push:
            return subprocess.CompletedProcess(args, 1, b"", b"! [rejected] main -> main (fetch first)")
        return super().run(*args, **kw)


def fake_parity(folder):
    assert (folder / "data" / "bundle.js").exists() and (folder / "test" / "parity.html").exists()
    return True, "5 of 5 checks match"


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    """The repository and its 'GitHub' (a bare repository), built once; each test works on a copy."""
    base = tmp_path_factory.mktemp("webpublish")
    origin, repo = base / "origin.git", base / "repo"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    git(repo, "config", "core.autocrlf", "false")
    for rel, data in {**WEB, "data/bundle.js": make_bundle()}.items():
        p = repo / "web" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    (repo / ".gitignore").write_text("/data/\n/leak_patterns.txt\n", encoding="utf-8")
    (repo / "README.md").write_text("test\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "start")
    git(repo, "remote", "add", "origin", "../origin.git")        # relative, so a copy pushes to its own copy
    git(repo, "push", "-q", "-u", "origin", "main")
    c0 = git(repo, "rev-parse", "HEAD")
    out, stamp = W.sync_output(W.Git(repo), c0)
    return SimpleNamespace(base=base, c0=c0, out=out, stamp=stamp)


@pytest.fixture
def env(template, tmp_path):
    for name in ("origin.git", "repo"):
        shutil.copytree(template.base / name, tmp_path / name)
    origin, repo, website = tmp_path / "origin.git", tmp_path / "repo", tmp_path / "website"
    (repo / "leak_patterns.txt").write_text(f"# test\n(?i){PERSONAL}\n", encoding="utf-8")
    (repo / "data" / "processed").mkdir(parents=True)
    (repo / "data" / "processed" / "manifest.json").write_text('{"built_utc": "2026-12-24"}', encoding="utf-8")
    c0, out, stamp = template.c0, template.out, template.stamp
    live = {W.APP + f: d for f, d in out.items()}
    live.update({W.PAGE: page(stamp), W.FEED: feed(stamp), "index.html": b"<html>home</html>\n",
                 "sitemap.xml": b"<urlset/>\n", "projects/other/index.html": b"<html>other</html>\n"})
    site = FakeSite(live)
    for f, d in out.items():                     # the local website/ copy equals live
        (website / W.APP / f).parent.mkdir(parents=True, exist_ok=True)
        (website / W.APP / f).write_bytes(d)
    (website / W.MD).parent.mkdir(parents=True, exist_ok=True)
    (website / W.MD).write_bytes(b'<iframe src="/apps/hidden-factor-detector/index.html?embed=1&v=' + stamp.encode()
                                 + b'"></iframe>\n')
    return SimpleNamespace(repo=repo, origin=origin, website=website, site=site, c0=c0, stamp=stamp)


def context(env, **kw):
    logs = []
    ctx = W.Context(root=env.repo, git=kw.pop("git", RecGit(env.repo)), github=env.site, site_dir=env.website,
                    fetch=kw.pop("fetch", env.site.fetch), parity=kw.pop("parity", fake_parity), secrets=lambda: [KEY],
                    log=logs.append, sleep=lambda s: None, patterns_file=env.repo / "leak_patterns.txt",
                    verify_polls=3, poll_seconds=0, **kw)
    return ctx, logs


def refresh(env, bundle=None, golden=None):
    """What the weekly refresh leaves behind: a re-exported bundle (and golden.json when the data moved)."""
    (env.repo / W.BUNDLE).write_bytes(bundle if bundle is not None else make_bundle(built="2026-12-31"))
    if golden is not None:
        (env.repo / W.GOLDEN).write_bytes(golden)


def origin_head(env):
    return git(env.origin, "rev-parse", "main")


def ledger(env):
    return json.loads((env.repo / W.LEDGER).read_text(encoding="utf-8"))


def assert_nothing_published(env, site_head):
    assert origin_head(env) == env.c0
    assert env.site.head == site_head and env.site.writes() == []


def assert_restored(env):
    assert (env.repo / W.BUNDLE).read_bytes() == W.Git(env.repo).blob("HEAD", W.BUNDLE)
    assert git(env.repo, "status", "--porcelain", "--", "web") == ""


# ---------------------------------------------------------------------------------------------
# the five cases of the rule
# ---------------------------------------------------------------------------------------------

def test_nothing_changed_publishes_nothing(env):
    ctx, logs = context(env)
    site_head = env.site.head
    rec = W.publish(ctx)
    assert (rec["outcome"], rec["exit"], rec["changed"]) == ("unchanged", 0, [])
    assert_nothing_published(env, site_head)
    assert env.site.calls == []                                   # not even a read
    assert not any(c[0] in ("commit-tree", "push", "fetch") for c in ctx.git.calls)
    assert [r["outcome"] for r in ledger(env)] == ["unchanged"]


def _add_local_factor(b):
    b["factors"]["names"][9] = "AI_INFRA"                        # a local-only exposure instead of OIL_EIA


def _alpaca_source(b):
    b["meta"]["sources"][3]["name"] = "Alpaca IEX bars"


def _extra_series(b):
    b["stocks"] = {"AAPL": [1, 2, 3]}


def _research_changed(b):
    b["research"]["e4"]["crsp"]["metrics"] = [1, 3]


def _yahoo_status(b):
    b["meta"]["sources"][0]["status"] = "failed: Yahoo copy used"


def _asset_renamed(b):
    b["assets"][0] = "NVDA"


@pytest.mark.parametrize("tweak, expect", [
    (_add_local_factor, "are not the 12 public factors"),
    (_alpaca_source, "five allowed public source groups"),
    (_extra_series, "top-level fields"),
    (_research_changed, "research differs from the published bundle"),
    (_yahoo_status, "'yahoo' appears outside the unchanged parts"),
    (_asset_renamed, "49 Ken French industries"),
])
def test_a_disallowed_series_stops_it(env, tweak, expect):
    ctx, logs = context(env)
    site_head = env.site.head
    refresh(env, make_bundle(built="2026-12-31", tweak=tweak))
    rec = W.publish(ctx)
    assert (rec["outcome"], rec["exit"]) == ("stopped", 1)
    assert expect in rec["reason"]
    assert_nothing_published(env, site_head)
    assert_restored(env)
    assert not any(c[0] in ("commit-tree", "push") for c in ctx.git.calls)
    assert ledger(env)[-1]["outcome"] == "stopped"


@pytest.mark.parametrize("status, pattern", [
    ("failed: see C:\\work\\hfd\\log.txt", "drive path"),
    (f"failed: ask {PERSONAL}", "personal pattern 1"),
    ("failed: write to someone@example.org", "e-mail address"),
])
def test_a_leak_hit_stops_it(env, status, pattern):
    ctx, logs = context(env)
    site_head = env.site.head
    refresh(env, make_bundle(built="2026-12-31", status=status))
    rec = W.publish(ctx)
    assert (rec["outcome"], rec["exit"]) == ("stopped", 1)
    assert rec["reason"].startswith("leak scan:") and pattern in rec["reason"]
    assert_nothing_published(env, site_head)
    assert_restored(env)
    text = json.dumps(ledger(env)) + "\n".join(logs)              # the matched text is never written
    assert PERSONAL not in text and "someone@example.org" not in text and "log.txt" not in text


def test_a_rejected_push_stops_it_and_restores_the_bundle(env):
    ctx, logs = context(env, git=RecGit(env.repo, refuse_push=True))
    site_head = env.site.head
    refresh(env)
    rec = W.publish(ctx)
    assert (rec["outcome"], rec["exit"]) == ("stopped", 1)
    assert "push refused" in rec["reason"]
    assert_nothing_published(env, site_head)                      # the site was only read
    assert_restored(env)
    assert git(env.repo, "rev-parse", "HEAD") == env.c0          # the branch never moved


def test_the_success_path(env):
    ctx, logs = context(env)
    site_head = env.site.head
    refresh(env)
    new_bundle = (env.repo / W.BUNDLE).read_bytes()
    rec = W.publish(ctx)
    assert (rec["outcome"], rec["exit"]) == ("published", 0), rec["reason"]
    # the repository: one commit, exactly the bundle, noreply identity, dated message, no trailer
    pushed = rec["repo"]["pushed"]
    assert origin_head(env) == pushed and git(env.origin, "rev-parse", "main~1") == env.c0
    assert git(env.origin, "diff-tree", "-r", "--name-only", env.c0, pushed).split() == [W.BUNDLE]
    assert git(env.origin, "log", "-1", "--format=%an <%ae>|%cn <%ce>", pushed) == (
        f"{W.NOREPLY_NAME} <{W.NOREPLY_EMAIL}>|{W.NOREPLY_NAME} <{W.NOREPLY_EMAIL}>")
    body = git(env.origin, "log", "-1", "--format=%B", pushed)
    assert body.startswith("Web bundle: weekly data refresh of 2026-12-31") and "-by:" not in body
    pushes = [c for c in ctx.git.calls if c[0] == "push"]
    assert len(pushes) == 1 and not any(a.startswith("-f") or a.startswith("--force") or a.startswith("+")
                                        for a in pushes[0])
    # the local checkout moved with it and is clean
    assert git(env.repo, "rev-parse", "HEAD") == pushed and git(env.repo, "status", "--porcelain", "--", "web") == ""
    # the site: stamp-only update on the live head, force=false, nothing else touched
    new_out, new_stamp = W.sync_output(W.Git(env.repo), pushed)
    files = env.site.files()
    assert env.site.commits[env.site.head]["parents"] == [site_head]
    assert env.site.commits[env.site.head]["author"] == W.NOREPLY
    assert files[W.APP + "data/bundle.js"] == new_bundle
    assert all(files[W.APP + f] == new_out[f] for f in W.APP_FILES)
    assert files[W.PAGE] == page(new_stamp) and files[W.FEED] == feed(new_stamp)
    before = env.site.files(site_head)
    changed = sorted(p for p in set(before) | set(files) if before.get(p) != files.get(p))
    assert changed == sorted([W.APP + "app.js", W.APP + "data/bundle.js", W.APP + "index.html", W.FEED, W.PAGE])
    assert [c[2]["force"] for c in env.site.calls if c[0] == "PATCH"] == [False]
    # verified, localized and recorded; the key never written
    assert rec["site"]["verify"]["bytes_equal"] == "5/5"
    assert (env.website / W.APP / "data/bundle.js").read_bytes() == new_bundle
    assert new_stamp.encode() in (env.website / W.MD).read_bytes()
    assert [r["outcome"] for r in ledger(env)] == ["published"]
    man = json.loads((env.repo / "data" / "processed" / "manifest.json").read_text(encoding="utf-8"))
    assert man["web_publish"]["outcome"] == "published" and man["web_publish"]["repo"]["pushed"] == pushed
    plan = json.loads((env.repo / W.RECORDS / "2026-12-31" / "pushed.json").read_text(encoding="utf-8"))
    assert plan["commit"] == env.site.head and plan["old_commit"] == env.c0
    assert KEY not in json.dumps(ledger(env)) + "\n".join(logs)


# ---------------------------------------------------------------------------------------------
# the other stops and outcomes
# ---------------------------------------------------------------------------------------------

def test_a_configured_key_in_the_bundle_stops_it_and_is_never_written(env):
    ctx, logs = context(env)
    site_head = env.site.head
    refresh(env, make_bundle(built="2026-12-31", status=f"failed: {KEY}"))
    rec = W.publish(ctx)
    assert (rec["outcome"], rec["exit"]) == ("stopped", 1)
    assert "a configured key appears in web/data/bundle.js" in rec["reason"]
    assert_nothing_published(env, site_head)
    assert_restored(env)
    assert KEY not in json.dumps(ledger(env)) + "\n".join(logs)


def test_golden_json_travels_with_the_bundle(env):
    ctx, logs = context(env)
    refresh(env, golden=b'{"eig10": [1.5, 2.5]}\n')
    rec = W.publish(ctx)
    assert rec["outcome"] == "published", rec["reason"]
    pushed = rec["repo"]["pushed"]
    assert git(env.origin, "diff-tree", "-r", "--name-only", env.c0, pushed).split() == [W.BUNDLE, W.GOLDEN]
    assert "golden.json" in git(env.origin, "log", "-1", "--format=%B", pushed)
    assert W.GOLDEN not in " ".join(rec["site"]["paths"])         # golden.json is not a site file


def test_other_changes_under_web_stop_it_and_are_left_alone(env):
    ctx, logs = context(env)
    site_head = env.site.head
    refresh(env)
    (env.repo / "web" / "engine.js").write_bytes(b"export const x = 2;\n")
    rec = W.publish(ctx)
    assert (rec["outcome"], rec["exit"]) == ("stopped", 1) and "web/engine.js" in rec["reason"]
    assert_nothing_published(env, site_head)
    assert (env.repo / W.BUNDLE).read_bytes() == W.Git(env.repo).blob("HEAD", W.BUNDLE)
    assert (env.repo / "web" / "engine.js").read_bytes() == b"export const x = 2;\n"


def test_local_commits_not_on_github_stop_it(env):
    ctx, logs = context(env)
    site_head = env.site.head
    (env.repo / "README.md").write_text("someone's unpublished work\n", encoding="utf-8")
    git(env.repo, "commit", "-q", "-am", "local work")
    refresh(env)
    rec = W.publish(ctx)
    assert (rec["outcome"], rec["exit"]) == ("stopped", 1) and "1 local commit(s) not on GitHub" in rec["reason"]
    assert_nothing_published(env, site_head)
    assert_restored(env)


def test_a_site_plan_problem_stops_it_before_any_push(env):
    ctx, logs = context(env)
    env.site.head = env.site._commit(env.site._tree({**{p: W.blob_sha(d) for p, d in env.site.files().items()},
                                                    W.PAGE: env.site._blob(b"<html>page without the iframe</html>")}),
                                     [env.site.head], {})
    site_head = env.site.head
    refresh(env)
    rec = W.publish(ctx)
    assert (rec["outcome"], rec["exit"]) == ("stopped", 1) and rec["reason"].startswith("site plan:")
    assert_nothing_published(env, site_head)
    assert_restored(env)


def test_a_failed_site_push_after_the_repository_push_is_reported_not_undone(env):
    ctx, logs = context(env)
    env.site.fail_patch = True
    site_head = env.site.head
    refresh(env)
    rec = W.publish(ctx)
    assert (rec["outcome"], rec["exit"]) == ("repo-only", 3)
    assert origin_head(env) == rec["repo"]["pushed"] == git(env.repo, "rev-parse", "HEAD")
    assert env.site.head == site_head
    assert git(env.repo, "status", "--porcelain", "--", "web") == ""


def test_a_failed_live_check_is_reported(env):
    ctx, logs = context(env, fetch=lambda url: b"an older copy")
    refresh(env)
    rec = W.publish(ctx)
    assert (rec["outcome"], rec["exit"]) == ("unverified", 4)
    assert "live bytes differ" in rec["reason"]


def test_a_parity_failure_stops_it(env):
    ctx, logs = context(env, parity=lambda folder: (False, "4 of 5 checks match FAIL betas[0]"))
    site_head = env.site.head
    refresh(env)
    rec = W.publish(ctx)
    assert (rec["outcome"], rec["exit"]) == ("stopped", 1) and "JavaScript parity" in rec["reason"]
    assert_nothing_published(env, site_head)
    assert_restored(env)


def test_without_the_personal_patterns_the_scan_is_not_set_up(env):
    ctx, logs = context(env)
    ctx.patterns_file = env.repo / "missing_patterns.txt"
    refresh(env)
    rec = W.publish(ctx)
    assert (rec["outcome"], rec["exit"]) == ("stopped", 1) and "is missing" in rec["reason"]
    assert_restored(env)


def test_a_held_lock_touches_nothing(env):
    ctx, logs = context(env)
    (env.repo / W.LOCK).write_text("refresh pid 1", encoding="utf-8")
    refresh(env)
    rec = W.publish(ctx)
    assert (rec["outcome"], rec["exit"]) == ("locked", 2)
    assert (env.repo / W.BUNDLE).read_bytes() == make_bundle(built="2026-12-31")
    assert not (env.repo / W.LEDGER).exists() and (env.repo / W.LOCK).exists()


def test_a_dry_run_pushes_nothing_and_keeps_the_bundle(env):
    ctx, logs = context(env)
    site_head = env.site.head
    refresh(env)
    rec = W.publish(ctx, dry_run=True)
    assert (rec["outcome"], rec["exit"]) == ("dry-run", 0), rec["reason"]
    assert_nothing_published(env, site_head)
    assert (env.repo / W.BUNDLE).read_bytes() == make_bundle(built="2026-12-31")
    assert len(rec["site"]["paths"]) == 5 and (env.repo / W.RECORDS / "2026-12-31" / "plan.json").exists()


# ---------------------------------------------------------------------------------------------
# pieces
# ---------------------------------------------------------------------------------------------

def test_the_committed_bundle_passes_the_allowlist():
    p = ROOT / W.BUNDLE
    if not p.exists():
        pytest.skip("no web bundle")
    raw = p.read_bytes()
    b = W.parse_bundle(raw)
    assert W.check_bundle(b, b, raw, raw) == []


def test_the_allowlist_matches_the_exporter():
    spec = importlib.util.spec_from_file_location("export_web_for_test", ROOT / "scripts" / "export_web.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert {n: (short, feeds, url) for n, (feeds, url, short) in mod.PUBLIC_SOURCES.items()} == W.SOURCES
    assert list(mod.PUBLIC_FACTORS) == W.FACTORS


def test_parse_parity():
    assert W.parse_parity("337 of 337 checks match") == (True, "337 of 337 checks match")
    assert W.parse_parity("336 of 337 checks match\nFAIL betas[0]: js 1 vs py 2")[0] is False
    assert W.parse_parity("0 of 0 checks match")[0] is False
    assert W.parse_parity("parity run failed: TypeError")[0] is False


def test_the_leak_scan_reads_every_message_line(env):
    g = W.Git(env.repo)
    head = g.out("rev-parse", "HEAD")
    refresh(env)
    commit = W.make_commit(g, head, {W.BUNDLE: (env.repo / W.BUNDLE).read_bytes()},
                           "Subject\n\n- a bullet naming someone@example.org\n")
    hits = W.leak_scan(g, head, commit, W.load_patterns(env.repo / "leak_patterns.txt"))
    assert hits == [f"e-mail address in the message or identity (1x, commit {commit[:10]})"]
    assert g.out("rev-parse", "HEAD") == head                       # make_commit never moves the branch


def test_find_js_runner_takes_the_configured_browser_first(tmp_path):
    exe = tmp_path / "browser.exe"
    exe.write_bytes(b"")
    assert W.find_js_runner({"HFD_PARITY_BROWSER": str(exe)}) == ("browser", str(exe))
