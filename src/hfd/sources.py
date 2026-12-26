"""Public data sources: download them (with a fetch log) and parse them into pandas objects.

`scripts/refresh_data.py` downloads, `scripts/build_data.py` parses. Every source below is public and
its robots.txt allows these paths (checked 2026-12-09):

  Ken French data library   Fama-French 3 and 5 factors, momentum, 49 industry portfolios and the 6
                            size / book-to-market portfolios, all daily (redistributable with credit)
  Federal Reserve Board     Gurkaynak-Sack-Wright zero-coupon yields, feds200628.csv (public domain)
  U.S. Treasury             daily par yield curve and real (TIPS) par yield curve, one CSV per year
                            (public domain)
  EIA                       Cushing WTI spot price, daily (RWTC), and EIA-861M retail electricity
                            sales, monthly (public domain). Once the match test of docs/eia_api_rule.md
                            has passed, the electricity series comes from EIA's API v2 instead
                            (hfd.eia_api, with the user's free key), and fetch_all skips the file.
  FRED                     BAA10Y, T10YIE, DGS3MO for the local-only series. FRED often times out
                            from this machine, so a failed fetch keeps the previous copy.
  Wikipedia                 S&P 500 constituents and index changes, two /wiki/ article pages
                            (hfd.membership; robots.txt is checked before each download)

A fetch never deletes or truncates a good copy: a download is written to a temporary file, checked
(signature and expected header), and only then replaces the old file.
"""
from __future__ import annotations

import hashlib
import io
import json
import time
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

USER_AGENT = "data-refresh/1.0 (research script)"   # generic: no project, account or contact details

FRENCH_BASE = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
FRENCH_FILES = {
    "ff3": "F-F_Research_Data_Factors_daily_CSV.zip",
    "ff5": "F-F_Research_Data_5_Factors_2x3_daily_CSV.zip",
    "mom": "F-F_Momentum_Factor_daily_CSV.zip",
    "ind49": "49_Industry_Portfolios_daily_CSV.zip",
    "six": "6_Portfolios_2x3_daily_CSV.zip",
}
GSW_URL = "https://www.federalreserve.gov/data/yield-curve-tables/feds200628.csv"
TSY_URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
           "{year}/all?type={kind}&field_tdr_date_value={year}&page&_format=csv")
TSY_KINDS = {"nominal": ("daily_treasury_yield_curve", 2003), "real": ("daily_treasury_real_yield_curve", 2003)}
EIA_WTI_URL = "https://www.eia.gov/dnav/pet/hist_xls/RWTCd.xls"
EIA_861M_URL = "https://www.eia.gov/electricity/data/eia861m/xls/sales_revenue.xlsx"
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
FRED_IDS = ("BAA10Y", "T10YIE", "DGS3MO")


# ---------------------------------------------------------------------------------------------
# download
# ---------------------------------------------------------------------------------------------

def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _looks_right(content: bytes, kind: str, expect: str | None) -> str | None:
    """None if the payload looks like the expected file, else the reason it does not."""
    if len(content) < 64:
        return f"only {len(content)} bytes"
    if kind == "zip" and not content.startswith(b"PK"):
        return "not a zip file"
    if kind == "xlsx" and not content.startswith(b"PK"):
        return "not an xlsx file"
    if kind == "xls" and not content.startswith(b"\xd0\xcf\x11\xe0"):
        return "not an xls file"
    if kind == "csv":
        head = content[:4096].decode("latin-1", errors="replace")
        if "<html" in head.lower():
            return "HTML page instead of CSV"
        if expect and expect not in head:
            return f"expected '{expect}' near the top"
    if kind == "html" and expect and expect not in content.decode("utf-8", errors="replace"):
        return f"expected '{expect}' in the page"
    return None


def fetch(url: str, dest: Path, kind: str, expect: str | None = None, timeout: float = 60.0,
          retries: int = 2, session=None) -> dict:
    """Download url to dest. Returns a log entry; on failure the previous copy (if any) is kept."""
    import requests
    s = session or requests
    dest.parent.mkdir(parents=True, exist_ok=True)
    entry = {"url": url, "path": str(dest), "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    err = None
    for attempt in range(retries + 1):
        try:
            r = s.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
            if r.status_code != 200:
                err = f"HTTP {r.status_code}"
            else:
                err = _looks_right(r.content, kind, expect)
                if err is None:
                    new = hashlib.sha256(r.content).hexdigest()
                    old = sha256(dest) if dest.exists() else None
                    if new != old:
                        tmp = dest.with_suffix(dest.suffix + ".part")
                        tmp.write_bytes(r.content)
                        tmp.replace(dest)
                    entry.update(status="updated" if new != old else "unchanged", bytes=len(r.content), sha256=new,
                                 last_modified=r.headers.get("Last-Modified"))
                    return entry
        except Exception as exc:                       # network errors, timeouts
            err = f"{type(exc).__name__}: {exc}"[:300]
        if attempt < retries:
            time.sleep(3.0 * (attempt + 1))
    entry.update(status="failed", error=err, kept_previous=dest.exists())
    return entry


def fetch_all(raw: Path, today: date | None = None, fred: bool = True, log=print, eia_861m: bool = True) -> dict:
    """Download every public source into raw/ (see the module docstring). Treasury: every missing
    year, plus the current year (and the previous one in January, for late revisions). eia_861m=False
    skips the EIA-861M file (the refresh passes it when the series comes from the EIA API)."""
    import requests
    today = today or date.today()
    out: dict[str, dict] = {}
    with requests.Session() as s:
        for key, name in FRENCH_FILES.items():
            out[f"french_{key}"] = fetch(FRENCH_BASE + name, raw / "french" / name, "zip", session=s)
            log(f"  french {key}: {out[f'french_{key}']['status']}")
        out["fed_gsw"] = fetch(GSW_URL, raw / "fed" / "feds200628.csv", "csv", expect="SVENY", session=s, timeout=120)
        log(f"  fed gsw: {out['fed_gsw']['status']}")
        for kind, (typ, first) in TSY_KINDS.items():
            for year in range(first, today.year + 1):
                p = raw / "treasury" / kind / f"{year}.csv"
                recent = year == today.year or (year == today.year - 1 and today.month == 1)
                if p.exists() and not recent:
                    continue
                e = fetch(TSY_URL.format(year=year, kind=typ), p, "csv", expect="Date", session=s)
                out[f"treasury_{kind}_{year}"] = e
                if e["status"] == "failed" or recent:
                    log(f"  treasury {kind} {year}: {e['status']}")
        out["eia_wti"] = fetch(EIA_WTI_URL, raw / "eia" / "RWTCd.xls", "xls", session=s)
        log(f"  eia wti: {out['eia_wti']['status']}")
        if eia_861m:
            out["eia_861m"] = fetch(EIA_861M_URL, raw / "eia" / "sales_revenue.xlsx", "xlsx", session=s)
            log(f"  eia 861m: {out['eia_861m']['status']}")
        else:
            log("  eia 861m: file not downloaded (the series comes from the EIA API)")
        if fred:
            for sid in FRED_IDS:
                out[f"fred_{sid}"] = fetch(FRED_URL.format(sid=sid), raw / "fred" / f"{sid}.csv", "csv",
                                           expect="observation_date", session=s, timeout=30, retries=1)
                log(f"  fred {sid}: {out[f'fred_{sid}']['status']}")
        from . import membership                         # imported here: membership imports this module
        out.update(membership.fetch_pages(raw / "wikipedia", s, log=log))
    return out


def write_fetch_log(raw: Path, entries: dict) -> None:
    """Merge this run's entries into raw/fetch_log.json (the last attempt per source)."""
    p = raw / "fetch_log.json"
    old = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    for k, e in entries.items():
        prev = old.get(k, {})
        if e.get("status") in ("updated", "unchanged"):
            e["last_success_utc"] = e["fetched_utc"]
        elif "last_success_utc" in prev:
            e["last_success_utc"] = prev["last_success_utc"]
        old[k] = e
    p.write_text(json.dumps(old, indent=1, sort_keys=True), encoding="utf-8")


# ---------------------------------------------------------------------------------------------
# parse
# ---------------------------------------------------------------------------------------------

def _is_date8(field: str) -> bool:
    f = field.strip()
    return len(f) == 8 and f.isdigit()


def parse_french_text(text: str, section: int = 0) -> pd.DataFrame:
    """One table of a Ken French daily CSV: the `section`-th header row (a line starting with a comma
    that is followed by YYYYMMDD rows) and its rows. Percent -> decimal; -99.99 / -999 -> NaN."""
    lines = text.splitlines()
    heads = [i for i, ln in enumerate(lines[:-1]) if ln.strip().startswith(",") and _is_date8(lines[i + 1].split(",")[0])]
    if len(heads) <= section:
        raise ValueError(f"French file has {len(heads)} tables, asked for table {section}")
    start = heads[section]
    rows = [lines[start]]
    for ln in lines[start + 1:]:
        if not _is_date8(ln.split(",")[0]):
            break
        rows.append(ln)
    df = pd.read_csv(io.StringIO("\n".join(rows)))
    df = df.rename(columns={df.columns[0]: "date"})
    df["date"] = pd.to_datetime(df["date"].astype(str).str.strip(), format="%Y%m%d")
    df = df.set_index("date").apply(pd.to_numeric, errors="coerce")
    df.columns = [str(c).strip() for c in df.columns]
    return df.where(df > -99.0) / 100.0


def parse_french_zip(path: Path, section: int = 0) -> pd.DataFrame:
    with zipfile.ZipFile(path) as z:
        text = z.read(z.namelist()[0]).decode("latin-1")
    return parse_french_text(text, section)


def parse_gsw(path_or_text) -> pd.DataFrame:
    """Fed GSW zero-coupon yields (continuously compounded, percent): SVENY01..SVENY30 -> '1.0'..'30.0'."""
    text = path_or_text if isinstance(path_or_text, str) else Path(path_or_text).read_text(encoding="latin-1")
    lines = text.splitlines()
    hdr = next(i for i, ln in enumerate(lines) if ln.startswith("Date,"))
    df = pd.read_csv(io.StringIO("\n".join(lines[hdr:])), index_col=0)
    df.index = pd.DatetimeIndex(pd.to_datetime(df.index, format="%Y-%m-%d"))
    sv = df[[c for c in df.columns if c.startswith("SVENY")]].apply(pd.to_numeric, errors="coerce")
    sv.columns = [f"{int(c[5:]):.1f}" for c in sv.columns]
    return sv.sort_index()


def parse_treasury(folder: Path) -> pd.DataFrame:
    """All yearly Treasury CSVs in a folder (one curve type), dates ascending, percent yields."""
    parts = []
    for p in sorted(Path(folder).glob("*.csv")):
        d = pd.read_csv(p)
        if "Date" not in d.columns or d.empty:
            continue
        d.index = pd.DatetimeIndex(pd.to_datetime(d.pop("Date"), format="%m/%d/%Y"))
        d.columns = [str(c).strip() for c in d.columns]
        parts.append(d.apply(pd.to_numeric, errors="coerce"))
    if not parts:
        return pd.DataFrame()
    out = pd.concat(parts).sort_index()
    return out[~out.index.duplicated(keep="last")]


def parse_eia_wti(path: Path) -> pd.Series:
    """Cushing WTI spot price (USD per barrel), daily."""
    d = pd.read_excel(path, sheet_name="Data 1", header=2, engine="calamine")
    s = pd.Series(pd.to_numeric(d.iloc[:, 1], errors="coerce").to_numpy(),
                  index=pd.DatetimeIndex(pd.to_datetime(d.iloc[:, 0])), name="WTI_SPOT")
    return s.dropna().sort_index()


def parse_eia_861m(path: Path) -> pd.Series:
    """US retail electricity sales (MWh) by month: the TOTAL / Sales column of EIA-861M 'Monthly-States',
    summed over the 50 states and DC; index = month end."""
    raw = pd.read_excel(path, sheet_name="Monthly-States", header=None, engine="calamine")
    sector = raw.iloc[0].ffill()
    metric = raw.iloc[1]
    col = [j for j in range(raw.shape[1]) if str(sector.iloc[j]).strip().upper() == "TOTAL" and str(metric.iloc[j]).strip() == "Sales"]
    if len(col) != 1:
        raise ValueError("EIA-861M: TOTAL / Sales column not found")
    body = raw.iloc[3:]
    year = pd.to_numeric(body[0], errors="coerce")
    month = pd.to_numeric(body[1], errors="coerce")
    ok = year.notna() & month.notna()
    vals = pd.to_numeric(body.loc[ok, col[0]], errors="coerce")
    idx = pd.to_datetime(dict(year=year[ok].astype(int), month=month[ok].astype(int), day=1))
    s = vals.groupby(idx.to_numpy()).sum(min_count=1)
    n = vals.groupby(idx.to_numpy()).count()
    s = s.where(n >= 51)                               # every state and DC reported
    s.index = pd.DatetimeIndex(s.index).to_period("M").to_timestamp("M")
    return s.sort_index().rename("ELEC_SALES_MWH")


def eia_861m_status(raw: pd.DataFrame) -> pd.Series:
    """The Data Status of each month (Final or Preliminary; 'mixed' when its states differ) from the
    'Monthly-States' sheet read without a header; index = month end, as parse_eia_861m."""
    head = raw.iloc[2].astype(str).str.strip().str.lower()
    col = [j for j in range(raw.shape[1]) if head.iloc[j] == "data status"]
    if len(col) != 1:
        raise ValueError("EIA-861M: Data Status column not found")
    body = raw.iloc[3:]
    year = pd.to_numeric(body[0], errors="coerce")
    month = pd.to_numeric(body[1], errors="coerce")
    ok = year.notna() & month.notna()
    st = body.loc[ok, col[0]].astype(str).str.strip()
    idx = pd.to_datetime(dict(year=year[ok].astype(int), month=month[ok].astype(int), day=1))
    s = st.groupby(idx.to_numpy()).agg(lambda v: v.iloc[0] if v.nunique() == 1 else "mixed")
    s.index = pd.DatetimeIndex(s.index).to_period("M").to_timestamp("M")
    return s.astype(object).sort_index().rename("DATA_STATUS")


def parse_eia_861m_status(path: Path) -> pd.Series:
    """The Data Status of each month of an EIA-861M file (eia_861m_status)."""
    return eia_861m_status(pd.read_excel(path, sheet_name="Monthly-States", header=None, engine="calamine"))


def parse_fred(path: Path) -> pd.Series:
    d = pd.read_csv(path)
    s = pd.to_numeric(d.iloc[:, 1], errors="coerce")
    s.index = pd.DatetimeIndex(pd.to_datetime(d.iloc[:, 0]))
    return s.rename(Path(path).stem)


# ---------------------------------------------------------------------------------------------
# transformations shared by the build and the tests
# ---------------------------------------------------------------------------------------------

def price_returns(p: pd.Series) -> pd.Series:
    """Simple returns of a price series on its own dates. Non-positive prices (the WTI spot settled
    at -36.98 on 2020-04-20) are treated as missing: that day has no return and the next valid day's
    return is measured from the last positive price."""
    q = p.where(p > 0).dropna()
    return (q / q.shift(1) - 1.0).iloc[1:]


def on_calendar(r: pd.Series, days: pd.DatetimeIndex) -> tuple[pd.Series, int]:
    """Put a return or change series on another trading calendar. Days inside the series' span with no
    observation get 0 (no new information: the next observation carries the whole move); days outside
    the span stay NaN. Returns the series and the number of zero-filled days. Observations on days
    outside `days` are added to the next calendar day so no move is lost."""
    r = r.dropna()
    if r.empty:
        return pd.Series(np.nan, index=days), 0
    days = pd.DatetimeIndex(days)
    pos = days.searchsorted(r.index)                   # first calendar day >= observation day
    keep = pos < len(days)
    agg = pd.Series(r.to_numpy()[keep], index=days[pos[keep]])
    # compound moves that land on the same calendar day (return-type series)
    agg = (1.0 + agg).groupby(level=0).prod() - 1.0
    out = agg.reindex(days)
    inside = (days >= r.index.min()) & (days <= r.index.max())
    n_fill = int((inside & out.isna().to_numpy()).sum())
    out[inside & out.isna().to_numpy()] = 0.0
    return out, n_fill


def on_calendar_changes(d: pd.Series, days: pd.DatetimeIndex) -> tuple[pd.Series, int]:
    """Like on_calendar for additive changes (yield or spread changes): moves landing on the same
    calendar day are summed."""
    d = d.dropna()
    if d.empty:
        return pd.Series(np.nan, index=days), 0
    days = pd.DatetimeIndex(days)
    pos = days.searchsorted(d.index)
    keep = pos < len(days)
    agg = pd.Series(d.to_numpy()[keep], index=days[pos[keep]]).groupby(level=0).sum()
    out = agg.reindex(days)
    inside = (days >= d.index.min()) & (days <= d.index.max())
    n_fill = int((inside & out.isna().to_numpy()).sum())
    out[inside & out.isna().to_numpy()] = 0.0
    return out, n_fill


def yoy_growth(level: pd.Series) -> pd.Series:
    """12-month log growth of a monthly level series."""
    return np.log(level).diff(12)


def nyse_holidays(year: int) -> set[date]:
    """Regular NYSE full-day holidays under the current rules (Juneteenth from 2022). Unscheduled
    closures (national days of mourning, storms) are not included. Used only for the days after the
    last Ken French date, where no exchange calendar is available."""
    from datetime import timedelta

    from dateutil.easter import easter

    def nth_weekday(month: int, weekday: int, n: int) -> date:
        d = date(year, month, 1)
        return d + timedelta(days=(weekday - d.weekday()) % 7 + 7 * (n - 1))

    def last_monday(month: int) -> date:
        d = (date(year, month + 1, 1) if month < 12 else date(year + 1, 1, 1)) - timedelta(days=1)
        return d - timedelta(days=d.weekday())

    def observed(d: date, saturday_to_friday: bool = True) -> date | None:
        if d.weekday() == 5:
            return d - timedelta(days=1) if saturday_to_friday else None
        if d.weekday() == 6:
            return d + timedelta(days=1)
        return d

    out = {observed(date(year, 1, 1), saturday_to_friday=False), nth_weekday(1, 0, 3), nth_weekday(2, 0, 3),
           easter(year) - timedelta(days=2), last_monday(5), observed(date(year, 7, 4)), nth_weekday(9, 0, 1),
           nth_weekday(11, 3, 4), observed(date(year, 12, 25))}
    if year >= 2022:
        out.add(observed(date(year, 6, 19)))
    return {d for d in out if d is not None}


def nyse_days(start, end) -> pd.DatetimeIndex:
    """Weekdays from start to end without the regular NYSE holidays."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    days = pd.bdate_range(start, end)
    hol = set()
    for y in range(start.year, end.year + 1):
        hol |= nyse_holidays(y)
    return days[~days.isin(pd.DatetimeIndex(sorted(pd.Timestamp(d) for d in hol)))]


__all__ = ["fetch", "fetch_all", "write_fetch_log", "parse_french_zip", "parse_french_text", "parse_gsw",
           "parse_treasury", "parse_eia_wti", "parse_eia_861m", "eia_861m_status", "parse_eia_861m_status",
           "parse_fred", "price_returns", "on_calendar",
           "on_calendar_changes", "yoy_growth", "nyse_holidays", "nyse_days", "sha256", "FRENCH_FILES", "FRED_IDS"]
