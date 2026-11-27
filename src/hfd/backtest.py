"""Rebalancing simulator with drifting weights, delistings and proportional transaction costs.

At each rebalance date t (a close), the book is moved from its drifted weights h to the target w at
a cost of cost_bps per unit of traded value, sum_i |w_i - h_i|. Between rebalances every position
drifts with its own daily return. A position whose returns stop before the end of the holding
period (delisting; the CRSP delisting return is booked on its last row) is sold at that last valid
close and the proceeds earn the risk-free rate until the next rebalance. Missing returns before a
stock's last valid day in the period (trading halts) count as zero.

Cash bookkeeping for one holding period of D days (t = 0..D-1):
    C_t = (C_{t-1} + A_{t-1}) (1 + rf_t),   A_t = value of positions whose last valid day is t < D-1
    V_t = sum over live positions of w_i G_it + C_t,   G_it = prod_{s<=t} (1 + r_is)
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class BacktestResult:
    daily: pd.DataFrame                    # gross, net, cost (on the first day after a rebalance), cash
    rebalances: pd.DataFrame               # per rebalance: turnover, cost, n_assets, cash_before
    end_weights: dict = field(default_factory=dict)


def simulate(returns: pd.DataFrame, rf: pd.Series, targets: dict, cost_bps: float = 10.0,
             end: pd.Timestamp | None = None) -> BacktestResult:
    """Simulate a rebalanced long-only book.

    returns: daily simple returns (index = trading days, columns = assets, NaN = no return).
    rf: daily risk-free return. targets: {rebalance date: pd.Series of weights summing to <= 1
    (any remainder is cash)}; dates must be trading days in `returns`. The last holding period ends
    at `end` (default: the last date of `returns`).
    """
    dates = returns.index
    rf_arr = rf.reindex(dates).fillna(0.0).to_numpy()
    reb_dates = sorted(targets)
    pos = dates.get_indexer(reb_dates)
    if np.any(pos < 0):
        raise ValueError("every rebalance date must be a trading day in `returns`")
    end_pos = len(dates) - 1 if end is None else int(dates.get_indexer([pd.Timestamp(end)], method="pad")[0])
    col_index = pd.Index(returns.columns)
    values = returns.to_numpy(dtype=float)
    h = pd.Series(dtype=float)                 # drifted asset weights before the next rebalance
    cash = 1.0
    out_dates, gross, net, costs, cashs, rows, end_w = [], [], [], [], [], [], {}
    for i, (d, p) in enumerate(zip(reb_dates, pos)):
        w = targets[d].astype(float)
        w = w[w != 0]
        names = w.index.union(h.index)
        tv = float(np.abs(w.reindex(names, fill_value=0.0) - h.reindex(names, fill_value=0.0)).sum())
        cost = cost_bps * 1e-4 * tv
        rows.append({"date": d, "turnover": tv, "cost": cost, "n_assets": int((w > 0).sum()), "cash_before": cash})
        p_next = pos[i + 1] if i + 1 < len(pos) else end_pos
        if p_next <= p:
            continue
        idx = col_index.get_indexer(w.index)
        if np.any(idx < 0):
            raise KeyError("target contains assets without a return column")
        R = values[p + 1: p_next + 1][:, idx]
        D = R.shape[0]
        valid = ~np.isnan(R)
        last = np.where(valid.any(axis=0), D - 1 - np.argmax(valid[::-1], axis=0), -1)
        G = np.cumprod(1.0 + np.where(valid, R, 0.0), axis=0)
        alive = np.arange(D)[:, None] <= last[None, :]
        wv = w.to_numpy()
        pos_val = np.where(alive, wv * G, 0.0)
        delisted = last < D - 1
        sale = np.where(last >= 0, wv * G[np.clip(last, 0, D - 1), np.arange(len(wv))], wv)
        transfer_day = np.where(last >= 0, last + 1, 0)       # first day the proceeds sit in cash
        add = np.zeros(D + 1)
        sel = delisted & (transfer_day > 0)
        np.add.at(add, transfer_day[sel], sale[sel])
        cval = (1.0 - float(wv.sum())) + float(sale[delisted & (transfer_day == 0)].sum())
        rf_blk = rf_arr[p + 1: p_next + 1]
        cash_path = np.empty(D)
        for t in range(D):
            cval = (cval + add[t]) * (1.0 + rf_blk[t])
            cash_path[t] = cval
        V = pos_val.sum(axis=1) + cash_path
        g = V / np.concatenate([[1.0], V[:-1]]) - 1.0
        nt = g.copy()
        nt[0] = (1.0 - cost) * (1.0 + g[0]) - 1.0
        out_dates.extend(dates[p + 1: p_next + 1])
        gross.extend(g)
        net.extend(nt)
        c_arr = np.zeros(D)
        c_arr[0] = cost
        costs.extend(c_arr)
        cashs.extend(cash_path / V)
        hv = pos_val[-1] / V[-1]
        h = pd.Series(hv, index=w.index)
        h = h[h > 0]
        cash = float(cash_path[-1] / V[-1])
        end_w[d] = h
    daily = pd.DataFrame({"gross": gross, "net": net, "cost": costs, "cash": cashs},
                         index=pd.DatetimeIndex(out_dates))
    return BacktestResult(daily, pd.DataFrame(rows).set_index("date"), end_w)
