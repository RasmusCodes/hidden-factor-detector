"""Cover image for the project page (public data only): 49 Ken French industries, daily 2016-2026.

Left: the correlations left after removing the market component (PC1), ordered by each industry's
angle in the PC2-PC3 plane, so the hidden clusters show as blocks. Right: the correlation eigenvalues
against the Marchenko-Pastur noise edge.
    python scripts/make_cover.py  ->  reports/figures/cover.png (1600 x 900)
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hfd import nfactors  # noqa: E402
from hfd.pca import fit_pca  # noqa: E402

SURF, INK, INK2, GRID, AXIS = "#fcfcfb", "#0b0b0b", "#52514e", "#e1e0d9", "#c3c2b7"
DIV = LinearSegmentedColormap.from_list("div", ["#104281", "#5598e7", "#f0efec", "#ec8786", "#a8282a"])


def main() -> None:
    X = pd.read_csv(ROOT / "samples" / "industries49_returns.csv", index_col=0, parse_dates=True)
    res = fit_pca(X.to_numpy(), n_components=3, standardize=True)
    L = res.loadings
    order = np.argsort(np.arctan2(L[:, 2], L[:, 1]))
    Z = (X.to_numpy() - res.mean) / res.scale
    v1 = res.components[:, :1]
    resid = Z - (Z @ v1) @ v1.T                       # remove the market component (PC1)
    C = np.corrcoef(resid, rowvar=False)[np.ix_(order, order)]
    eig = res.eigenvalues
    T, N = X.shape
    edge = nfactors.mp_edge(N, T)
    plt.rcParams.update({"font.family": ["Segoe UI", "DejaVu Sans"], "text.parse_math": False})
    fig = plt.figure(figsize=(16, 9), dpi=100, facecolor=SURF)
    ax1 = fig.add_axes([0.04, 0.08, 0.46, 0.82])
    im = ax1.imshow(C, cmap=DIV, vmin=-1, vmax=1, interpolation="nearest")
    names = X.columns[order]
    ax1.set_xticks(range(N))
    ax1.set_yticks(range(N))
    ax1.set_xticklabels(names, rotation=90, fontsize=7.5, color=INK2)
    ax1.set_yticklabels(names, fontsize=7.5, color=INK2)
    ax1.tick_params(length=0)
    for s in ax1.spines.values():
        s.set_visible(False)
    ax1.set_title("49 US industries, daily 2016-2026: correlations left after removing the market", loc="left",
                  fontsize=13, color=INK, fontweight="bold", pad=10)
    cb = fig.colorbar(im, ax=ax1, fraction=0.035, pad=0.02)
    cb.outline.set_visible(False)
    cb.ax.tick_params(colors=INK2, labelsize=9)
    ax2 = fig.add_axes([0.60, 0.14, 0.37, 0.70], facecolor=SURF)
    k = 25
    ax2.bar(np.arange(1, k + 1), eig[:k], color="#2a78d6", width=0.62)
    ax2.axhline(edge, color=INK2, lw=1.4)
    ax2.annotate(f"Marchenko-Pastur noise edge {edge:.2f}", (k, edge), xytext=(0, 6), textcoords="offset points",
                 ha="right", fontsize=11, color=INK2)
    ax2.set_yscale("log")
    ax2.set_yticks([0.2, 0.5, 1, 2, 5, 10, 20])
    ax2.set_yticklabels(["0.2", "0.5", "1", "2", "5", "10", "20"])
    ax2.set_xlabel("principal component", color=INK2, fontsize=11)
    ax2.set_ylabel("eigenvalue (log scale)", color=INK2, fontsize=11)
    ax2.tick_params(colors=INK2, labelsize=10)
    ax2.grid(True, axis="y", color=GRID, lw=0.7)
    for s in ("top", "right"):
        ax2.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax2.spines[s].set_color(AXIS)
    ax2.set_title(f"{int(np.sum(eig > edge))} components rise above the noise; the market carries {eig[0] / eig.sum():.0%}",
                  loc="left", fontsize=13, color=INK, fontweight="bold", pad=10)
    out = ROOT / "reports" / "figures" / "cover.png"
    fig.savefig(out, dpi=100, facecolor=SURF)
    print("wrote", out)


if __name__ == "__main__":
    main()
