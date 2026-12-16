"""S&P 500 membership from Wikipedia's /wiki/ pages: parsing, changes by effective date, robots.txt.
Offline: the HTML below imitates the two tables."""
import pandas as pd
import pytest

from hfd import membership as M
from hfd import sources as S
from hfd.build import load_membership, local_universe


def constituents_html(rows):
    body = "".join(f"<tr><td><a href='x'>{t}</a></td><td>{n}</td><td>{s}</td><td>{i}</td><td>Somewhere</td>"
                   f"<td>2000-01-01</td><td>1</td><td>1900</td></tr>" for t, n, s, i in rows)
    return ("<html><body><table class='wikitable' id='other'><tr><th>x</th></tr><tr><td>no</td></tr></table>"
            '<table class="wikitable sortable" id="constituents"><tbody><tr><th>Symbol</th><th>Security</th>'
            "<th><a href='g'>GICS</a> Sector</th><th>GICS Sub-Industry</th><th>Headquarters Location</th>"
            f"<th>Date added</th><th>CIK</th><th>Founded</th></tr>{body}</tbody></table></body></html>")


def changes_html(rows):
    body = "".join(f"<tr><td>{d}</td><td>{a}</td><td>{an}</td><td>{r}</td><td>{rn}</td><td>why</td>"
                   f"<td><sup class='reference'>[1]</sup></td></tr>" for d, a, an, r, rn in rows)
    return ('<table class="wikitable sortable" id="changes"><tbody><tr>'
            "<th rowspan='2'>Effective Date</th><th colspan='2'>Added</th><th colspan='2'>Removed</th>"
            "<th rowspan='2'>Reason</th><th rowspan='2'>Refs</th></tr>"
            "<tr><th>Ticker</th><th>Security</th><th>Ticker</th><th>Security</th></tr>" + body + "</tbody></table>")


BASE = [("MMM", "3M", "Industrials", "Industrial Conglomerates"), ("BRK.B", "Berkshire Hathaway", "Financials",
        "Multi-Sector Holdings"), ("AES", "AES Corporation", "Utilities", "Independent Power Producers"),
        ("ARE", "Alexandria", "Real Estate", "Office REITs"), ("MOS", "Mosaic", "Materials", "Fertilizers")]
CHANGES = [("December 21, 2026", "LNG", "Cheniere Energy", "ARE", "Alexandria"),
           ("December 21, 2026", "ROIV", "Roivant Sciences", "MOS", "Mosaic"),
           ("December 2, 2026", "SN", "SharkNinja", "AES", "AES Corporation"),
           ("August 30, 2021", "TECH", "Bio-Techne", "MXIM", "Maxim Integrated")]


def test_read_table_expands_spans_and_drops_footnotes():
    t = M.read_table(changes_html(CHANGES), "changes")
    assert list(t.columns) == ["Effective Date", "Added Ticker", "Added Security", "Removed Ticker", "Removed Security",
                               "Reason", "Refs"]
    assert t.iloc[0].tolist()[:4] == ["December 21, 2026", "LNG", "Cheniere Energy", "ARE"]
    assert t["Refs"].eq("").all()                                         # <sup> markers skipped
    rows = "<table id='t'><tr><th>a</th><th>b</th></tr><tr><td rowspan=2>x<td>1</tr><tr><td>2</tr></table>"
    assert M.read_table(rows, "t").values.tolist() == [["x", "1"], ["x", "2"]]   # implicit </td>, rowspan
    with pytest.raises(ValueError, match="not found"):
        M.read_table(rows, "missing")


def test_constituents_use_the_panel_ticker_convention():
    c = M.parse_constituents(constituents_html(BASE), min_rows=3)
    assert c["sid"].tolist() == ["MMM", "BRK-B", "AES", "ARE", "MOS"]
    assert c.loc[c["sid"] == "BRK-B", "gics_sector"].item() == "Financials"
    with pytest.raises(ValueError, match="fewer than"):
        M.parse_constituents(constituents_html(BASE), min_rows=450)


def test_changes_apply_by_effective_date():
    cons = M.parse_constituents(constituents_html(BASE), min_rows=3)
    chg = M.parse_changes(changes_html(CHANGES))
    assert chg["date"].tolist()[0] == pd.Timestamp("2026-12-21")
    r = M.membership_asof(cons, chg, "2026-12-16")
    mem = r["members"]
    assert "SN" in mem.index and pd.isna(mem.loc["SN", "gics_sector"])    # joined, no GICS label yet
    assert "AES" not in mem.index and {"ARE", "MOS"} <= set(mem.index)
    assert {(p["added"], p["removed"]) for p in r["pending"]} == {("LNG", "ARE"), ("ROIV", "MOS")}
    assert "TECH" not in mem.index                                       # old changes are not re-applied
    r2 = M.membership_asof(cons, chg, "2026-12-21")
    assert {"LNG", "ROIV"} <= set(r2["members"].index) and not {"ARE", "MOS"} & set(r2["members"].index)
    assert r2["pending"] == []


def test_a_change_the_table_already_shows_is_not_applied_twice():
    cons = M.parse_constituents(constituents_html([("SN", "SharkNinja", "Consumer Discretionary", "Household Appliances")]
                                                  + BASE[:2]), min_rows=3)
    r = M.membership_asof(cons, M.parse_changes(changes_html(CHANGES)), "2026-12-16")
    assert r["members"].loc["SN", "gics_sector"] == "Consumer Discretionary"
    assert [a for a in r["applied"] if a.get("added") == "SN"] == []


class Resp:
    def __init__(self, status, text):
        self.status_code, self.text, self.content, self.headers = status, text, text.encode(), {}


class Session:
    def __init__(self, pages):
        self.pages, self.urls = pages, []

    def get(self, url, headers=None, timeout=None, **kw):
        self.urls.append(url)
        assert headers["User-Agent"] == S.USER_AGENT                # the generic one, no personal details
        return Resp(200, self.pages[url]) if url in self.pages else Resp(404, "")


def test_nothing_is_fetched_when_robots_txt_disallows_it(tmp_path):
    s = Session({M.ROBOTS_URL: "User-agent: *\nDisallow: /wiki/\n"})
    out = M.fetch_pages(tmp_path, s, log=lambda m: None)
    assert s.urls == [M.ROBOTS_URL]
    assert all(e["status"] == "failed" and "disallows" in e["error"] for e in out.values())


def test_pages_are_fetched_and_checked_when_allowed(tmp_path, monkeypatch):
    monkeypatch.setattr(M.S.time, "sleep", lambda s: None)               # no real waits between retries
    (url_c, name_c, _), (url_h, name_h, _) = M.PAGES["wikipedia_constituents"], M.PAGES["wikipedia_changes"]
    s = Session({M.ROBOTS_URL: "User-agent: *\nDisallow: /w/\nDisallow: /api/\n",
                 url_c: constituents_html(BASE) + "<!-- " + "x" * 100 + " -->", url_h: "<html>no table here" + "y" * 100})
    out = M.fetch_pages(tmp_path, s, log=lambda m: None)
    assert out["wikipedia_constituents"]["status"] == "updated" and (tmp_path / name_c).exists()
    assert out["wikipedia_changes"]["status"] == "failed" and "id=\"changes\"" in out["wikipedia_changes"]["error"]
    assert not (tmp_path / name_h).exists()


def test_build_falls_back_to_the_frozen_labels_without_pages(tmp_path):
    sec = pd.DataFrame({"sid": ["AAA", "BBB", "OLD"], "name": ["a", "b", "o"], "is_current_member": [True, True, False],
                        "gics_sector": ["Energy", "Utilities", None], "gics_sub_industry": ["x", "y", None]})
    g, info = load_membership(tmp_path, "2026-12-16", sec)
    assert info["source"] == "frozen" and list(g.index) == ["AAA", "BBB"] and info["left_since_2026_11_12"] == []
    assert "SPY" in local_universe(g.index, ["LNG"]) and "LNG" in local_universe(g.index, ["LNG"])
