"""Plotly figure builders for the dashboard.

Colours: the dataviz reference palette, unchanged (categorical slots in fixed order, blue
sequential ramp, blue <-> red diverging with a grey midpoint), with selected dark-mode steps.
One y-axis per chart; thin marks; hairline grid; legends for two or more series.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go

LIGHT = {
    "surface": "#fcfcfb", "text": "#0b0b0b", "text2": "#52514e", "muted": "#898781",
    "grid": "#e1e0d9", "axis": "#c3c2b7", "mid": "#f0efec",
    "series": ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"],
    "div": [[0.0, "#104281"], [0.25, "#5598e7"], [0.5, "#f0efec"], [0.75, "#ec8786"], [1.0, "#a8282a"]],
    "seq": [[0.0, "#cde2fb"], [0.5, "#3987e5"], [1.0, "#0d366b"]],
}
DARK = {
    "surface": "#1a1a19", "text": "#f0efec", "text2": "#c3c2b7", "muted": "#898781",
    "grid": "#2c2c2a", "axis": "#383835", "mid": "#383835",
    "series": ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#0ca30c", "#9085e9", "#e66767"],
    "div": [[0.0, "#86b6ef"], [0.25, "#2a78d6"], [0.5, "#383835"], [0.75, "#c94242"], [1.0, "#f0a3a2"]],
    "seq": [[0.0, "#184f95"], [0.5, "#3987e5"], [1.0, "#cde2fb"]],
}
FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'


def theme(dark: bool) -> dict:
    return DARK if dark else LIGHT


def style(fig: go.Figure, dark: bool, title: str | None = None, height: int = 380,
          ytitle: str | None = None, xtitle: str | None = None, legend: bool = True) -> go.Figure:
    t = theme(dark)
    fig.update_layout(
        template="none", height=height, margin=dict(l=16, r=16, t=56 if title else 16, b=16, autoexpand=True),
        paper_bgcolor=t["surface"], plot_bgcolor=t["surface"],
        font=dict(family=FONT, color=t["text"], size=13),
        title=dict(text=title, font=dict(size=15, color=t["text"]), x=0, xanchor="left") if title else None,
        legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="left", x=0, font=dict(color=t["text2"])),
        showlegend=legend, hoverlabel=dict(font=dict(family=FONT)),
    )
    # automargin: the plot area shrinks so tick labels and axis titles are never clipped
    fig.update_xaxes(gridcolor=t["grid"], linecolor=t["axis"], zerolinecolor=t["axis"], tickfont=dict(color=t["text2"]),
                     automargin=True, title=dict(text=xtitle, font=dict(color=t["text2"])) if xtitle else None)
    fig.update_yaxes(gridcolor=t["grid"], linecolor=t["axis"], zerolinecolor=t["axis"], tickfont=dict(color=t["text2"]),
                     automargin=True, title=dict(text=ytitle, font=dict(color=t["text2"])) if ytitle else None)
    return fig


def beta_bars(tab: pd.DataFrame, dark: bool, title: str = "Factor betas (95% CI, Newey-West)") -> go.Figure:
    t = theme(dark)
    d = tab.iloc[::-1]
    fig = go.Figure(go.Bar(
        x=d["beta"], y=d.index, orientation="h", marker=dict(color=t["series"][0], cornerradius=4),
        error_x=dict(type="data", array=1.96 * d["se"], color=t["text2"], thickness=1.5, width=4),
        customdata=np.column_stack([d["t"], d["p"]]),
        hovertemplate="%{y}: beta %{x:.3f}<br>t %{customdata[0]:.2f}, p %{customdata[1]:.3f}<extra></extra>"))
    fig.add_vline(x=0, line_color=t["axis"], line_width=1)
    return style(fig, dark, title, height=max(260, 34 * len(d) + 80), legend=False, xtitle="beta")


def signed_bars(s: pd.Series, dark: bool, title: str, xtitle: str, fmt: str = ".1%") -> go.Figure:
    t = theme(dark)
    d = s.iloc[::-1]
    fig = go.Figure(go.Bar(x=d.to_numpy(), y=[str(i) for i in d.index], orientation="h",
                           marker=dict(color=t["series"][0], cornerradius=4),
                           hovertemplate="%{y}: %{x:" + fmt + "}<extra></extra>"))
    fig.add_vline(x=0, line_color=t["axis"], line_width=1)
    fig.update_xaxes(tickformat=fmt)
    return style(fig, dark, title, height=max(240, 30 * len(d) + 80), legend=False, xtitle=xtitle)


def scree(eigs: np.ndarray, dark: bool, edge: float | None = None, pa: np.ndarray | None = None,
          k_show: int = 30, log: bool = True) -> go.Figure:
    t = theme(dark)
    k = min(k_show, len(eigs))
    x = np.arange(1, k + 1)
    fig = go.Figure(go.Bar(x=x, y=eigs[:k], name="eigenvalue", marker=dict(color=t["series"][0], cornerradius=3),
                           hovertemplate="PC%{x}: %{y:.2f}<extra></extra>"))
    if pa is not None:
        fig.add_trace(go.Scatter(x=x, y=pa[:k], mode="lines+markers", name="parallel analysis (95th pct)",
                                 line=dict(color=t["series"][1], width=2), marker=dict(size=8),
                                 hovertemplate="PC%{x}: permutation threshold %{y:.2f}<extra></extra>"))
    if edge is not None:
        fig.add_hline(y=edge, line_color=t["text2"], line_width=1.5,
                      annotation_text=f"Marchenko-Pastur edge {edge:.2f}", annotation_position="top right",
                      annotation_font_color=t["text2"])
    fig = style(fig, dark, "Scree plot (correlation eigenvalues)", xtitle="component", ytitle="eigenvalue")
    if log:
        vals = [v for v in (0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500)
                if 0.5 * float(np.min(eigs[:k])) <= v <= 2 * float(np.max(eigs[:k]))]
        fig.update_yaxes(type="log", tickvals=vals, ticktext=[f"{v:g}" for v in vals])
    return fig


def heatmap(df: pd.DataFrame, dark: bool, title: str, zmax: float | None = None, height: int | None = None,
            fmt: str = ".2f", colorbar_title: str = "") -> go.Figure:
    t = theme(dark)
    z = df.to_numpy(dtype=float)
    zm = float(np.nanmax(np.abs(z))) if zmax is None else zmax
    fig = go.Figure(go.Heatmap(z=z, x=[str(c) for c in df.columns], y=[str(i) for i in df.index], zmin=-zm, zmax=zm,
                               zmid=0, colorscale=t["div"], xgap=1, ygap=1,
                               colorbar=dict(title=colorbar_title, tickfont=dict(color=t["text2"]), outlinewidth=0),
                               hovertemplate="%{y} / %{x}: %{z:" + fmt + "}<extra></extra>"))
    fig.update_yaxes(autorange="reversed", showgrid=False)
    fig.update_xaxes(showgrid=False, side="bottom")
    h = height or max(320, min(900, 16 * len(df) + 120))
    return style(fig, dark, title, height=h, legend=False)


def lines(df: pd.DataFrame, dark: bool, title: str, ytitle: str = "", fmt: str = ".2f", height: int = 380,
          colors: dict | None = None) -> go.Figure:
    """Up to 8 series, colour fixed per series name (colors maps name -> slot index)."""
    t = theme(dark)
    fig = go.Figure()
    for i, c in enumerate(df.columns[:8]):
        slot = (colors or {}).get(c, i) % 8
        fig.add_trace(go.Scatter(x=df.index, y=df[c], mode="lines", name=str(c),
                                 line=dict(color=t["series"][slot], width=2),
                                 hovertemplate=str(c) + ": %{y:" + fmt + "}<extra></extra>"))
    fig.update_layout(hovermode="x unified")
    return style(fig, dark, title, height=height, ytitle=ytitle, legend=len(df.columns) > 1)


def grouped_bars(df: pd.DataFrame, dark: bool, title: str, ytitle: str = "", fmt: str = ".2%") -> go.Figure:
    """Columns = series (fixed slot order), index = categories."""
    t = theme(dark)
    fig = go.Figure()
    for i, c in enumerate(df.columns[:8]):
        fig.add_trace(go.Bar(x=[str(x) for x in df.index], y=df[c], name=str(c),
                             marker=dict(color=t["series"][i], cornerradius=3),
                             hovertemplate=str(c) + " / %{x}: %{y:" + fmt + "}<extra></extra>"))
    fig.update_layout(barmode="group", bargap=0.25, bargroupgap=0.08)
    fig.update_yaxes(tickformat=fmt)
    return style(fig, dark, title, ytitle=ytitle, legend=len(df.columns) > 1)
