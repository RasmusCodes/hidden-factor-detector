"""Alpaca Market Data: daily prices that continue the frozen Yahoo series after 2026-11-12.

The S&P 500 stock panel and SPY / IWF / IWD came from Yahoo, whose robots.txt disallows scripts, so they
stop at the cache date. Alpaca's free market data serves daily bars of US-listed stocks and ETFs. Whether
Alpaca may continue the Yahoo series is decided once per data feed, by the overlap test fixed in
docs/alpaca_overlap_rule.md (scripts/alpaca_overlap_test.py, hfd.overlap). Until that test has passed
for the configured feed, the refresh downloads nothing from Alpaca and the series stay at 2026-11-12.

Feed: HFD_ALPACA_FEED, 'iex' (the default) or 'sip'. A paper-only Alpaca account is entitled to IEX
data only (the trades of one exchange: the close is the last IEX trade of the session, not the official
close); a full account's Basic plan includes the consolidated SIP feed. The feed never changes by
itself: any other value stops the Alpaca step, every request names the feed, and the overlap result and
the stored returns are kept per feed, so data of one feed is never used under the other.

Limits this module respects: at most 200 calls a minute (it waits 0.35 s between calls and backs off on
HTTP 429 and server errors), and no SIP data from the latest 15 minutes (`end` is always at least 16
minutes in the past, for both feeds). It asks only for completed sessions: before 20:00 New York time,
the latest day requested is the previous trading day.

Keys: the user's Alpaca key pair, APCA_API_KEY_ID and APCA_API_SECRET_KEY (README, "Alpaca keys"). Each is
read from this process's environment, else from the user's environment in the registry
(HKCU\\Environment), because a process started before the user set them (an open app, a scheduled task)
does not have them in its environment, else from a keys file: a dotenv file whose path is the one line
of the git-ignored setting file alpaca_keys_path.txt in the repository root. Only those two names are
read from the keys file, at run time; nothing is copied. The values go only into the two request
headers sent to data.alpaca.markets. They are never printed, logged or written, and they are removed
from any error message; statuses name where a key was found, never its value or the file's location.

Store (data/raw/local/alpaca, never committed): returns_<feed>.parquet holds daily close-to-close
returns from `adjustment=all` bars (splits, dividends and spin-offs), one column per ticker in the
panel's convention (BRK-B, not BRK.B); overlap_result_<feed>.json the test result; fetch_log.json
records each refresh with its feed. Each refresh downloads the last 10 NYSE days again and records how
much they moved. spinoff_returns_<feed>.parquet holds Alpaca's all-adjusted returns on the frozen
panel's spin-off days (docs/spinoff_days.md, scripts/find_spinoff_days.py, hfd.spinoffs).
adjustment_flags_<feed>.parquet holds the days the weekly adjustment check flagged, and fetch_log.json
records each check under alpaca_adjustment_check (hfd.adjcheck, docs/alpaca_adjustment_check.md): the
build uses Alpaca days after 2026-11-12 only once that check has covered them.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import sources as S
from .overlap import FEEDS, RULE_IDS, check_feed
from .paths import ROOT

BARS_URL = "https://data.alpaca.markets/v2/stocks/bars"
ACTIONS_URL = "https://data.alpaca.markets/v1/corporate-actions"   # spin-off reasons (docs/spinoff_days.md)
KEY_ID, KEY_SECRET = "APCA_API_KEY_ID", "APCA_API_SECRET_KEY"
KEYS_PATH_FILE = ROOT / "alpaca_keys_path.txt"   # git-ignored; one line: the path of a dotenv file with the keys
FEED_VAR, DEFAULT_FEED = "HFD_ALPACA_FEED", "iex"   # paper-only accounts are entitled to IEX data only
NO_KEYS = "not refreshed: the Alpaca keys are not set (APCA_API_KEY_ID, APCA_API_SECRET_KEY; README, 'Alpaca keys')"
MIN_INTERVAL = 0.35                        # seconds between calls: about 170 a minute, under the plan's 200
SIP_DELAY = timedelta(minutes=16)          # the Basic plan withholds the latest 15 minutes of SIP data
PAGE_LIMIT = 10_000                        # bars per page, counted over all symbols of a request
BATCH = 100                                # symbols per request
MAX_RETRIES = 5
REFETCH_DAYS = 10                          # NYSE days downloaded again on each refresh
CARRY_DAYS = 5                             # a close is carried over at most this many missing days
SESSION_FINAL_HOUR = 20                    # New York hour after which today's daily bar counts as final
ET = ZoneInfo("America/New_York")
FROZEN_END = pd.Timestamp("2026-11-12")    # last day of the Yahoo caches
SPLICE_START = pd.Timestamp("2026-11-13")
JOINER_FROM = pd.Timestamp("2015-12-31")   # names without Yahoo data: first return on 2016-01-04
JOINER_START_B1 = pd.Timestamp("2016-01-04")
JOINER_START_NO_B1 = pd.Timestamp("2026-01-02")
ETFS = ("SPY", "IWF", "IWD")
LOG_FILE = "fetch_log.json"
# The current company's first trading day under each joiner's ticker (docs/alpaca_adjustment_check.md,
# Addendum 1); None: it traded under the ticker before 2016. A joiner's history counts from the first
# session after this day: earlier bars belong to an earlier holder of the ticker or to a company it merged
# with (ROIV's history continues the SPAC it merged with). A joiner missing here keeps its days after
# 2026-11-12, but its history before 2026-11-13 is held back until a day is recorded.
LISTED: dict[str, str | None] = {"LNG": None, "RKT": "2020-08-06", "ROIV": "2021-10-01", "SN": "2023-07-31"}


def returns_file(feed: str) -> str:
    return f"returns_{check_feed(feed)}.parquet"


def result_file(feed: str) -> str:
    return f"overlap_result_{check_feed(feed)}.json"


class AlpacaError(RuntimeError):
    """A failed Alpaca request. Its message never contains a key."""


# ---------------------------------------------------------------------------------------------
# keys: presence and lookup (values never leave this module except in request headers)
# ---------------------------------------------------------------------------------------------

def user_env(name: str) -> str | None:
    """A user-scope environment variable from the registry (Windows), else None."""
    if os.name != "nt":
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            value, _ = winreg.QueryValueEx(k, name)
    except OSError:
        return None
    value = str(value).strip()
    return value or None


def _read_text(path: Path) -> str:
    raw = Path(path).read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):                # UTF-16 with a byte-order mark
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig", errors="replace")


def keys_file_path(setting: Path | None = None) -> Path | None:
    """The keys file named by the setting file (KEYS_PATH_FILE unless given): its first line that is not
    blank or a comment, quotes dropped, ~ and environment variables expanded, a relative path taken from
    the repository root. None without a setting."""
    setting = Path(KEYS_PATH_FILE if setting is None else setting)
    try:
        lines = _read_text(setting).splitlines()
    except (OSError, UnicodeError):
        return None
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        s = s.strip("\"'").strip()
        p = Path(os.path.expandvars(os.path.expanduser(s)))
        return p if p.is_absolute() else ROOT / p
    return None


def read_keys_file(path: Path | None, names=(KEY_ID, KEY_SECRET)) -> dict[str, str]:
    """The variables `names` (APCA_API_KEY_ID and APCA_API_SECRET_KEY unless given; hfd.eia_api asks for
    EIA_API_KEY alone) from a dotenv file: NAME=value lines, with `export`, quotes and comments allowed;
    the last definition wins. Every other line is skipped without keeping anything from it. A missing or
    unreadable file gives {}. Nothing is copied: the values go back to the caller only."""
    if path is None:
        return {}
    try:
        text = _read_text(path)
    except (OSError, UnicodeError):
        return {}
    out: dict[str, str] = {}
    for line in text.splitlines():
        s = re.sub(r"^export\s+", "", line.strip())
        name, eq, value = s.partition("=")
        name = name.strip()
        if not eq or name not in names:
            continue
        value = value.strip()
        if value[:1] in ("'", '"'):
            end = value.find(value[0], 1)
            value = value[1:end] if end > 0 else value[1:]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0]
        value = value.strip()
        if value:
            out[name] = value
    return out


def keys_file_env(name: str) -> str | None:
    """A key from the keys file of the setting file (read now, so a changed setting counts at once)."""
    return read_keys_file(keys_file_path()).get(name)


def keys_file_status(setting: Path | None = None) -> dict:
    """Whether a keys file is set up, exists, and which of the two key names it holds: names only, never
    a value or the file's location."""
    p = keys_file_path(setting)
    if p is None:
        return {"configured": False, "found": False, "names": []}
    found = p.is_file()
    have = read_keys_file(p) if found else {}
    return {"configured": True, "found": found, "names": [n for n in (KEY_ID, KEY_SECRET) if n in have]}


def _lookup(name: str, env, reg, kf=None) -> tuple[str | None, str]:
    v = (env.get(name) or "").strip()
    if v:
        return v, "process environment"
    v = reg(name)
    if v:
        return v, "user environment (registry)"
    if kf is not None:
        v = kf(name)
        if v:
            return v, "keys file"
    return None, "not set"


def key_status(env=None, reg=user_env, kf=None) -> dict[str, str]:
    """Where each key variable was found, never its value, e.g. {'APCA_API_KEY_ID': 'keys file', ...}.
    Lookup order: the process environment, the user environment (reg), the keys file (kf; default: the
    one named in KEYS_PATH_FILE)."""
    env = os.environ if env is None else env
    kf = keys_file_env if kf is None else kf
    return {n: _lookup(n, env, reg, kf)[1] for n in (KEY_ID, KEY_SECRET)}


def load_keys(env=None, reg=user_env, kf=None) -> tuple[str, str] | None:
    """The key pair, or None unless both are found (same lookup order as key_status)."""
    env = os.environ if env is None else env
    kf = keys_file_env if kf is None else kf
    kid, sec = (_lookup(n, env, reg, kf)[0] for n in (KEY_ID, KEY_SECRET))
    return (kid, sec) if kid and sec else None


def scrub(text: str, secrets) -> str:
    for s in secrets or ():
        if s:
            text = text.replace(s, "[redacted]")
    return text


def feed_setting(env=None, reg=user_env) -> tuple[str, str]:
    """(feed, where the setting came from). HFD_ALPACA_FEED from this process's environment, else the
    user environment in the registry; unset means 'iex' ('default'), because a paper-only account is
    entitled to IEX data only. Any value other than iex or sip (case and spaces ignored) raises
    ValueError: the feed never falls back to the other one or to the default."""
    env = os.environ if env is None else env
    value, where = _lookup(FEED_VAR, env, reg)
    if value is None:
        return DEFAULT_FEED, "default"
    feed = value.strip().lower()
    if feed not in FEEDS:
        raise ValueError(f"{FEED_VAR} is {value!r}; it must be 'iex' (paper-only account) or 'sip' (full account)")
    return feed, where


# ---------------------------------------------------------------------------------------------
# dates and symbols
# ---------------------------------------------------------------------------------------------

def to_alpaca(symbol: str) -> str:
    """The panel uses Yahoo's hyphen for share classes (BRK-B, BF-B); Alpaca uses a dot (BRK.B, BF.B)."""
    return symbol.replace("-", ".")


def from_alpaca(symbol: str) -> str:
    return symbol.replace(".", "-")


def last_complete_session(now_utc: datetime) -> pd.Timestamp:
    """The latest NYSE day whose daily bar is final: today after 20:00 New York time, else the trading
    day before today."""
    now_et = now_utc.astimezone(ET)
    today = pd.Timestamp(now_et.date())
    days = S.nyse_days(today - pd.Timedelta(days=14), today)
    if len(days) and days[-1] == today and now_et.hour >= SESSION_FINAL_HOUR:
        return today
    return days[days < today][-1]


def _rfc3339(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ny_dates(t: pd.Series) -> pd.Series:
    """Session dates of daily bars: Alpaca stamps them at midnight New York time (04:00 or 05:00 UTC)."""
    return pd.to_datetime(t, utc=True).dt.tz_convert(ET).dt.tz_localize(None).dt.normalize()


# ---------------------------------------------------------------------------------------------
# client
# ---------------------------------------------------------------------------------------------

def _retry_wait(r, attempt: int) -> float:
    try:
        return min(60.0, max(1.0, float(r.headers.get("Retry-After"))))
    except (TypeError, ValueError):
        return min(60.0, 2.0 ** (attempt + 1))


class Client:
    """Daily bars from /v2/stocks/bars for one data feed ('iex' or 'sip'), named in every request.
    `session` (requests-like), `sleep`, `clock` and `now` can be replaced in tests; nothing here needs
    the network until get() is called."""

    def __init__(self, keys: tuple[str, str], feed: str, session=None, min_interval: float = MIN_INTERVAL,
                 max_retries: int = MAX_RETRIES, sleep=time.sleep, clock=time.monotonic, now=None,
                 batch: int = BATCH, page_limit: int = PAGE_LIMIT):
        self._keys = (str(keys[0]), str(keys[1]))
        self.feed = check_feed(feed)
        self._session = session
        self.min_interval, self.max_retries = min_interval, max_retries
        self.batch, self.page_limit = batch, page_limit
        self._sleep, self._clock = sleep, clock
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._last_call = None
        self.calls = 0

    def __repr__(self) -> str:                    # never shows the keys
        return f"alpaca.Client(feed={self.feed!r}, calls={self.calls})"

    def _headers(self) -> dict:
        return {"APCA-API-KEY-ID": self._keys[0], "APCA-API-SECRET-KEY": self._keys[1],
                "Accept": "application/json", "User-Agent": S.USER_AGENT}

    def _wait_turn(self) -> None:
        if self._last_call is not None:
            gap = self._clock() - self._last_call
            if gap < self.min_interval:
                self._sleep(self.min_interval - gap)
        self._last_call = self._clock()

    def get(self, params: dict, url: str = BARS_URL) -> dict:
        """One call with rate limiting and retries (HTTP 429, 5xx and network errors). Other HTTP errors
        raise AlpacaError at once, with any key removed from the message. `url` is the bars endpoint
        unless given (the corporate-actions endpoint is the only other one used)."""
        if url not in (BARS_URL, ACTIONS_URL):
            raise ValueError(f"not an endpoint this module uses: {url}")
        if self._session is None:
            import requests
            self._session = requests.Session()
        err = "no attempt"
        for attempt in range(self.max_retries + 1):
            self._wait_turn()
            self.calls += 1
            wait = min(60.0, 2.0 ** (attempt + 1))
            try:
                r = self._session.get(url, params=params, headers=self._headers(), timeout=60)
            except Exception as exc:                  # network errors, timeouts
                err = scrub(f"{type(exc).__name__}: {exc}", self._keys)[:300]
            else:
                if r.status_code == 200:
                    try:
                        return r.json()
                    except ValueError:
                        err = "the response was not JSON"
                elif r.status_code == 429 or r.status_code >= 500:
                    err, wait = f"HTTP {r.status_code}", _retry_wait(r, attempt)
                else:
                    raise AlpacaError(scrub(f"HTTP {r.status_code}: {r.text[:300]}", self._keys))
            if attempt < self.max_retries:
                self._sleep(wait)
        raise AlpacaError(f"gave up after {self.max_retries + 1} attempts: {err}")

    def bars(self, symbols, start, end, adjustment: str = "all", asof=None, with_open: bool = False) -> pd.DataFrame:
        """Daily closes of `symbols` (panel tickers) for the sessions from `start` to `end`, both
        inclusive, from this client's feed: a long frame with columns symbol (panel ticker), date
        (session date), close, and open if `with_open`. The request's end is clamped to 16 minutes
        before now (Basic plan)."""
        start, end = pd.Timestamp(start).date(), pd.Timestamp(end).date()
        end_ts = min(datetime(end.year, end.month, end.day, 23, 59, 59, tzinfo=timezone.utc), self._now() - SIP_DELAY)
        syms = sorted(dict.fromkeys(symbols))
        cols = ["symbol", "t", "close"] + (["open"] if with_open else [])
        rows: list[tuple] = []
        for i in range(0, len(syms), self.batch):
            base = {"symbols": ",".join(to_alpaca(s) for s in syms[i:i + self.batch]), "timeframe": "1Day",
                    "start": f"{start.isoformat()}T00:00:00Z", "end": _rfc3339(end_ts), "adjustment": adjustment,
                    "feed": self.feed, "limit": self.page_limit, "sort": "asc"}
            if asof is not None:
                base["asof"] = pd.Timestamp(asof).date().isoformat()
            token = None
            while True:
                js = self.get(base if token is None else {**base, "page_token": token})
                for sym, bars in (js.get("bars") or {}).items():
                    if with_open:
                        rows.extend((from_alpaca(sym), b["t"], float(b["c"]), float(b["o"])) for b in bars or ())
                    else:
                        rows.extend((from_alpaca(sym), b["t"], float(b["c"])) for b in bars or ())
                token = js.get("next_page_token")
                if not token:
                    break
        if not rows:
            empty = {"symbol": pd.Series(dtype=object), "date": pd.Series(dtype="datetime64[ns]"),
                     "close": pd.Series(dtype=float)}
            if with_open:
                empty["open"] = pd.Series(dtype=float)
            return pd.DataFrame(empty)
        df = pd.DataFrame(rows, columns=cols)
        df["date"] = _ny_dates(df["t"])
        days = S.nyse_days(df["date"].min(), df["date"].max())
        off = ~df["date"].isin(days)
        if off.mean() > 0.05:
            raise AlpacaError(f"{int(off.sum())} of {len(df)} bars fall on days the NYSE was closed: "
                              "has the bar timestamp convention changed?")
        df = df[~off]
        return (df.drop(columns="t").drop_duplicates(["symbol", "date"], keep="last")
                .sort_values(["symbol", "date"]).reset_index(drop=True))

    def action_records(self, symbols, start, end) -> list[dict]:
        """Every corporate-action record of `symbols` (panel tickers) that /v1/corporate-actions lists
        from `start` to `end`, all types, as the response's dicts with 'kind' added (the list name, e.g.
        cash_dividends, name_changes). The endpoint's dates filter on the process date (for a dividend
        about its payment date, up to 68 days after the ex-date in 2020-2026), not the ex-date. Used by
        the adjustment check (hfd.adjcheck)."""
        syms = sorted(dict.fromkeys(symbols))
        out: list[dict] = []
        for i in range(0, len(syms), self.batch):
            base = {"symbols": ",".join(to_alpaca(s) for s in syms[i:i + self.batch]),
                    "start": pd.Timestamp(start).date().isoformat(), "end": pd.Timestamp(end).date().isoformat(),
                    "limit": 1000, "sort": "asc"}
            token = None
            while True:
                js = self.get(base if token is None else {**base, "page_token": token}, url=ACTIONS_URL)
                for kind, items in (js.get("corporate_actions") or {}).items():
                    out.extend({**it, "kind": kind} for it in items or ())
                token = js.get("next_page_token")
                if not token:
                    break
        return out

    def corporate_actions(self, symbols, start, end, types=("spin_off", "cash_dividend")) -> pd.DataFrame:
        """Corporate actions of `symbols` (panel tickers) processed from `start` to `end` (the endpoint
        filters on the process date, which follows the ex-date: see action_records), from
        /v1/corporate-actions: one row per action, columns type (the response's list name, e.g.
        spin_offs), symbol (panel ticker; a spin-off's parent), ex_date, new_symbol (a spin-off's new
        company), special (cash dividends), rate (cash per share, or new shares per spin-off) and
        source_rate (parent shares per spin-off). Used to name and check the corporate action behind a
        spin-off day (hfd.spinoffs)."""
        syms = sorted(dict.fromkeys(symbols))
        cols = ["type", "symbol", "ex_date", "new_symbol", "special", "rate", "source_rate"]
        rows: list[dict] = []
        for i in range(0, len(syms), self.batch):
            base = {"symbols": ",".join(to_alpaca(s) for s in syms[i:i + self.batch]), "types": ",".join(types),
                    "start": pd.Timestamp(start).date().isoformat(), "end": pd.Timestamp(end).date().isoformat(),
                    "limit": 1000, "sort": "asc"}
            token = None
            while True:
                js = self.get(base if token is None else {**base, "page_token": token}, url=ACTIONS_URL)
                for kind, items in (js.get("corporate_actions") or {}).items():
                    for it in items or ():
                        sym = it.get("symbol") or it.get("source_symbol") or it.get("target_symbol") or ""
                        new = it.get("new_symbol")
                        rows.append({"type": kind, "symbol": from_alpaca(sym), "ex_date": it.get("ex_date"),
                                     "new_symbol": from_alpaca(new) if new else None, "special": it.get("special"),
                                     "rate": it.get("rate", it.get("new_rate")), "source_rate": it.get("source_rate")})
                token = js.get("next_page_token")
                if not token:
                    break
        out = pd.DataFrame(rows, columns=cols)
        out["ex_date"] = pd.to_datetime(out["ex_date"], errors="coerce")
        return out


# ---------------------------------------------------------------------------------------------
# returns and the store
# ---------------------------------------------------------------------------------------------

def close_returns(bars: pd.DataFrame, days: pd.DatetimeIndex | None = None) -> pd.DataFrame:
    """Close-to-close returns on NYSE days from a long frame of closes. As in the frozen panel, the
    previous close is carried over a missing day (at most CARRY_DAYS days); a day without a close has
    no return, and the first day of `days` has none either."""
    if bars.empty:
        return pd.DataFrame(index=pd.DatetimeIndex([]), dtype=float)
    px = bars.pivot_table(index="date", columns="symbol", values="close", aggfunc="last")
    days = pd.DatetimeIndex(days) if days is not None else S.nyse_days(px.index.min(), px.index.max())
    px = px.reindex(days)
    r = (px / px.ffill(limit=CARRY_DAYS).shift(1) - 1.0).iloc[1:]
    r.index.name, r.columns.name = None, None
    return r.astype(float)


def load_returns(folder: Path, feed: str) -> pd.DataFrame:
    """The stored returns of `feed` (each feed has its own file; they are never mixed)."""
    p = Path(folder) / returns_file(feed)
    if not p.exists():
        return pd.DataFrame(index=pd.DatetimeIndex([]), dtype=float)
    df = pd.read_parquet(p)
    df.index = pd.DatetimeIndex(df.index)
    return df


def save_returns(folder: Path, df: pd.DataFrame, feed: str) -> None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    name = returns_file(feed)
    tmp = folder / (name + ".part")
    df.sort_index().sort_index(axis=1).to_parquet(tmp)
    tmp.replace(folder / name)


def merge_returns(old: pd.DataFrame, new: pd.DataFrame, tol: float = 1e-9) -> tuple[pd.DataFrame, dict, int]:
    """New values replace old ones where the new download has a value; a missing new value never erases
    an old one. Returns (merged, revisions {name: largest absolute change}, number of new cells)."""
    if old.empty:
        return new.sort_index(), {}, int(new.notna().sum().sum())
    idx, cols = old.index.union(new.index), old.columns.union(new.columns)
    o, n = old.reindex(index=idx, columns=cols), new.reindex(index=idx, columns=cols)
    diff = (n - o).abs().where(o.notna() & n.notna())
    rev = {c: float(v) for c, v in diff.max().items() if pd.notna(v) and v > tol}
    added = int((n.notna() & o.isna()).sum().sum())
    return n.combine_first(o).sort_index(), rev, added


def plan_downloads(store: pd.DataFrame, universe, yahoo_names) -> dict[pd.Timestamp, list[str]]:
    """First session to download for each name, grouped by date. Names already stored restart
    REFETCH_DAYS trading days before their last stored day (that day's close is the previous close of
    the first re-downloaded return); names with Yahoo data but nothing stored start on 2026-11-12 (the
    previous close of the first spliced day); names without Yahoo data start on 2015-12-31."""
    plan: dict[pd.Timestamp, list[str]] = {}
    for name in sorted(dict.fromkeys(universe)):
        col = store[name] if name in store.columns else None
        if col is not None and col.notna().any():
            last = col.last_valid_index()
            days = S.nyse_days(last - pd.Timedelta(days=40), last)
            start = days[-(REFETCH_DAYS + 1)] if len(days) > REFETCH_DAYS else days[0]
        elif name in yahoo_names:
            start = FROZEN_END
        else:
            start = JOINER_FROM
        plan.setdefault(pd.Timestamp(start), []).append(name)
    return plan


def update(client: Client, folder: Path, universe, yahoo_names, now: datetime | None = None, log=print) -> dict:
    """Download what the client's feed store lacks plus the last REFETCH_DAYS sessions again; merge and
    save. Returns the log entry (no keys in it)."""
    now = now or datetime.now(timezone.utc)
    end = last_complete_session(now)
    asof = pd.Timestamp(now.astimezone(ET).date())
    store = load_returns(folder, client.feed)
    plan = plan_downloads(store, universe, set(yahoo_names))
    parts, groups = [], []
    for start, names in sorted(plan.items()):
        if start >= end:
            continue
        bars = client.bars(names, start, end, adjustment="all", asof=asof)
        parts.append(close_returns(bars, S.nyse_days(start, end)))
        missing = sorted(set(names) - set(bars["symbol"]))
        groups.append({"from": str(start.date()), "names": len(names), "without_bars": missing[:20],
                       "n_without_bars": len(missing)})
        log(f"  alpaca: {len(names)} names from {start.date()}: {len(bars)} bars"
            + (f", {len(missing)} without bars" if missing else ""))
    new = pd.concat(parts, axis=1) if parts else pd.DataFrame(index=pd.DatetimeIndex([]), dtype=float)
    new = new.loc[:, ~new.columns.duplicated()]
    merged, rev, added = merge_returns(store, new)
    if added or rev:
        save_returns(folder, merged, client.feed)
    top = sorted(rev.items(), key=lambda kv: -kv[1])[:5]
    spy = merged["SPY"].last_valid_index() if "SPY" in merged.columns else None
    return {"status": "updated" if (added or rev) else "unchanged", "feed": client.feed, "calls": client.calls,
            "last_session": str(end.date()),
            "groups": groups, "new_values": added, "revised_names": len(rev),
            "largest_revisions": {k: round(v, 8) for k, v in top}, "spy_end": str(spy.date()) if spy is not None else None}


# ---------------------------------------------------------------------------------------------
# the overlap result, the refresh step and the splice
# ---------------------------------------------------------------------------------------------

def load_result(folder: Path, feed: str) -> dict | None:
    """The overlap result of `feed` (each feed has its own file)."""
    p = Path(folder) / result_file(feed)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def switch_allowed(result: dict | None, feed: str) -> tuple[bool, str]:
    """Whether Alpaca's `feed` may continue the frozen series, and why (not). Only a passed result of
    the same feed, under that feed's rule id, allows it."""
    name = check_feed(feed).upper()
    if result is None:
        return False, (f"not refreshed: the Alpaca overlap test has not run yet for the {name} feed (it needs "
                       "the Alpaca keys; docs/alpaca_overlap_rule.md)")
    if result.get("feed") != feed:
        return False, f"not refreshed: the overlap result is for the {result.get('feed')!r} feed, not {feed!r}"
    if result.get("rule_id") != RULE_IDS[feed]:
        return False, (f"not refreshed: the overlap result is for rule {result.get('rule_id')!r}, "
                       f"not {RULE_IDS[feed]!r}")
    if not result.get("passed"):
        failed = [k for k, v in result.get("conditions", {}).items() if not v.get("pass")]
        return False, (f"not refreshed: the Alpaca overlap test failed for the {name} feed "
                       f"({', '.join(failed) or 'see the result'})")
    return True, f"Alpaca {name} feed after 2026-11-12 (overlap test passed {str(result.get('run_utc', ''))[:10]})"


def write_log(folder: Path, entry: dict) -> None:
    """Merge this run's entry into folder/fetch_log.json under 'alpaca_bars' (last attempt, last success)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / LOG_FILE
    old = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    prev = old.get("alpaca_bars", {})
    if entry.get("status") in ("updated", "unchanged"):
        entry["last_success_utc"] = entry["fetched_utc"]
    elif "last_success_utc" in prev:
        entry["last_success_utc"] = prev["last_success_utc"]
    old["alpaca_bars"] = entry
    p.write_text(json.dumps(old, indent=1, sort_keys=True), encoding="utf-8")


def read_log(folder: Path) -> dict:
    p = Path(folder) / LOG_FILE
    return json.loads(p.read_text(encoding="utf-8")).get("alpaca_bars", {}) if p.exists() else {}


def refresh(folder: Path, universe, yahoo_names, env=None, reg=user_env, session=None, now=None, log=print,
            kf=None) -> dict:
    """The refresh step: download only when the feed setting is valid, both keys are set and the overlap
    test passed for that feed; otherwise record why the series stay where they are. A failed download
    keeps the stored data. `kf` looks a key up in the keys file (default: the one named in
    KEYS_PATH_FILE)."""
    entry = {"fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "keys": key_status(env, reg, kf)}
    try:
        feed, where = feed_setting(env, reg)
    except ValueError as exc:
        feed, where, bad = None, None, str(exc)
    entry.update(feed=feed, feed_source=where)
    keys = load_keys(env, reg, kf)
    if feed is None:
        entry.update(status="skipped", reason=f"not refreshed: {bad}")
    elif keys is None:
        entry.update(status="skipped", reason=NO_KEYS)
    else:
        ok, why = switch_allowed(load_result(folder, feed), feed)
        if not ok:
            entry.update(status="skipped", reason=why)
        else:
            try:
                entry.update(update(Client(keys, feed, session=session), folder, universe, yahoo_names, now=now,
                                    log=log))
            except Exception as exc:
                entry.update(status="failed", error=scrub(f"{type(exc).__name__}: {exc}", keys)[:300])
    write_log(folder, entry)
    log(f"  alpaca: {entry['status']}" + (f" ({entry.get('reason') or entry.get('error')})"
                                          if entry["status"] in ("skipped", "failed") else ""))
    return entry


def joiners_in(alp: pd.DataFrame | None) -> list[str]:
    """Stored stocks with returns before 2026-11-13. Only names without Yahoo data are downloaded from
    2016 (plan_downloads), so these are the joiners whose history the splice takes from Alpaca."""
    if alp is None or alp.empty:
        return []
    pre = alp.loc[:FROZEN_END]
    return [c for c in alp.columns if c not in ETFS and pre[c].notna().any()]


def listing_cut(alp: pd.DataFrame | None, listed: dict | None = None) -> tuple[pd.DataFrame | None, dict]:
    """The store as the build and the check use it: each joiner's returns up to and including its first
    trading day (LISTED) left out, and the history before 2026-11-13 of a joiner without a recorded day
    held back. The store itself is not changed. The info gives dates, tickers and counts only."""
    listed = LISTED if listed is None else listed
    info: dict = {"joiners": {}, "held_back": []}
    if alp is None or alp.empty:
        return alp, info
    out = alp.copy()
    for t in joiners_in(alp):
        if t not in listed:
            n = int(out.loc[:FROZEN_END, t].notna().sum())
            out.loc[:FROZEN_END, t] = np.nan
            info["held_back"].append(f"{t}: {n} returns before 2026-11-13 held back (no first trading day recorded)")
            continue
        day, cut = listed[t], 0
        if day is not None:
            m = out.index <= pd.Timestamp(day)
            cut = int(out.loc[m, t].notna().sum())
            out.loc[m, t] = np.nan
        first = out[t].first_valid_index()
        info["joiners"][t] = {"first_trading_day": day or "before 2016", "returns_left_out": cut,
                              "first_return": str(first.date()) if first is not None else None}
    return out, info


def splice(stocks: pd.DataFrame, etfs: pd.DataFrame, alp: pd.DataFrame, result: dict | None, feed: str
           ) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Join the frozen Yahoo series and Alpaca's ('Joining' in docs/alpaca_overlap_rule.md).

    stocks: simple returns to 2026-11-12; etfs: log returns of SPY, IWF, IWD to 2026-11-12 (the frozen
    definitions); alp: the Alpaca store of `feed` (simple returns); result: the overlap result of
    `feed`. Yahoo values through 2026-11-12 are never replaced. Names without Yahoo data take Alpaca's
    history from 2016-01-04 if B1 held, else from 2026-01-02. Without a passed overlap result for
    `feed`, or with nothing stored, the frozen frames come back as they are. The returned info names
    the feed (the provenance of every value after 2026-11-12)."""
    ok, why = switch_allowed(result, feed)
    info: dict = {"switched": False, "reason": why, "feed": feed}
    if not ok:
        return stocks, etfs, info
    if alp is None or alp.empty:
        info["reason"] = "not refreshed: the overlap test passed, but nothing has been downloaded from Alpaca yet"
        return stocks, etfs, info
    b1 = bool(result.get("b1", {}).get("pass"))
    j_start = JOINER_START_B1 if b1 else JOINER_START_NO_B1
    have = set(stocks.columns[stocks.notna().any()])
    cont = [c for c in alp.columns if c in have]
    joiners = [c for c in alp.columns if c not in have and c not in ETFS]
    after = alp.loc[SPLICE_START:]
    idx = stocks.loc[:FROZEN_END].index.union(after.index).union(alp.loc[j_start:, joiners].dropna(how="all").index)
    out = stocks.loc[:FROZEN_END].reindex(index=idx, columns=list(stocks.columns) + joiners)
    out.loc[SPLICE_START:, cont] = after[cont].reindex(out.loc[SPLICE_START:].index).to_numpy()
    if joiners:
        out.loc[j_start:, joiners] = alp.loc[j_start:, joiners].reindex(out.loc[j_start:].index).to_numpy()
    e_idx = etfs.loc[:FROZEN_END].index.union(after.index)
    e_out = etfs.loc[:FROZEN_END].reindex(e_idx)
    for c in ETFS:
        if c in after.columns and c in e_out.columns:
            e_out.loc[SPLICE_START:, c] = np.log1p(after[c].reindex(e_out.loc[SPLICE_START:].index)).to_numpy()
    info.update(switched=True, b1=b1, joiner_start=str(j_start.date()), joiners=joiners, continued=len(cont),
                stocks_end=str(out.dropna(how="all").index.max().date()),
                etfs_end=str(e_out[[c for c in ETFS if c in e_out]].dropna(how="all").index.max().date()))
    return out, e_out, info


__all__ = ["Client", "AlpacaError", "key_status", "load_keys", "user_env", "keys_file_path", "read_keys_file",
           "keys_file_env", "keys_file_status", "KEYS_PATH_FILE", "scrub", "feed_setting", "to_alpaca",
           "from_alpaca", "last_complete_session", "close_returns", "load_returns", "save_returns", "merge_returns",
           "plan_downloads", "update", "load_result", "switch_allowed", "write_log", "read_log", "refresh",
           "splice", "returns_file", "result_file", "FEEDS", "RULE_IDS", "FEED_VAR", "DEFAULT_FEED", "ETFS",
           "FROZEN_END", "SPLICE_START", "BARS_URL", "ACTIONS_URL", "LISTED", "joiners_in", "listing_cut"]
