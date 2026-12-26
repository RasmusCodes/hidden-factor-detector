"""EIA API v2: the electricity-demand series (US retail electricity sales, monthly) once the EIA-861M
file download is refused.

The refresh downloaded EIA-861M as the file sales_revenue.xlsx from www.eia.gov (hfd.sources). Since
the run of 2026-12-24 that download gets HTTP 403. EIA's API v2 serves the same survey data (route
electricity/retail-sales) with a free key. Whether the API replaces the file is decided by the match
test fixed in docs/eia_api_rule.md (rule eia-api-match-v1): the API's 51-state sum of all-sector sales
must match the stored file over 2010-01 to 2026-09, within 0.1% in the months the file marks Final and
2% in its Preliminary months. While the test has no result and a key is present, each refresh makes
one attempt at it (refresh_step -> attempt_match; scripts/eia_api_match_test.py makes the same attempt
by hand), sending each request once. No result (refused, or a download or parse error) keeps the file,
and the next refresh tries again; a pass switches the series to the API in the same run; a fail keeps
the file for good. After a pass the refresh downloads the series from the API whenever a key is
present, and the build uses the API copy.

Key: EIA_API_KEY, from this process's environment, else the user environment in the registry (for a
process started before it was set), else a keys file: the dotenv file whose path is the one line of the
git-ignored eia_key_path.txt in the repository root, else the Alpaca keys file named by
alpaca_keys_path.txt (hfd.alpaca). Only this one name is read from either file, at run time, and
nothing is copied. EIA's API takes the key only as the
api_key query parameter, so the key goes into the URL of each request to api.eia.gov and nowhere else.
URLs and error messages are scrubbed before anything is logged, the fetch log names only the route,
and the stored copy keeps only month, state, sector, sales and units. The key is never printed, logged
or written.

Requests: EIA returns at most 5,000 rows a request, so the months are asked for in 5-year blocks of at
most 3,120 rows. Calls are at least a second apart (EIA asks API users to stay under about 9,000
requests an hour and 5 a second). In the weekly download after a pass, HTTP 429 and server errors are
retried with back-off, following Retry-After when given; an attempt at the match test sends each
request once. Requests carry the generic User-Agent of hfd.sources.

Store (data/raw/public/eia, never committed): retail_sales_api.csv holds the rows of the last good
download; api_match_result.json holds the match test's result; api_match_attempts.json lists every
attempt at the test (time, how it ran, outcome, number of requests, a short reason without the key or
any URL); reference/ keeps a copy of the file the rule compares against.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import alpaca as AL
from . import sources as S
from .paths import ROOT

RULE_ID = "eia-api-match-v1"
KEYS_PATH_FILE = ROOT / "eia_key_path.txt"   # git-ignored; one line: the path of a dotenv file with EIA_API_KEY
API_URL = "https://api.eia.gov/v2/electricity/retail-sales/data/"
ROUTE = "electricity/retail-sales"
KEY_VAR = "EIA_API_KEY"
STATES = ("AK", "AL", "AR", "AZ", "CA", "CO", "CT", "DC", "DE", "FL", "GA", "HI", "IA", "ID", "IL", "IN", "KS",
          "KY", "LA", "MA", "MD", "ME", "MI", "MN", "MO", "MS", "MT", "NC", "ND", "NE", "NH", "NJ", "NM", "NV",
          "NY", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VA", "VT", "WA", "WI", "WV", "WY")
US, SECTOR = "US", "ALL"                 # the API's own US row (information only) and all sectors
UNITS = "million kilowatt hours"
# labels of that unit, compared without case, spaces, hyphens or underscores (docs/eia_api_rule.md)
UNIT_LABELS = frozenset({"millionkilowatthours", "millionkwh", "gigawatthours", "gwh"})
MWH_PER_UNIT = 1000.0                    # 1 million kWh = 1,000 MWh, the file's unit
FIRST_MONTH = "2010-01"
WINDOW = ("2010-01", "2026-09")          # the stored file's span: the months the rule compares
FINAL_TOL, PRELIM_TOL = 0.001, 0.02      # M2 (months the file marks Final), M3 (Preliminary)
REFERENCE_SHA256 = "ac60d38ab6d0ab28093b123e11a696f3f62ecb8d68d3adcba000f797ef6a3ed6"
BLOCK_YEARS = 5                          # 52 rows a month x 60 months = 3,120 rows, under the cap
ROW_CAP = 5000
MIN_INTERVAL = 1.0                       # seconds between calls
MAX_RETRIES = 4
FILE_NAME = "sales_revenue.xlsx"
STORE_FILE = "retail_sales_api.csv"
RESULT_FILE = "api_match_result.json"
ATTEMPTS_FILE = "api_match_attempts.json"
REFERENCE_DIR = "reference"
FETCH_KEY = "eia_api"                    # its key in fetch_log.json
ATTEMPT_KEY = "eia_api_match"            # the last attempt at the match test in fetch_log.json
WEEKLY, BY_HAND = "weekly refresh", "by hand"   # how an attempt ran
VIA_API = "EIA API v2 (electricity/retail-sales)"
VIA_FILE = "EIA-861M file (sales_revenue.xlsx)"
NO_KEY = f"{KEY_VAR} is not set (README, 'EIA key')"
STORE_COLS = ["period", "stateid", "sectorid", "sales", "units"]
USER_ENV = AL.user_env                   # the registry lookup (tests replace it)

assert len(set(STATES)) == 51 and US not in STATES


class EIAError(RuntimeError):
    """A failed EIA API request. Its message never contains the key."""


# ---------------------------------------------------------------------------------------------
# key: lookup and scrubbing (the value leaves this module only in the api_key parameter)
# ---------------------------------------------------------------------------------------------

def _key_from_file(name: str) -> str | None:
    """The key from a keys file, read now: the file named in eia_key_path.txt, else the Alpaca keys file
    named in alpaca_keys_path.txt. Only EIA_API_KEY is read from either."""
    for setting in (KEYS_PATH_FILE, AL.KEYS_PATH_FILE):
        value = AL.read_keys_file(AL.keys_file_path(setting), names=(KEY_VAR,)).get(name)
        if value:
            return value
    return None


def key_lookup(env=None, reg=None, kf=None) -> tuple[str | None, str]:
    """(key or None, where it was found): this process's environment, then the user environment in the
    registry, then the keys file. Only the caller gets the value."""
    env = os.environ if env is None else env
    reg = USER_ENV if reg is None else reg
    kf = _key_from_file if kf is None else kf
    return AL._lookup(KEY_VAR, env, reg, kf)


def key_status(env=None, reg=None, kf=None) -> str:
    """Where the key was found ('process environment', 'user environment (registry)', 'keys file' or
    'not set'), never its value."""
    return key_lookup(env, reg, kf)[1]


def load_key(env=None, reg=None, kf=None) -> str | None:
    return key_lookup(env, reg, kf)[0]


_KEY_PARAM = re.compile(r"(api_key=)[^&\s'\"<>)]+", re.IGNORECASE)


def scrub(text, key: str | None = None) -> str:
    """text without the key: the value itself and any api_key=... URL parameter are replaced."""
    text = AL.scrub(str(text), (key,) if key else ())
    return _KEY_PARAM.sub(r"\1[redacted]", text)


# ---------------------------------------------------------------------------------------------
# client
# ---------------------------------------------------------------------------------------------

def _retry_wait(r, attempt: int) -> float:
    try:
        return min(60.0, max(1.0, float(r.headers.get("Retry-After"))))
    except (TypeError, ValueError):
        return min(60.0, 2.0 ** (attempt + 1))


class Client:
    """Requests to the retail-sales route with rate limiting and retries. `session` (requests-like),
    `sleep` and `clock` can be replaced in tests; nothing here needs the network until get() is called."""

    def __init__(self, key: str, session=None, min_interval: float = MIN_INTERVAL, max_retries: int = MAX_RETRIES,
                 sleep=time.sleep, clock=time.monotonic):
        if not key:
            raise ValueError(NO_KEY)
        self._key = str(key)
        self._session = session
        self.min_interval, self.max_retries = min_interval, max_retries
        self._sleep, self._clock = sleep, clock
        self._last_call = None
        self.calls = 0

    def __repr__(self) -> str:                    # never shows the key
        return f"eia_api.Client(calls={self.calls})"

    def _wait_turn(self) -> None:
        if self._last_call is not None:
            gap = self._clock() - self._last_call
            if gap < self.min_interval:
                self._sleep(self.min_interval - gap)
        self._last_call = self._clock()

    def get(self, params: list[tuple[str, str]]) -> dict:
        """One request (the key is added here, as EIA's api_key parameter). HTTP 429, server errors,
        network errors and non-JSON answers are retried; other HTTP errors and answers without a
        `response` raise EIAError at once. Every message is scrubbed of the key."""
        params = list(params)
        if any(str(k).lower() == "api_key" for k, _ in params):
            raise ValueError("the client adds the key itself")
        if self._session is None:
            import requests
            self._session = requests.Session()
        err = "no attempt"
        for attempt in range(self.max_retries + 1):
            self._wait_turn()
            self.calls += 1
            wait = min(60.0, 2.0 ** (attempt + 1))
            try:
                r = self._session.get(API_URL, params=[("api_key", self._key)] + params,
                                      headers={"User-Agent": S.USER_AGENT, "Accept": "application/json"}, timeout=60)
            except Exception as exc:                  # network errors, timeouts (their text may hold the URL)
                err = scrub(f"{type(exc).__name__}: {exc}", self._key)[:300]
            else:
                if r.status_code == 200:
                    try:
                        js = r.json()
                    except ValueError:
                        err = "the answer was not JSON"
                    else:
                        if isinstance(js, dict) and isinstance(js.get("response"), dict):
                            return js
                        raise EIAError(scrub(f"no data in the answer: {str(js)[:300]}", self._key))
                elif r.status_code == 429 or r.status_code >= 500:
                    err, wait = f"HTTP {r.status_code}", _retry_wait(r, attempt)
                else:
                    raise EIAError(scrub(f"HTTP {r.status_code}: {r.text[:300]}", self._key))
            if attempt < self.max_retries:
                self._sleep(wait)
        n = self.max_retries + 1
        raise EIAError(f"gave up after {n} attempt{'s' if n != 1 else ''}: {err}")


# ---------------------------------------------------------------------------------------------
# download and parse
# ---------------------------------------------------------------------------------------------

def blocks(first: str = FIRST_MONTH, today=None) -> list[tuple[str, str]]:
    """The month ranges asked for: 5-year blocks from `first` to December of the current year."""
    today = pd.Timestamp(today) if today is not None else pd.Timestamp(datetime.now(timezone.utc).date())
    y0, out = int(first[:4]), []
    for y in range(y0, today.year + 1, BLOCK_YEARS):
        out.append((first if y == y0 else f"{y}-01", f"{min(y + BLOCK_YEARS - 1, today.year)}-12"))
    return out


def block_params(start: str, end: str) -> list[tuple[str, str]]:
    """Query parameters of one block, without the key: monthly all-sector sales of the 50 states, DC
    and the US row, sorted by month and state."""
    p = [("frequency", "monthly"), ("data[0]", "sales"), ("facets[sectorid][]", SECTOR)]
    p += [("facets[stateid][]", s) for s in STATES + (US,)]
    p += [("start", start), ("end", end), ("sort[0][column]", "period"), ("sort[0][direction]", "asc"),
          ("sort[1][column]", "stateid"), ("sort[1][direction]", "asc"), ("offset", "0"), ("length", str(ROW_CAP))]
    return p


def _text(v):
    return None if v is None or (isinstance(v, float) and np.isnan(v)) else str(v).strip()


def tidy(df: pd.DataFrame) -> pd.DataFrame:
    """The stored columns in a fixed form: text columns stripped, sales numeric (anything else -> NaN),
    sorted by month and state."""
    df = df.reindex(columns=STORE_COLS).copy()
    for c in ("period", "stateid", "sectorid", "units"):
        df[c] = df[c].map(_text).astype(object)
    df["sales"] = pd.to_numeric(df["sales"], errors="coerce").astype(float)
    return df.sort_values(["period", "stateid"], kind="stable").reset_index(drop=True)


def fetch_rows(client: Client, first: str = FIRST_MONTH, today=None) -> pd.DataFrame:
    """Every month from `first`, as long rows (period, stateid, sectorid, sales in million kWh, units).
    A block whose answer reports more rows than it returned raises EIAError."""
    rows = []
    for start, end in blocks(first, today):
        resp = client.get(block_params(start, end))["response"]
        data = resp.get("data") or []
        try:
            total = int(resp.get("total", len(data)))
        except (TypeError, ValueError):
            total = len(data)
        if total > len(data):
            raise EIAError(f"months {start} to {end}: the API reports {total} rows but returned {len(data)}")
        for d in data:
            rows.append({"period": d.get("period"), "stateid": d.get("stateid"), "sectorid": d.get("sectorid"),
                         "sales": d.get("sales"), "units": d.get("sales-units")})
    return tidy(pd.DataFrame(rows, columns=STORE_COLS))


def units_ok(labels) -> bool:
    """Every label names million kilowatt hours (compared without case, spaces, hyphens or underscores)."""
    labels = list(labels)
    return bool(labels) and all(re.sub(r"[\s\-_]", "", str(u).lower()) in UNIT_LABELS for u in labels)


def check_rows(df: pd.DataFrame) -> list[str]:
    """What is wrong with a download ([] when it may replace the stored copy): units, sector, month
    format, duplicate or unknown rows, a month without a number for each of the 51 states, negative
    sales."""
    if df.empty:
        return ["no rows"]
    out = []
    units = sorted({str(u) for u in df["units"]})
    if not units_ok(units):
        out.append(f"units {units}, not {UNITS}")
    sectors = sorted({str(s) for s in df["sectorid"]})
    if sectors != [SECTOR]:
        out.append(f"sectors {sectors}, not ['{SECTOR}']")
    per = df["period"].astype(str)
    if not per.str.fullmatch(r"\d{4}-(0[1-9]|1[0-2])").all():
        return out + ["months that are not YYYY-MM"]
    if df.duplicated(["period", "stateid"]).any():
        out.append("more than one row for a month and state")
    other = sorted({str(s) for s in df["stateid"]} - set(STATES) - {US})
    if other:
        out.append(f"unexpected states {other[:5]}")
    st = df[df["stateid"].isin(STATES) & df["sales"].notna()]
    n = st.groupby("period")["stateid"].nunique()
    months = pd.period_range(per.min(), per.max(), freq="M").strftime("%Y-%m")
    short = [m for m in months if n.get(m, 0) < len(STATES)]
    if short:
        out.append(f"{len(short)} months without a number for each of the 51 states "
                   f"({', '.join(short[:3])}{', ...' if len(short) > 3 else ''})")
    if (df["sales"] < 0).any():
        out.append("negative sales")
    return out


def _month_end(periods) -> pd.DatetimeIndex:
    """'YYYY-MM' -> month-end dates, the index parse_eia_861m gives."""
    return pd.DatetimeIndex(pd.to_datetime([f"{p}-01" for p in periods])).to_period("M").to_timestamp("M")


def us_total_mwh(df: pd.DataFrame) -> pd.Series:
    """US sales in MWh by month: the sum over the 50 states and DC, a month only when all 51 have a
    number (the file side's definition, hfd.sources.parse_eia_861m); index = month end."""
    st = df[df["stateid"].isin(STATES)]
    g = st.groupby("period")["sales"]
    s = g.sum(min_count=1).where(g.count() == len(STATES))
    return pd.Series(s.to_numpy(dtype=float) * MWH_PER_UNIT, index=_month_end(s.index), name="ELEC_SALES_MWH").sort_index()


def us_row_mwh(df: pd.DataFrame) -> pd.Series:
    """The API's own US row in MWh (information only)."""
    u = df[df["stateid"] == US].set_index("period")["sales"]
    return pd.Series(u.to_numpy(dtype=float) * MWH_PER_UNIT, index=_month_end(u.index), name="US_ROW_MWH").sort_index()


# ---------------------------------------------------------------------------------------------
# store and result (data/raw/public/eia)
# ---------------------------------------------------------------------------------------------

def store_path(raw) -> Path:
    return Path(raw) / "eia" / STORE_FILE


def result_path(raw) -> Path:
    return Path(raw) / "eia" / RESULT_FILE


def rows_csv(df: pd.DataFrame) -> bytes:
    return tidy(df).to_csv(index=False, lineterminator="\n").encode("utf-8")


def save_rows(df: pd.DataFrame, path) -> str:
    """Write the rows (only the stored columns) atomically: 'updated' or 'unchanged'."""
    path, data = Path(path), rows_csv(df)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_bytes() == data:
        return "unchanged"
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(path)
    return "updated"


def load_rows(path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype={"period": str, "stateid": str, "sectorid": str, "units": str},
                     keep_default_na=False, na_values={"sales": [""]})
    return tidy(df)


def load_result(raw) -> dict | None:
    p = result_path(raw)
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except (OSError, ValueError):
        return None


def _day(res: dict) -> str:
    return str(res.get("run_utc") or "")[:10] or "an unknown date"


def reference_file(raw, sha: str = REFERENCE_SHA256) -> Path:
    """The EIA-861M file the rule compares against, found by its SHA-256: the stored copy, else a copy in
    eia/reference/. FileNotFoundError when neither has that hash."""
    eia = Path(raw) / "eia"
    for p in [eia / FILE_NAME] + sorted((eia / REFERENCE_DIR).glob("*.xlsx")):
        if p.is_file() and S.sha256(p) == sha:
            return p
    raise FileNotFoundError(f"no EIA-861M file with the SHA-256 the rule names ({sha[:8]}...) in {eia} "
                            f"or {eia / REFERENCE_DIR}")


# ---------------------------------------------------------------------------------------------
# the match test (docs/eia_api_rule.md)
# ---------------------------------------------------------------------------------------------

def _num(x):
    return None if x is None or not np.isfinite(x) else float(x)


def match(file_sales: pd.Series, status: pd.Series, rows: pd.DataFrame, window=WINDOW) -> dict:
    """The three criteria of eia-api-match-v1. file_sales: the file's US sales in MWh (month end);
    status: the file's Data Status by month; rows: the API download (fetch_rows)."""
    keys = pd.period_range(window[0], window[1], freq="M").strftime("%Y-%m")
    ends = _month_end(keys)
    api = us_total_mwh(rows).reindex(ends).to_numpy(dtype=float)
    fil = file_sales.reindex(ends).to_numpy(dtype=float)
    final = (status.reindex(ends).astype(object) == "Final").to_numpy()
    units = sorted({str(u) for u in rows["units"]}) if len(rows) else []
    api_missing = [k for k, v in zip(keys, api) if not np.isfinite(v)]
    file_missing = [k for k, v in zip(keys, fil) if not np.isfinite(v)]
    m1 = units_ok(units) and not api_missing and not file_missing
    with np.errstate(divide="ignore", invalid="ignore"):
        rel = pd.Series(api / fil - 1.0, index=keys)

    def band(mask, tol) -> dict:
        r = rel[mask]
        outside = [k for k, v in r.items() if not (np.isfinite(v) and abs(v) <= tol)]
        a = r.abs()
        return {"passed": bool(len(r) > 0 and not outside), "months": int(len(r)), "tolerance": tol,
                "max_abs_rel_diff": _num(a.max()) if a.notna().any() else None,
                "month_of_max": str(a.idxmax()) if a.notna().any() else None, "months_outside": outside}

    m2, m3 = band(final, FINAL_TOL), band(~final, PRELIM_TOL)
    m3["by_month"] = {k: _num(v) for k, v in rel[~final].items()}
    full = us_total_mwh(rows).dropna() if len(rows) else pd.Series(dtype=float)
    us, ss = us_row_mwh(rows), us_total_mwh(rows)
    common = us.index.intersection(ss.dropna().index)
    us_diff = (us[common] / ss[common] - 1.0).abs() if len(common) else pd.Series(dtype=float)
    return {
        "rule": RULE_ID, "passed": bool(m1 and m2["passed"] and m3["passed"]), "window": list(window),
        "M1": {"passed": bool(m1), "months": int(len(keys)), "units": units, "months_missing_in_api": api_missing,
               "months_missing_in_file": file_missing},
        "M2": m2, "M3": m3,
        "info": {"api_rows": int(len(rows)),
                 "api_first_month": full.index.min().strftime("%Y-%m") if len(full) else None,
                 "api_last_month": full.index.max().strftime("%Y-%m") if len(full) else None,
                 "api_months_after_window": [d.strftime("%Y-%m") for d in full.index if d > ends[-1]],
                 "us_row_vs_state_sum_max_abs_rel_diff": _num(us_diff.max()) if us_diff.notna().any() else None,
                 "us_row_months_compared": int(len(common))},
    }


def run_match(raw, client: Client, today=None, log=print, sha: str = REFERENCE_SHA256) -> dict:
    """Run the test once: download the API rows, compare them with the reference file, save the rows
    and the result. Refuses when a result exists. Download errors raise (no result is written)."""
    raw = Path(raw)
    if result_path(raw).exists():
        raise FileExistsError(f"the match test has run already ({result_path(raw).name}); it runs once")
    ref = reference_file(raw, sha)
    file_sales, status = S.parse_eia_861m(ref), S.parse_eia_861m_status(ref)
    log(f"reference: {ref.name} (SHA-256 {sha[:8]}...), {int(file_sales.notna().sum())} months to "
        f"{file_sales.dropna().index.max():%Y-%m}")
    rows = fetch_rows(client, today=today)
    log(f"API: {len(rows)} rows in {client.calls} requests")
    res = match(file_sales, status, rows)
    res.update(run_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"), reference_sha256=sha,
               requests=int(client.calls), download_problems=check_rows(rows))
    save_rows(rows, store_path(raw))
    p = result_path(raw)
    tmp = p.with_suffix(".part")
    tmp.write_text(json.dumps(res, indent=1), encoding="utf-8")
    tmp.replace(p)
    return res


def summary(res: dict) -> list[str]:
    """Plain lines for the script and the report."""
    def pct(x):
        return "n/a" if x is None else f"{100 * x:.4f}%"
    m1, m2, m3, info = res["M1"], res["M2"], res["M3"], res["info"]
    lines = [f"rule {res['rule']}, run {_day(res)}: {'PASSED' if res['passed'] else 'FAILED'}",
             f"  M1 coverage and units: {'pass' if m1['passed'] else 'FAIL'} ({m1['months']} months; units {m1['units']}; "
             f"missing in the API: {m1['months_missing_in_api'][:6] or 'none'})",
             f"  M2 final months: {'pass' if m2['passed'] else 'FAIL'} ({m2['months']} months, largest |diff| "
             f"{pct(m2['max_abs_rel_diff'])} in {m2['month_of_max']}, bar {pct(m2['tolerance'])}; outside: "
             f"{m2['months_outside'][:6] or 'none'})",
             f"  M3 preliminary months: {'pass' if m3['passed'] else 'FAIL'} ({m3['months']} months, largest |diff| "
             f"{pct(m3['max_abs_rel_diff'])} in {m3['month_of_max']}, bar {pct(m3['tolerance'])}; outside: "
             f"{m3['months_outside'][:6] or 'none'})"]
    lines += [f"    {k}: {pct(v)}" for k, v in m3.get("by_month", {}).items()]
    lines.append(f"  API months {info['api_first_month']} to {info['api_last_month']} "
                 f"(after the window: {info['api_months_after_window'] or 'none'}); US row vs the state sum, "
                 f"largest |diff| {pct(info['us_row_vs_state_sum_max_abs_rel_diff'])}")
    return lines


# ---------------------------------------------------------------------------------------------
# attempts at the match test (docs/eia_api_rule.md, "Weekly retry")
# ---------------------------------------------------------------------------------------------

_URL = re.compile(r"(?i)\b(?:https?://|www\.)[^\s\"'<>]*|/[^\s\"'<>]*\?[^\s\"'<>]*")
_TAG = re.compile(r"<[^<>]{0,300}>")
_TITLE = re.compile(r"(?is)<title>\s*([^<]{1,80}?)\s*</title>")
_CODE = re.compile(r"\"code\"\s*:\s*\"([A-Za-z_]{3,40})\"")


def plain(text, key: str | None = None, limit: int = 200) -> str:
    """text for a log or a record: without the key, URLs (any address, or a path with a query) and HTML
    tags, on one line, at most `limit` characters."""
    t = _URL.sub("[url]", scrub(str(text), key))
    t = _TAG.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()[:limit]


def no_result_reason(exc: BaseException, key: str | None = None) -> str:
    """Why an attempt gave no result, in a few words: 'refused: HTTP 403 (Access Denied)' when the server
    refused a request (with the page title or the API's error code, when there is one), else
    'error: <type>: <message>'. Never the key or a URL."""
    text = str(exc)
    m = re.match(r"HTTP (4\d\d)\b", text)
    if isinstance(exc, EIAError) and m:
        t, code = _TITLE.search(text), _CODE.search(text)
        what = plain(t.group(1), key, 60) if t else (code.group(1) if code else "")
        return f"refused: HTTP {m.group(1)}" + (f" ({what})" if what else "")
    return "error: " + plain(f"{type(exc).__name__}: {text}", key)


def criteria_line(res: dict) -> str:
    """'M1 pass, M2 FAIL (3 months), M3 pass': the criteria of a result in a few words."""
    out = []
    for name, field in (("M1", "months_missing_in_api"), ("M2", "months_outside"), ("M3", "months_outside")):
        r = res[name]
        n = len(r.get(field) or [])
        out.append(f"{name} {'pass' if r['passed'] else 'FAIL'}"
                   + (f" ({n} month{'s' if n != 1 else ''})" if not r["passed"] and n else ""))
    return ", ".join(out)


def attempts_path(raw) -> Path:
    return Path(raw) / "eia" / ATTEMPTS_FILE


def _read_attempts(p: Path) -> list | None:
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, list) else None


def load_attempts(raw) -> list[dict]:
    """Every recorded attempt at the match test, oldest first ([] when there is none, or the file cannot
    be read)."""
    p = attempts_path(raw)
    return (_read_attempts(p) or []) if p.exists() else []


def record_attempt(raw, rec: dict) -> None:
    """Add one attempt to the attempts file, atomically. A file that cannot be read is moved aside
    (.unreadable), never overwritten."""
    p = attempts_path(raw)
    p.parent.mkdir(parents=True, exist_ok=True)
    old: list = []
    if p.exists():
        old = _read_attempts(p)
        if old is None:
            p.replace(p.with_suffix(".unreadable"))
            old = []
    tmp = p.with_suffix(".part")
    tmp.write_text(json.dumps(old + [rec], indent=1), encoding="utf-8")
    tmp.replace(p)


def attempt_match(raw, key: str, how: str = WEEKLY, session=None, today=None, log=print,
                  sha: str = REFERENCE_SHA256, sleep=time.sleep, clock=time.monotonic) -> dict:
    """One attempt at the match test (docs/eia_api_rule.md, 'Weekly retry'). Each request is sent once:
    the first refusal or error ends the attempt. The attempt is recorded (api_match_attempts.json) and
    returned. Outcome 'pass' (exit 0) or 'fail' (exit 1): run_match saved the result and the rows.
    Outcome 'no result' (exit 2: refused, or a download or parse error): nothing else is written, so a
    later run tries again. FileExistsError when a result exists."""
    raw = Path(raw)
    if result_path(raw).exists():
        raise FileExistsError(f"the match test has a result already ({RESULT_FILE}); no more attempts")
    client = Client(key, session=session, max_retries=0, sleep=sleep, clock=clock)
    rec = {"utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "how": how, "rule": RULE_ID}
    try:
        res = run_match(raw, client, today=today, log=log, sha=sha)
    except Exception as exc:                          # no result: only this record is written
        rec.update(outcome="no result", exit=2, requests=int(client.calls), reason=no_result_reason(exc, key))
    else:
        rec.update(outcome="pass" if res["passed"] else "fail", exit=0 if res["passed"] else 1,
                   requests=int(res["requests"]), reason=criteria_line(res))
    record_attempt(raw, rec)
    return rec


_ATTEMPT_STATUS = {"pass": "passed", "fail": "failed", "no result": "no result"}


def attempt_entry(rec: dict) -> dict:
    """The fetch-log entry of an attempt: the route and the outcome, never a URL."""
    return {"route": ROUTE, "fetched_utc": rec["utc"], "status": _ATTEMPT_STATUS[rec["outcome"]],
            **{k: rec[k] for k in ("outcome", "exit", "requests", "reason", "how", "rule")}}


def stored_entry(raw, rec: dict) -> dict:
    """{FETCH_KEY: entry} for the API copy that a passing attempt stored, as the weekly download would
    log it (the build takes the source's date from it)."""
    store = store_path(raw)
    rows = load_rows(store)
    return {FETCH_KEY: {"url": API_URL, "route": ROUTE, "path": str(store), "fetched_utc": rec["utc"], "status": "updated",
                        "rows": int(len(rows)), "first": str(rows["period"].min()), "last": str(rows["period"].max()),
                        "sha256": S.sha256(store), "requests": int(rec["requests"]), "note": "downloaded by the match test"}}


# ---------------------------------------------------------------------------------------------
# the refresh and the build
# ---------------------------------------------------------------------------------------------

def refresh_step(raw, today=None, log=print, env=None, reg=None, kf=None, session=None,
                 sha: str = REFERENCE_SHA256, sleep=time.sleep, clock=time.monotonic) -> tuple[bool, dict]:
    """The electricity part of a refresh, run before the other downloads (scripts/refresh_data.py).
    Returns (skip the EIA-861M file download?, fetch-log entries).

    - No result yet: with a key, one attempt at the match test (attempt_match). A pass switches to the
      API in this run (the attempt's rows are the stored copy); a fail keeps the file for good; no
      result keeps the file, and the next refresh tries again. Without a key there is no attempt.
    - Passed before: with a key, the weekly API download (refresh); without one, the stored API copy
      stays in use (the file is downloaded as before).
    - Failed before: the file, and no request to the API.
    """
    raw = Path(raw)
    res = load_result(raw)
    key, where = key_lookup(env, reg, kf)
    use_file = "the EIA-861M file is used (a failed download keeps the previous copy)"
    if res is None:
        if key is None:
            log(f"  eia api: no attempt at the match test ({NO_KEY}); {use_file}")
            return False, {}
        log(f"  eia api: the match test has no result yet: one attempt, each request sent once (key from the {where})")
        rec = attempt_match(raw, key, WEEKLY, session=session, today=today, log=lambda m: log(f"  eia api: {m}"),
                            sha=sha, sleep=sleep, clock=clock)
        entries = {ATTEMPT_KEY: attempt_entry(rec)}
        if rec["outcome"] == "pass":
            entries.update(stored_entry(raw, rec))
            e = entries[FETCH_KEY]
            log(f"  eia api: match test PASSED ({rec['reason']}); electricity sales come from the API from this run "
                f"on (months {e['first']} to {e['last']}); the EIA-861M file is not downloaded")
            return True, entries
        if rec["outcome"] == "fail":
            log(f"  eia api: match test FAILED ({rec['reason']}); no more attempts; {use_file}")
        else:
            n = rec["requests"]
            log(f"  eia api: no result ({rec['reason']}; {n} request{'s' if n != 1 else ''}); {use_file}; "
                "the next refresh tries again")
        return False, entries
    if not res.get("passed"):
        log(f"  eia api: not used: the match test of {_day(res)} failed (docs/eia_api_rule.md); {use_file}")
        return False, {}
    if key is None:
        why = f"not used: {NO_KEY}"
        if store_path(raw).exists():
            log(f"  eia api: {why}; the stored API copy stays in use")
            return False, not_refreshed(raw, why)
        log(f"  eia api: {why}; no API copy is stored, so {use_file}")
        return False, {}
    return True, refresh(raw, client=Client(key, session=session, sleep=sleep, clock=clock), today=today, log=log)


def use_api(raw, env=None, reg=None, kf=None) -> tuple[bool, str]:
    """(download from the API?, why): only with a key and after the match test has passed."""
    res = load_result(raw)
    if res is not None and not res.get("passed"):
        return False, f"not used: the match test of {_day(res)} failed (docs/eia_api_rule.md)"
    where = key_status(env, reg, kf)
    if where == "not set":
        return False, f"not used: {NO_KEY}"
    if res is None:
        return False, ("not used: the key is set, but the match test has no result yet (each refresh makes "
                       "one attempt; docs/eia_api_rule.md)")
    return True, f"used: the match test passed on {_day(res)}; key from the {where}"


def api_copy_in_use(raw) -> bool:
    """The build uses the API copy: the match test passed and a copy is stored."""
    res = load_result(raw)
    return bool(res and res.get("passed")) and store_path(raw).exists()


def _entry(raw) -> dict:
    return {"url": API_URL, "route": ROUTE, "path": str(store_path(raw)),
            "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def not_refreshed(raw, why: str) -> dict:
    """The fetch-log entry of a run that kept the stored API copy without asking the API (no key)."""
    return {FETCH_KEY: {**_entry(raw), "status": "failed", "error": f"not refreshed: {why}", "kept_previous": True}}


def refresh(raw, client: Client | None = None, today=None, log=print, env=None, reg=None, kf=None) -> dict:
    """The weekly step after a pass: download every month from 2010-01, check the rows, and replace the
    stored copy only with a good download. Returns {FETCH_KEY: fetch-log entry}; the entry names the
    route, never a URL with the key."""
    store, entry, key = store_path(raw), _entry(raw), getattr(client, "_key", None)
    try:
        if client is None:
            key = load_key(env, reg, kf)
            if key is None:
                raise EIAError(NO_KEY)
            client = Client(key)
        rows = fetch_rows(client, today=today)
        problems = check_rows(rows)
        if problems:
            entry.update(status="failed", error="download rejected: " + "; ".join(problems), kept_previous=store.exists())
        else:
            entry.update(status=save_rows(rows, store), rows=int(len(rows)), first=str(rows["period"].min()),
                         last=str(rows["period"].max()), sha256=S.sha256(store), requests=int(client.calls))
    except Exception as exc:                          # the build goes on with the stored copy
        entry.update(status="failed", error=scrub(f"{type(exc).__name__}: {exc}", key)[:300], kept_previous=store.exists())
    if entry["status"] == "failed":
        log(f"  eia api: failed ({entry['error']}); {'stored copy kept' if entry['kept_previous'] else 'no stored copy'}")
    else:
        log(f"  eia api: {entry['status']} (months {entry['first']} to {entry['last']}, {entry['requests']} requests)")
    return {FETCH_KEY: entry}


def electricity_sales(raw) -> tuple[pd.Series, dict]:
    """The series the build uses, and where it came from: the API copy once the match test has passed,
    else the EIA-861M file. The info also lists every attempt at the match test (for the manifest)."""
    raw = Path(raw)
    res, store, attempts = load_result(raw), store_path(raw), load_attempts(raw)
    if res and res.get("passed") and store.exists():
        return us_total_mwh(load_rows(store)), {
            "via": VIA_API, "path": store, "fetch_key": FETCH_KEY, "rule": RULE_ID, "attempts": attempts,
            "note": f"EIA API: the match test ({RULE_ID}) passed on {_day(res)}"}
    if res is None:
        why = "the EIA API match test has no result yet"
    elif not res.get("passed"):
        why = f"the EIA API match test of {_day(res)} failed"
    else:
        why = "the EIA API match test passed, but no API copy is stored yet"
    path = raw / "eia" / FILE_NAME
    return S.parse_eia_861m(path), {"via": VIA_FILE, "path": path, "fetch_key": "eia_861m", "rule": RULE_ID,
                                    "attempts": attempts, "note": f"EIA-861M file: {why}"}


__all__ = ["Client", "EIAError", "key_lookup", "key_status", "load_key", "scrub", "blocks", "block_params",
           "fetch_rows", "units_ok", "check_rows", "us_total_mwh", "us_row_mwh", "tidy", "save_rows", "load_rows",
           "store_path", "result_path", "load_result", "reference_file", "match", "run_match", "summary",
           "plain", "no_result_reason", "criteria_line", "attempts_path", "load_attempts", "record_attempt",
           "attempt_match", "attempt_entry", "stored_entry", "refresh_step",
           "use_api", "api_copy_in_use", "not_refreshed", "refresh", "electricity_sales", "RULE_ID", "API_URL",
           "KEY_VAR", "STATES", "UNITS", "WINDOW", "FINAL_TOL", "PRELIM_TOL", "REFERENCE_SHA256", "ATTEMPT_KEY",
           "WEEKLY", "BY_HAND"]
