"""Report figures (PNG, light theme, dataviz reference palette) -> reports/figures/."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "results"
FIG = ROOT / "reports" / "figures"
FIG.mkdir(parents=True, exist_ok=True)

S = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
SURF, INK, INK2, MUTED, GRID, AXIS = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
plt.rcParams.update({
    "font.family": ["Segoe UI", "DejaVu Sans"], "font.size": 10, "axes.facecolor": SURF, "figure.facecolor": SURF,
    "axes.edgecolor": AXIS, "axes.linewidth": 0.8, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
    "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2, "text.color": INK, "axes.titlesize": 11,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.spines.top": False, "axes.spines.right": False,
    "legend.frameon": False, "lines.linewidth": 1.8, "text.parse_math": False,
})


def save(fig, name):
    fig.tight_layout()
    fig.savefig(FIG / name, dpi=150)
    plt.close(fig)
    print("wrote", name)


def e1():
    prof = pd.read_csv(RES / "tables" / "e1_k_profile.csv", index_col=0)
    fig, ax = plt.subplots(figsize=(7.2, 3.6))
    for col, lab, c in (("mean_lnM1", "unconstrained minimum variance", S[0]), ("mean_lnM3", "long-only, 5% cap", S[1])):
        y = 100 * (np.exp(prof[col] - prof.loc[1, col]) - 1)
        ax.plot(prof.index, y, color=c, label=lab)
        ax.annotate(lab, (prof.index[-1], y.iloc[-1]), xytext=(4, 0), textcoords="offset points", va="center", fontsize=8.5, color=INK2)
    ax.axhline(0, color=AXIS, lw=0.8)
    ax.set_xlabel("number of PCA factors k in the covariance model")
    ax.set_ylabel("out-of-sample vol vs k = 1 (%)")
    ax.set_title("E1  Extra factors keep lowering realised minimum-variance risk (61 years, 1964-2024)")
    ax.set_xlim(0, 36)
    ax.legend(loc="lower left", fontsize=8.5)
    save(fig, "e1_k_profile.png")

    w = pd.read_csv(RES / "tables" / "e1_windows.csv")
    fig, ax = plt.subplots(figsize=(7.2, 3.4))
    for i, (col, lab) in enumerate([("PA", "parallel analysis"), ("MP", "Marchenko-Pastur"), ("BN_ICp2", "Bai-Ng ICp2"), ("ER", "eigenvalue ratio")]):
        ax.plot(w["eval_year"], w[col], color=S[i], label=lab, marker="o", ms=3)
    ax.set_ylabel("estimated number of factors")
    ax.set_title("E1  Statistical criteria disagree, and all rise over time")
    ax.legend(ncol=4, fontsize=8.5, loc="upper left")
    save(fig, "e1_criteria.png")


def e2():
    d = pd.read_csv(RES / "e2" / "pairs.csv")
    g = d.groupby("gap")[["S5", "S1"]].mean()
    noise = d.loc[d.gap == 1, "S5_noise"].mean()
    fig, axes = plt.subplots(1, 2, figsize=(8.6, 3.4))
    ax = axes[0]
    ax.plot(g.index, g["S5"], color=S[0], marker="o", ms=4, label="top-5 subspace")
    ax.axhline(noise, color=MUTED, lw=1)
    ax.annotate("same-structure benchmark (gap 1)", (10, noise), xytext=(0, 4), textcoords="offset points", ha="right", fontsize=8, color=INK2)
    ax.set_xlabel("years between the two windows")
    ax.set_ylabel("subspace similarity (mean cos^2)")
    ax.set_ylim(0, 0.7)
    ax.set_title("E2  The top-5 subspace drifts")
    ax = axes[1]
    g1 = d[d.gap == 1]
    med = [g1[f"c{j}"].median() for j in range(1, 11)]
    ax.bar(range(1, 11), med, color=S[0], width=0.7)
    ax.set_xticks(range(1, 11))
    ax.set_xlabel("component (rank order)")
    ax.set_ylabel("median |cos|, adjacent years")
    ax.set_ylim(0, 1)
    ax.set_title("Only PC1 is stable year to year")
    save(fig, "e2_stability.png")


def e3():
    f = pd.read_csv(RES / "e3" / "forecasts_H3_primary_ind_dAR.csv")
    f["month"] = pd.PeriodIndex(f["month"], freq="M").to_timestamp()
    gain = ((f["y"] - f["f_base"]) ** 2 - (f["y"] - f["f_aug"]) ** 2).cumsum()
    fig, ax = plt.subplots(figsize=(7.2, 3.2))
    ax.plot(f["month"], gain * 1e4, color=S[0])
    ax.axhline(0, color=AXIS, lw=0.8)
    ax.set_ylabel("cumulative SSE(base) - SSE(+dAR), x 1e4")
    ax.set_title("E3  Out-of-sample gain from adding the absorption-ratio shift (1950-2026)")
    save(fig, "e3_cumulative_gain.png")


def e4():
    k = json.loads((RES / "key_numbers.json").read_text())
    order = ["EW", "CW", "MV", "ERC", "PRB", "FC"]
    labels = ["equal", "cap", "min var", "risk parity", "PCA risk budget", "factor-neutral"]
    fig, axes = plt.subplots(1, 2, figsize=(9.0, 3.4))
    x = np.arange(len(order))
    for j, (metric, title, fmt) in enumerate((("vol", "Realised volatility", 100), ("sharpe", "Net Sharpe ratio (10 bp)", 1))):
        ax = axes[j]
        for i, (tag, lab) in enumerate((("E4_crsp", "S&P 500 stocks 1964-2024"), ("E4_ind", "49 industries 1964-2026"))):
            m = k[tag]["metrics"]
            ax.bar(x + (i - 0.5) * 0.38, [m[s][metric] * fmt for s in order], width=0.36, color=S[i], label=lab)
        ax.set_xticks(x)
        ax.set_xticklabels(labels, rotation=20, ha="right", fontsize=8.5)
        ax.set_title(("E4  " if j == 0 else "") + title)
        if j == 0:
            ax.set_ylabel("% per year")
            ax.legend(fontsize=8, loc="upper right")
    save(fig, "e4_strategies.png")


def c1():
    t = pd.read_csv(RES / "c1" / "timeline_exploratory.csv", parse_dates=["end"])
    fig, ax = plt.subplots(figsize=(7.2, 3.2))
    ax.plot(t["end"], t["max_abs_corr_ai_rpc123"], color=S[0], marker="o", ms=3)
    ax.axhline(0.6, color=MUTED, lw=1)
    ax.annotate("pre-registered bar 0.6", (t["end"].iloc[0], 0.6), xytext=(0, 4), textcoords="offset points", fontsize=8, color=INK2)
    ax.set_ylim(0, 0.8)
    ax.set_ylabel("max |corr| with residual PCs 1-3")
    ax.set_title("C1 (exploratory)  AI-infrastructure basket vs hidden factors, rolling 1-year windows")
    save(fig, "c1_timeline.png")


if __name__ == "__main__":
    for f in (e1, e2, e3, e4, c1):
        try:
            f()
        except FileNotFoundError as exc:
            print("skipped", f.__name__, exc)
