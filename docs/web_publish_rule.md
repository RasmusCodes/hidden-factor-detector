# Weekly publish rule: the refreshed web bundle goes to GitHub and the site

The weekly Windows task runs `scripts/run_refresh.ps1`. It runs the data refresh (`scripts/refresh_data.py`),
and then, only if the refresh exited 0, the publish step (`scripts/publish_web.py`). This note fixes what that
step publishes, every check it runs first, and what happens when any step fails. It was written on 2027-01-01,
before the code. Rule id: `web-publish-v1`.

A refresh run by hand publishes nothing. `python scripts/publish_web.py`, run by hand, applies this same rule,
and `--dry-run` runs the checks and the site plan without pushing anything.

## What is published

- **Repository** (GitHub `RasmusCodes/hidden-factor-detector`, branch `main`): one commit holding
  `web/data/bundle.js`. It also holds `web/test/golden.json`, but only when the export changed that file too.
  golden.json holds the Python engine's values on the bundle's data, and CI's browser-engine job checks the
  JavaScript engine against them. A bundle with new data and the old golden.json would therefore fail CI.
  No other file is committed, in `web/` or elsewhere. The sample CSVs that the refresh rewrites stay
  uncommitted.
  - The subject is `Web bundle: weekly data refresh of <build date>`, and the body lists each source's end
    date.
  - The author and committer are `RasmusCodes <95073323+RasmusCodes@users.noreply.github.com>`, with no
    trailer.
- **Site** (GitHub `RasmusCodes/rasmuscodes.github.io`, served at rasmuscodes.github.io): these files change.
  - `apps/hidden-factor-detector/data/bundle.js`.
  - `index.html` and `app.js` in the same folder. They change only in the `?v=` stamp.
  - The page `projects/hidden-factor-detector/index.html`, and this page's item in `feed.xml`. They change
    only in the iframe's stamp.

  The app files are exactly what `scripts/sync_website.py` writes for `web/` at the new commit, rebuilt from
  git blobs. The stamp is the first 10 hex digits of the SHA-256 of the six app files.

It publishes only when `web/` differs from `HEAD`. When nothing differs, nothing is published, and the run is
recorded as `unchanged`.

## Checks before anything is published

A failure at any of these steps stops the run before any push (outcome `stopped`, below).

1. **Lock.** The step takes `data/refresh.lock`, the refresh's own lock. If another refresh or publish holds
   it, the step exits at once and touches nothing.
2. **Only the data files changed.** Every change under `web/`, tracked or untracked, must be `bundle.js` or
   `golden.json`.
3. **Repository state.** The branch is `main`. After `git fetch origin`, `HEAD` must equal `origin/main`, so
   two cases stop the run:
   - local commits that are not on GitHub, which could be someone's unpublished work;
   - a newer `origin/main` ("origin moved").
4. **Allowlist.** The new bundle is compared with the bundle at `HEAD`, the last one published to the
   repository.
   - The top-level fields and the `meta` fields are exactly the known ones.
   - **Sources.** Exactly five public source groups, each with its fixed name, short name, description and
     public page: Ken French data library; Federal Reserve GSW zero curve; U.S. Treasury par yields (nominal
     and TIPS); EIA WTI spot price; EIA-861M electricity sales.
   - **Series.** The 49 Ken French industries, exactly and in order. The 12 public factors `MKT`, `SMB`,
     `HML`, `RMW`, `CMA`, `MOM`, `GROWTH_BM`, `RATES`, `INFL_TSY`, `OIL_EIA`, `ENERGY_EQ` and `SEMIS_EQ`,
     exactly and in order. The French risk-free rate, and EIA-861M sales growth and news.
     - Every value is an integer (units of 1e-6) or empty.
     - Dates increase, and the arrays have matching lengths.
   - **Unchanged from `HEAD`.**
     - The factor descriptions and proxy test results (`meta.factorInfo`).
     - The list of local-only exposures (`meta.localOnly`).
     - The default factors, the proxy bar and the units note.
     - The sample portfolio and the industry groups.
     - The research results.
     - The episode list, by name and dates. The episodes' factor moves may change with data revisions.
   - **Banned words.** No text outside those unchanged parts mentions alpaca, crsp, wrds, yahoo, iex,
     compustat, bloomberg, refinitiv, factset or ibkr.
   - **Word counts.** In the whole file, the count of each of the first five words must not grow. Today they
     appear only in research labels and in the names of the local series that the proxies were tested
     against.
   - golden.json has the same fields as at `HEAD`.

   So no Alpaca or CRSP rows, no local-only exposure and no Yahoo-derived series can go out. A change to the
   research results, the proxies or the portfolio needs a manual publish.
5. **Keys.** The EIA key and the Alpaca keys are read at run time, the same way the refresh reads them. None
   may appear in either file or in the commit message. A hit is logged as "a configured key", never with the
   value.
6. **The commit, built without moving the branch.**
   - The data files' blobs must keep their bytes, so line endings are unchanged.
   - The tree is `HEAD`'s tree plus those blobs, built on a temporary index.
   - `git commit-tree` makes the commit, with `HEAD` as the only parent.

   The commit must change exactly the changed data files, and carry the noreply identity, the planned message
   and no trailer.
7. **Leak scan** of that commit, the same scan as the manual publishes. It covers the message, author,
   committer and every added line, and looks for:
   - local paths (drive letters, user folders, local folders);
   - e-mail addresses other than the noreply one;
   - key-like strings and key assignments;
   - co-author or generator trailers;
   - the personal patterns in the git-ignored file `leak_patterns.txt` in the repository root. If that file
     is missing or empty, the scan is not set up and the run stops.

   Hits are logged by pattern name and file, never with the matched text.
8. **JavaScript parity.** The web files at the new commit are copied from git blobs into a temporary folder
   and served from 127.0.0.1.
   - `test/parity.html` runs in headless Edge or Chrome, with a fresh profile, or `node test/parity.mjs` runs
     if neither browser exists.
   - This runs the JavaScript engine on the new bundle against golden.json, the check that CI's
     browser-engine job runs.
   - Every check must match.
9. **Site plan**, read-only, on the live head.
   - **The last published commit** is found automatically. It is the newest commit that changed the app files
     and whose `sync_website.py` output equals every live app file. If none of the last 100 such commits
     matches, the run stops.
   - **Code unchanged** between that commit and the new one: `engine.js`, `charts.js` and `style.css` are
     equal, and `index.html` and `app.js` differ only in the stamp. A code change needs a manual publish.
   - **The live app folder** holds exactly the six files.
   - **The page and the feed** hold the old stamp exactly once, inside the iframe URL, and not the new stamp.
     `feed.xml` is sent only if it holds the old stamp.
   - **The listing pages** (home, `projects/`, `archive/`, `search.json`, `sitemap.xml`) do not hold the old
     stamp.
   - **Content guard.** The counts of alpaca, crsp, wrds, yahoo and iex in the app files do not grow, and
     nothing sent holds a new e-mail address or phone number.

   The plan and the planned bytes are written to `data/web_publish/<build date>/`.

## Publishing, only after every check has passed

10. **Repository.**
    - Fetch again and require `HEAD` = `origin/main`.
    - Run `git push origin <commit>:refs/heads/main`, never with force, so GitHub accepts only a fast-forward.
      A refused push stops the run like a failed check, with nothing published.
    - After the push, the local branch moves to the pushed commit by `git merge --ff-only`. The data files are
      first restored to `HEAD`, and the merge writes the same bytes back, so the folder ends clean.
11. **Site.**
    - Plan again on the current live head. The paths and the app bytes must be the same as in the plan; the
      page and the feed are re-patched in their current bytes.
    - Upload the blobs, build a tree on `base_tree`, and check that the new tree changes exactly the planned
      paths.
    - Make a commit with the noreply identity, check the head, and update the ref with `force=false`.
    - If the head moved, plan again and retry, up to five times.
12. **Verify.** Wait up to 15 minutes for a successful Pages build whose tree holds the pushed blobs. Then
    fetch every pushed file over https, with a cache-buster, and compare its bytes with what was pushed.
13. **Localize.** Copy the pushed app files into `website/apps/hidden-factor-detector/`, and the new stamp
    into `website/content/projects/hidden-factor-detector.md`. Each file is written only where it still holds
    the old live version. `website/` is the folder next to this repository, and the step is skipped if that
    folder is absent. A failure here is logged, and the outcome stays `published`.

## Outcomes

| Exit | Outcome | What it leaves |
|---|---|---|
| 0 | `unchanged` | Nothing to publish. |
| 0 | `published` | Repository and site updated; live bytes equal to what was sent. |
| 1 | `stopped` | Nothing published. `bundle.js` and `golden.json` are restored to `HEAD`; other changes under `web/` are left alone. The reason is logged, and next week's run tries again. |
| 2 | `locked` | Nothing touched. |
| 3 | `repo-only` | The repository has the new commit; the site push failed. |
| 4 | `unverified` | Both pushed, but the Pages build or the live bytes did not check out. |

After exit 3 or 4 nothing is rolled back, since undoing a push would be another publish. The next run's site
step starts from whatever is live, because the last published commit is found from the live files, and it
ships the newest bundle. The restored data files can be re-exported at any time from `data/processed` with
`python scripts/export_web.py`, and next week's refresh re-exports them anyway.

## Record

Each run that gets the lock writes one record in three places (a run that finds the lock held only logs
a line, since it touches nothing):
- `data/web_publish_attempts.json` (git-ignored), appended;
- `data/processed/manifest.json`, under `web_publish`;
- `logs/refresh.log`, as the run's lines.

A record holds:
- the time, the build date, the outcome, the exit code and the reason;
- the changed files and the check results;
- the commits: the repository before and after, the site before and after, and the last published commit;
- the paths sent and the stamps.

No key, token or matched text is written anywhere. The pushes use this machine's own git and GitHub CLI
logins; the project stores no token.
