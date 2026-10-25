"""Does trader-timemachine's forecast predict anything?

For every repo-ORB trade (trader-entry trigger, trader-exit midpoint stop,
1R target, flat by 15:55) on day d, rebuild the Time Machine exactly as the
skill does on that morning: a pool from the prior `pool_days` full sessions,
replays of bars k+1..76, and record its forecast. Then compare with what the
trade really did.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import engine as bt
from .skills_logic import tm_pool, tm_simulate


def calibrate_symbol(dm5: dict, symbol: str, pool_days: int = 59, replays: int = 2000,
                     target_r: float = 1.0, min_pool: int = 20, costs: dict | None = None) -> pd.DataFrame:
    trades = bt.sim_repo_orb(dm5, symbol, target_r=target_r, costs=costs)
    if trades.empty:
        return trades
    dates = list(dm5["dates"])
    rows = []
    for _, t in trades.iterrows():
        d = dates.index(t["date"])
        lo = max(0, d - pool_days)
        if d - lo < min_pool:
            continue
        pool = tm_pool(dm5["O"][lo:d], dm5["H"][lo:d], dm5["L"][lo:d], dm5["C"][lo:d])
        k = int(t["entry_bar"])
        stop = t["entry"] - t["risk"]
        target = t["entry"] + target_r * t["risk"]
        f = tm_simulate(pool, t["entry"], stop, target, k=k, last=76, replays=replays, seed=19 + d)
        rows.append({**t.to_dict(), **{"tm_" + kk: v for kk, v in f.items()}})
    return pd.DataFrame(rows)


def calibration_table(cal: pd.DataFrame, bins: int = 5) -> pd.DataFrame:
    """Forecast lean = p_target / (p_target + p_stop) vs the realised share of
    trades that hit the target among those that hit a side; and forecast avg R
    vs realised R, by quantile bin of the forecast."""
    c = cal.copy()
    c["tm_lean"] = c["tm_p_target"] / (c["tm_p_target"] + c["tm_p_stop"])
    c["bin"] = pd.qcut(c["tm_avg_R"], bins, labels=False, duplicates="drop")
    out = c.groupby("bin").agg(n=("R", "size"), tm_avg_R=("tm_avg_R", "mean"), real_R=("R_gross", "mean"),
                                tm_lean=("tm_lean", "mean"),
                                real_target_share=("reason", lambda s: (s == "target").sum() / max(1, s.isin(["target", "stop"]).sum())))
    return out
