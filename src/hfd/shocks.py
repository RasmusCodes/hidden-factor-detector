"""Historical factor shock simulator.

For a past episode, the identified factors' cumulative moves over the episode are applied to the
portfolio's CURRENT factor betas: predicted return = sum_k beta_k * move_k (a linear, first-order
approximation; it ignores compounding inside the episode, alpha and specific risk). If the
portfolio's own returns cover the episode, the realised return is shown next to the prediction so
the user can see how much the factor model explains.

Episode dates are close-to-close windows (start = last close before the shock).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

EPISODES = [
    ("Black Monday 1987", "1987-10-14", "1987-10-19"),
    ("Dot-com bust (S&P peak to trough)", "2000-03-24", "2002-10-09"),
    ("Global financial crisis (peak to trough)", "2007-10-09", "2009-03-09"),
    ("Lehman month", "2008-09-12", "2008-10-10"),
    ("US downgrade 2011", "2011-07-22", "2011-08-08"),
    ("Taper tantrum 2013", "2013-05-21", "2013-06-24"),
    ("China devaluation 2015", "2015-08-17", "2015-08-25"),
    ("Volmageddon 2018", "2018-01-26", "2018-02-08"),
    ("Q4 2018 sell-off", "2018-09-20", "2018-12-24"),
    ("COVID crash 2020", "2020-02-19", "2020-03-23"),
    ("Vaccine rotation Nov 2020", "2020-11-06", "2020-11-13"),
    ("2022 rate shock (S&P peak to trough)", "2022-01-03", "2022-10-12"),
    ("SVB / regional banks 2023", "2023-03-08", "2023-03-17"),
    ("AI unwind and yen carry 2024", "2024-07-10", "2024-08-05"),
    ("DeepSeek day 2025", "2025-01-24", "2025-01-27"),
    ("Tariff shock April 2025", "2025-04-02", "2025-04-08"),
]


def episode_table() -> pd.DataFrame:
    return pd.DataFrame(EPISODES, columns=["episode", "start", "end"]).set_index("episode")


def episode_moves(F: pd.DataFrame, start: str, end: str) -> tuple[pd.Series, int]:
    """Cumulative factor returns over (start, end]; NaN for factors without full data."""
    blk = F.loc[(F.index > pd.Timestamp(start)) & (F.index <= pd.Timestamp(end))]
    if blk.empty:
        return pd.Series(np.nan, index=F.columns), 0
    full = blk.notna().all()
    moves = (1.0 + blk.fillna(0.0)).prod() - 1.0
    return moves.where(full), len(blk)


def simulate_episode(betas: pd.Series, F: pd.DataFrame, start: str, end: str,
                     portfolio_returns: pd.Series | None = None) -> dict:
    moves, ndays = episode_moves(F[betas.index], start, end)
    contrib = betas * moves
    out = {"days": ndays, "moves": moves, "contributions": contrib,
           "predicted": float(contrib.sum(skipna=True)), "missing_factors": list(moves[moves.isna()].index)}
    if portfolio_returns is not None:
        pr = portfolio_returns.loc[(portfolio_returns.index > pd.Timestamp(start)) & (portfolio_returns.index <= pd.Timestamp(end))]
        out["realised"] = float((1 + pr).prod() - 1) if len(pr) and pr.notna().all() and len(pr) >= max(1, ndays - 1) else np.nan
    return out


def all_episodes(betas: pd.Series, F: pd.DataFrame, portfolio_returns: pd.Series | None = None) -> pd.DataFrame:
    """One row per episode. `predicted` is NaN when any factor lacks data for the episode (the
    prediction would silently drop that factor's contribution); `partial` then gives the sum over
    the factors that do exist, for reference only."""
    rows = []
    for name, s, e in EPISODES:
        r = simulate_episode(betas, F, s, e, portfolio_returns)
        if r["days"] == 0:
            continue
        complete = not r["missing_factors"]
        rows.append({"episode": name, "start": s, "end": e, "days": r["days"],
                     "predicted": r["predicted"] if complete else np.nan,
                     "partial": np.nan if complete else r["predicted"],
                     "realised": r.get("realised", np.nan),
                     "factors_missing": ", ".join(r["missing_factors"])})
    return pd.DataFrame(rows).set_index("episode") if rows else pd.DataFrame()


def custom_shock(betas: pd.Series, sigmas: pd.Series, shock_in_sigmas: dict) -> pd.Series:
    """Contribution of user-defined factor shocks expressed in standard deviations of each factor."""
    s = pd.Series(shock_in_sigmas, dtype=float).reindex(betas.index).fillna(0.0)
    return betas * s * sigmas.reindex(betas.index)


def pc_shock(loadings: pd.DataFrame, w: pd.Series, component: str, size_sd: float,
             scale: pd.Series | None = None) -> tuple[pd.Series, float]:
    """Move every asset by `size_sd` standard deviations of one principal component score.

    For covariance PCA, loadings = V sqrt(lambda): asset moves = loading * size_sd. For correlation
    PCA, pass the asset volatilities as `scale` to return asset moves in return units."""
    mv = loadings[component] * size_sd
    if scale is not None:
        mv = mv * scale.reindex(mv.index)
    port = float((w.reindex(mv.index).fillna(0.0) * mv).sum())
    return mv, port
