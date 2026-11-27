"""CSV import of portfolio holdings and historical returns, with validation reports.

Returns file, either
  wide:  date, AAPL, MSFT, ...          (one column per asset)
  long:  date, asset, return | price    (one row per asset and date)
Values may be returns (decimal or percent) or price levels; the reader detects which and says so.

Holdings file: an asset column (ticker / asset / symbol / name / security / id) plus ONE of
  weight (decimal or percent), market value, or quantity x price;
optionally a sector / group column. Weights are normalised to sum to one (shorts allowed).
"""
from __future__ import annotations

import io as _io
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

ASSET_COLS = ["asset", "ticker", "symbol", "name", "security", "id", "permno", "isin", "cusip"]
WEIGHT_COLS = ["weight", "weights", "w", "allocation", "alloc", "pct", "percent", "%", "share", "portfolio_weight"]
VALUE_COLS = ["value", "market_value", "marketvalue", "mv", "amount", "position", "notional", "exposure"]
QTY_COLS = ["quantity", "qty", "shares", "units", "holding"]
PRICE_COLS = ["price", "last", "close", "px"]
GROUP_COLS = ["sector", "industry", "group", "gics", "gics_sector", "asset_class", "class", "category"]
DATE_COLS = ["date", "dates", "time", "timestamp", "day", "period", "month"]
RET_COLS = ["return", "returns", "ret", "r", "total_return", "tr"]
PX_COLS = ["price", "close", "adj_close", "adjclose", "adj close", "px", "level", "nav"]


@dataclass
class ImportReport:
    kind: str = ""
    frequency: str = ""
    n_assets: int = 0
    n_dates: int = 0
    start: str = ""
    end: str = ""
    messages: list = field(default_factory=list)

    def warn(self, msg: str) -> None:
        self.messages.append("WARNING: " + msg)

    def info(self, msg: str) -> None:
        self.messages.append(msg)

    def text(self) -> str:
        head = (f"{self.kind} | {self.frequency} | {self.n_assets} assets x {self.n_dates} dates"
                f" | {self.start} .. {self.end}")
        return "\n".join([head] + self.messages)


def _read(src) -> pd.DataFrame:
    if isinstance(src, (bytes, bytearray)):
        src = _io.BytesIO(src)
    df = pd.read_csv(src, sep=None, engine="python")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _find(cols, candidates) -> str | None:
    low = {c.lower().strip(): c for c in cols}
    for cand in candidates:
        if cand in low:
            return low[cand]
    return None


def _to_number(s: pd.Series) -> tuple[pd.Series, bool]:
    """Coerce strings like '1,234.5', '2.5%' to floats. Returns (values, had_percent_sign)."""
    if s.dtype.kind in "if":
        return s.astype(float), False
    st = s.astype(str).str.strip()
    pct = st.str.endswith("%").mean() > 0.5
    st = st.str.replace("%", "", regex=False).str.replace(",", "", regex=False).str.replace("−", "-", regex=False)
    st = st.replace({"": np.nan, "nan": np.nan, "NA": np.nan, "N/A": np.nan, "null": np.nan, "-": np.nan})
    vals = pd.to_numeric(st, errors="coerce")
    return (vals / 100.0 if pct else vals), pct


def infer_frequency(index: pd.DatetimeIndex) -> str:
    if len(index) < 3:
        return "unknown"
    gaps = np.diff(index.values).astype("timedelta64[D]").astype(float)
    med = float(np.median(gaps))
    if med <= 1.5:
        return "daily"
    if med <= 8:
        return "weekly"
    if 25 <= med <= 35:
        return "monthly"
    if 85 <= med <= 95:
        return "quarterly"
    return "irregular"


PERIODS_PER_YEAR = {"daily": 252, "weekly": 52, "monthly": 12, "quarterly": 4}


def read_returns_csv(src, kind: str = "auto", percent: str = "auto", min_obs: int = 20) -> tuple[pd.DataFrame, ImportReport]:
    """Read a returns or prices CSV (wide or long) into a dates x assets frame of simple returns."""
    rep = ImportReport()
    df = _read(src)
    dcol = _find(df.columns, DATE_COLS) or df.columns[0]
    acol = _find(df.columns, ASSET_COLS)
    vcol = _find(df.columns, RET_COLS) or _find(df.columns, PX_COLS)
    if acol is not None and vcol is not None and len(df.columns) <= 5:
        rep.info(f"long format detected (date='{dcol}', asset='{acol}', value='{vcol}')")
        if kind == "auto" and _find([vcol], PX_COLS):
            kind = "prices"
        if kind == "auto" and _find([vcol], RET_COLS):
            kind = "returns"
        vals, _ = _to_number(df[vcol])
        df = pd.DataFrame({"date": df[dcol], "asset": df[acol].astype(str).str.strip(), "v": vals})
        dup = df.duplicated(["date", "asset"]).sum()
        if dup:
            rep.warn(f"{dup} duplicate (date, asset) rows; the last one is kept")
        wide = df.drop_duplicates(["date", "asset"], keep="last").pivot(index="date", columns="asset", values="v")
    else:
        wide = df.set_index(dcol)
        for c in wide.columns:
            wide[c], had_pct = _to_number(wide[c])
            if had_pct:
                rep.info(f"column {c}: values had % signs, divided by 100")
    idx = pd.to_datetime(wide.index, errors="coerce")
    bad = int(pd.isna(idx).sum())
    if bad:
        rep.warn(f"{bad} rows with unreadable dates dropped")
    wide = wide[~pd.isna(idx)]
    wide.index = pd.DatetimeIndex(idx[~pd.isna(idx)])
    wide = wide.sort_index()
    dups = int(wide.index.duplicated().sum())
    if dups:
        rep.warn(f"{dups} duplicate dates; the last row is kept")
        wide = wide[~wide.index.duplicated(keep="last")]
    wide = wide.apply(pd.to_numeric, errors="coerce").astype(float)
    wide.columns = [str(c).strip() for c in wide.columns]
    allv = wide.to_numpy().ravel()
    allv = allv[~np.isnan(allv)]
    if allv.size == 0:
        raise ValueError("no numeric values found")
    if kind == "auto":
        looks_like_prices = (allv > 0).all() and np.median(allv) > 1.5
        kind = "prices" if looks_like_prices else "returns"
        rep.info(f"values look like {kind} (median {np.median(allv):.4g}, min {allv.min():.4g})")
    if kind == "prices":
        nonpos = int((wide <= 0).sum().sum())
        if nonpos:
            rep.warn(f"{nonpos} non-positive prices set to missing")
            wide = wide.where(wide > 0)
        rets = wide.pct_change(fill_method=None).iloc[1:]
        rep.info("converted prices to simple returns (first date dropped)")
    else:
        rets = wide
        absv = np.abs(allv)
        is_pct = percent == "yes" or (percent == "auto" and np.median(absv) > 0.05 and np.quantile(absv, 0.99) > 1.5)
        if is_pct:
            rets = rets / 100.0
            rep.info("returns look like percentages (median |r| above 5%): divided by 100")
    rets = rets.dropna(how="all")
    big = int((rets.abs() > 1.0).sum().sum())
    if big:
        rep.warn(f"{big} returns above 100% in absolute value; check splits or units")
    counts = rets.notna().sum()
    short = counts[counts < min_obs].index.tolist()
    if short:
        rep.warn(f"dropped {len(short)} assets with fewer than {min_obs} observations: {', '.join(short[:10])}")
        rets = rets.drop(columns=short)
    miss = rets.isna().mean()
    if (miss > 0.2).any():
        rep.warn("assets with >20% missing returns: " + ", ".join(f"{a} ({m:.0%})" for a, m in miss[miss > 0.2].items()))
    rep.kind = kind
    rep.frequency = infer_frequency(rets.index)
    rep.n_assets, rep.n_dates = rets.shape[1], rets.shape[0]
    rep.start, rep.end = str(rets.index.min().date()), str(rets.index.max().date())
    return rets, rep


def read_holdings_csv(src) -> tuple[pd.DataFrame, ImportReport]:
    """Read holdings into a frame with columns asset, weight[, group]."""
    rep = ImportReport(kind="holdings")
    df = _read(src)
    acol = _find(df.columns, ASSET_COLS) or df.columns[0]
    gcol = _find(df.columns, GROUP_COLS)
    wcol = _find(df.columns, WEIGHT_COLS)
    vcol = _find(df.columns, VALUE_COLS)
    qcol, pcol = _find(df.columns, QTY_COLS), _find(df.columns, PRICE_COLS)
    out = pd.DataFrame({"asset": df[acol].astype(str).str.strip()})
    if wcol is not None:
        w, had_pct = _to_number(df[wcol])
        s = float(np.nansum(w))
        if not had_pct and 50 < s < 150:
            w = w / 100.0
            rep.info(f"weights sum to {s:.1f}: read as percentages")
        out["weight"] = w
    elif vcol is not None:
        v, _ = _to_number(df[vcol])
        out["weight"] = v / np.nansum(v)
        rep.info(f"weights from market values ('{vcol}')")
    elif qcol is not None and pcol is not None:
        q, _ = _to_number(df[qcol])
        p, _ = _to_number(df[pcol])
        v = q * p
        out["weight"] = v / np.nansum(v)
        rep.info(f"weights from quantity x price ('{qcol}' x '{pcol}')")
    else:
        rep.warn("no weight, value or quantity column found: equal weights assumed")
        out["weight"] = 1.0 / len(out)
    if gcol is not None:
        out["group"] = df[gcol].astype(str).str.strip()
    nan = out["weight"].isna().sum()
    if nan:
        rep.warn(f"{nan} holdings without a readable weight dropped")
        out = out.dropna(subset=["weight"])
    if out["asset"].duplicated().any():
        rep.warn("duplicate assets aggregated: " + ", ".join(out.loc[out["asset"].duplicated(), "asset"].unique()[:10]))
        agg = {"weight": "sum"}
        if "group" in out:
            agg["group"] = "first"
        out = out.groupby("asset", as_index=False, sort=False).agg(agg)
    s = float(out["weight"].sum())
    if abs(s - 1.0) > 0.01:
        rep.warn(f"weights summed to {s:.4f}; rescaled to 1")
    out["weight"] = out["weight"] / s
    if (out["weight"] < 0).any():
        rep.info(f"short positions: gross {out['weight'].abs().sum():.2f}, net 1.00")
    rep.n_assets = len(out)
    return out.reset_index(drop=True), rep


def align_portfolio(holdings: pd.DataFrame, returns: pd.DataFrame) -> tuple[pd.Series, ImportReport]:
    """Weights indexed like the returns columns; holdings without returns are dropped and the rest
    renormalised (reported)."""
    rep = ImportReport(kind="alignment")
    w = holdings.set_index("asset")["weight"]
    missing = [a for a in w.index if a not in returns.columns]
    if missing:
        rep.warn(f"{len(missing)} holdings have no return series and were dropped: {', '.join(missing[:15])}"
                 f" ({w[missing].sum():.1%} of weight)")
        w = w.drop(missing)
    if w.empty:
        raise ValueError("no holding has a return series")
    w = w / w.sum()
    extra = [c for c in returns.columns if c not in w.index]
    if extra:
        rep.info(f"{len(extra)} return series are not held (kept for the factor analysis of the universe)")
    rep.n_assets = len(w)
    return w, rep
