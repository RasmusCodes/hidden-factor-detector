"""S&P 500 membership from Wikipedia, read through the article pages under /wiki/ only.

Wikipedia's robots.txt disallows /w/ and /api/ for generic clients and allows the article pages; the
rule is checked before every download. Two pages, saved in data/raw/public/wikipedia:

  List of S&P 500 companies              table "constituents": ticker, name, GICS sector, sub-industry
  Historical components of the S&P 500   table "changes": effective date, ticker added, ticker removed

The constituents table is the membership. A change from the last 30 days whose effective date has
passed but which the table does not show yet is applied on top (the list is sometimes edited a few
days late), and a change dated in the future is pending. Pending joiners are downloaded from Alpaca
before they join, so their history is ready on the day. A joiner without a GICS label stays out of the
sector factors until the constituents table lists it. Tickers follow the panel's convention (BRK-B).
"""
from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
from urllib.robotparser import RobotFileParser

import pandas as pd

from . import sources as S

ROBOTS_URL = "https://en.wikipedia.org/robots.txt"
PAGES = {  # fetch-log key: (url, file name, text the page must contain)
    "wikipedia_constituents": ("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies", "constituents.html",
                               'id="constituents"'),
    "wikipedia_changes": ("https://en.wikipedia.org/wiki/Historical_components_of_the_S%26P_500", "changes.html",
                          'id="changes"'),
}
LOOKBACK_DAYS = 30
MIN_MEMBERS = 450


def norm_ticker(s) -> str:
    """'BRK.B' -> 'BRK-B'; blank cells -> ''."""
    s = "" if s is None or (isinstance(s, float) and pd.isna(s)) else str(s)
    return "".join(s.split()).upper().replace(".", "-")


# ---------------------------------------------------------------------------------------------
# HTML tables (standard library only)
# ---------------------------------------------------------------------------------------------

class _TableParser(HTMLParser):
    """Rows of the table with a given id: cell text, rowspan, colspan, header flag. Nested tables and
    footnote markers (<sup>) are skipped."""

    def __init__(self, table_id: str):
        super().__init__(convert_charrefs=True)
        self.table_id, self.depth, self.skip = table_id, 0, 0
        self.found = False
        self.rows: list[list[dict]] = []
        self.row: list[dict] | None = None
        self.cell: dict | None = None

    def _close_cell(self):
        if self.cell is not None and self.row is not None:
            self.row.append(self.cell)
        self.cell = None

    def _close_row(self):
        self._close_cell()
        if self.row is not None:
            self.rows.append(self.row)
        self.row = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            if self.depth:
                self.depth += 1
            elif a.get("id") == self.table_id and not self.found:
                self.depth, self.found = 1, True
            return
        if self.depth != 1:
            return
        if tag == "tr":
            self._close_row()
            self.row = []
        elif tag in ("td", "th"):
            self._close_cell()
            if self.row is None:
                self.row = []

            def span(k):
                try:
                    return max(1, int(str(a.get(k) or "1").strip()))
                except ValueError:
                    return 1
            self.cell = {"text": [], "rowspan": span("rowspan"), "colspan": span("colspan"), "th": tag == "th"}
        elif tag in ("sup", "style", "script"):
            self.skip += 1
        elif tag == "br" and self.cell is not None:
            self.cell["text"].append(" ")

    def handle_endtag(self, tag):
        if tag == "table" and self.depth:
            if self.depth == 1:
                self._close_row()
            self.depth -= 1
            return
        if self.depth != 1:
            return
        if tag in ("sup", "style", "script"):
            self.skip = max(0, self.skip - 1)
        elif tag in ("td", "th"):
            self._close_cell()
        elif tag == "tr":
            self._close_row()

    def handle_data(self, data):
        if self.depth == 1 and self.cell is not None and not self.skip:
            self.cell["text"].append(data)


def _grid(rows: list[list[dict]]) -> list[list[str]]:
    """Expand rowspan / colspan into a rectangular grid of strings."""
    grid, carry = [], {}                     # carry[col] = (text, rows still to fill)
    for row in rows:
        out, col, cells = [], 0, list(row)
        while cells or any(k >= col for k in carry):
            if col in carry:
                text, left = carry[col]
                out.append(text)
                if left > 1:
                    carry[col] = (text, left - 1)
                else:
                    del carry[col]
                col += 1
            elif cells:
                c = cells.pop(0)
                text = " ".join("".join(c["text"]).split())
                for _ in range(c["colspan"]):
                    out.append(text)
                    if c["rowspan"] > 1:
                        carry[col] = (text, c["rowspan"] - 1)
                    col += 1
            else:
                out.append("")
                col += 1
        grid.append(out)
    return grid


def read_table(html: str, table_id: str) -> pd.DataFrame:
    """The table with id `table_id` as a frame of strings. Leading rows made only of header cells
    become the column names (several header rows are joined: 'Added Ticker')."""
    p = _TableParser(table_id)
    p.feed(html)
    p.close()
    if not p.found or not p.rows:
        raise ValueError(f"table id={table_id!r} not found")
    nhead = 0
    while nhead < len(p.rows) and p.rows[nhead] and all(c["th"] for c in p.rows[nhead]):
        nhead += 1
    grid = _grid(p.rows)
    width = max(len(r) for r in grid)
    grid = [r + [""] * (width - len(r)) for r in grid]
    names = [" ".join(dict.fromkeys(h[j] for h in grid[:nhead] if h[j])) or f"col{j}" for j in range(width)]
    return pd.DataFrame(grid[nhead:], columns=names)


# ---------------------------------------------------------------------------------------------
# the two tables
# ---------------------------------------------------------------------------------------------

def parse_constituents(html: str, min_rows: int = MIN_MEMBERS) -> pd.DataFrame:
    t = read_table(html, "constituents")
    need = ["Symbol", "Security", "GICS Sector", "GICS Sub-Industry"]
    miss = [c for c in need if c not in t.columns]
    if miss:
        raise ValueError(f"constituents table: columns {miss} not found (has {list(t.columns)})")
    df = pd.DataFrame({"sid": t["Symbol"].map(norm_ticker), "name": t["Security"].str.strip(),
                       "gics_sector": t["GICS Sector"].str.strip(), "gics_sub_industry": t["GICS Sub-Industry"].str.strip()})
    df = df[df["sid"] != ""]
    if len(df) < min_rows:
        raise ValueError(f"constituents table has {len(df)} rows, fewer than {min_rows}")
    if df["sid"].duplicated().any():
        raise ValueError(f"constituents table repeats {sorted(df.loc[df['sid'].duplicated(), 'sid'])}")
    return df.reset_index(drop=True)


def parse_changes(html: str) -> pd.DataFrame:
    t = read_table(html, "changes")
    date_col = next((c for c in t.columns if "date" in c.lower()), None)
    need = {"Added Ticker", "Removed Ticker"}
    if date_col is None or not need <= set(t.columns):
        raise ValueError(f"changes table: date / added / removed columns not found (has {list(t.columns)})")
    out = pd.DataFrame({
        "date": pd.to_datetime(t[date_col].str.strip(), errors="coerce", format="mixed"),
        "added": t["Added Ticker"].map(norm_ticker), "added_name": t.get("Added Security", pd.Series("", index=t.index)),
        "removed": t["Removed Ticker"].map(norm_ticker),
        "removed_name": t.get("Removed Security", pd.Series("", index=t.index))})
    return out.dropna(subset=["date"]).reset_index(drop=True)


def membership_asof(cons: pd.DataFrame, changes: pd.DataFrame, today, lookback_days: int = LOOKBACK_DAYS) -> dict:
    """Members on `today` (index sid; name, gics_sector, gics_sub_industry), the changes applied on top
    of the constituents table, and the pending ones."""
    today = pd.Timestamp(today).normalize()
    mem = cons.set_index("sid")[["name", "gics_sector", "gics_sub_industry"]].astype(object)
    applied, pending = [], []
    recent = changes[changes["date"] >= today - pd.Timedelta(days=lookback_days)].sort_values("date", kind="stable")
    for ch in recent.itertuples(index=False):
        d = str(ch.date.date())
        if ch.date > today:
            pending.append({"date": d, "added": ch.added or None, "removed": ch.removed or None})
            continue
        if ch.added and ch.added not in mem.index:
            mem.loc[ch.added] = [str(ch.added_name or ch.added).strip(), None, None]
            applied.append({"date": d, "added": ch.added})
        if ch.removed and ch.removed in mem.index:
            mem = mem.drop(index=ch.removed)
            applied.append({"date": d, "removed": ch.removed})
    mem.index.name = "sid"
    return {"members": mem.sort_index(), "applied": applied, "pending": pending, "asof": str(today.date())}


# ---------------------------------------------------------------------------------------------
# download and load
# ---------------------------------------------------------------------------------------------

def robots_allows(urls, session, user_agent: str = S.USER_AGENT) -> dict[str, bool] | None:
    """For each url, whether Wikipedia's robots.txt allows it for this client; None if robots.txt
    could not be read (then nothing is fetched)."""
    try:
        r = session.get(ROBOTS_URL, headers={"User-Agent": user_agent}, timeout=30)
        if r.status_code != 200:
            return None
        rp = RobotFileParser()
        rp.parse(r.text.splitlines())
    except Exception:
        return None
    return {u: rp.can_fetch(user_agent, u) for u in urls}


def fetch_pages(folder: Path, session, log=print) -> dict:
    """Download both pages into folder (a failed download keeps the previous copy). Fetch-log entries."""
    out = {}
    ok = robots_allows([u for u, _, _ in PAGES.values()], session)
    for key, (url, name, expect) in PAGES.items():
        if ok is None or not ok.get(url):
            why = "robots.txt could not be read" if ok is None else "robots.txt disallows this page"
            out[key] = {"url": url, "path": str(Path(folder) / name), "status": "failed", "error": why,
                        "kept_previous": (Path(folder) / name).exists()}
        else:
            out[key] = S.fetch(url, Path(folder) / name, "html", expect=expect, session=session)
        log(f"  wikipedia {name}: {out[key]['status']}")
    return out


def load(folder: Path, today) -> dict:
    """Membership from the saved pages; raises FileNotFoundError / ValueError when they are missing or
    no longer parse (the build then falls back to the frozen labels)."""
    folder = Path(folder)
    paths = {k: folder / name for k, (_, name, _) in PAGES.items()}
    miss = [str(p) for p in paths.values() if not p.exists()]
    if miss:
        raise FileNotFoundError("Wikipedia pages not downloaded: " + ", ".join(miss))
    cons = parse_constituents(paths["wikipedia_constituents"].read_text(encoding="utf-8"))
    chg = parse_changes(paths["wikipedia_changes"].read_text(encoding="utf-8"))
    res = membership_asof(cons, chg, today)
    res["paths"] = {k: str(p) for k, p in paths.items()}
    return res


__all__ = ["read_table", "parse_constituents", "parse_changes", "membership_asof", "robots_allows", "fetch_pages",
           "load", "norm_ticker", "PAGES"]
