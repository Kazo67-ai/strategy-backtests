"""Intraday strategies on index ETFs (SPY / QQQ), 1-minute full-session matrices.

1. noise_area(): Zarattini, Aziz, Barbon (2024) "Beat the Market" SPY
   intraday momentum. Bounds from the average absolute move from the open
   at each minute over the prior 14 days; checks only every 30 minutes;
   trailing stop at max(bound, VWAP); flat at the close; volatility-targeted
   leverage capped at 4x.
2. intraday_momentum(): Gao, Han, Li, Zhou (2018). Sign of the return from
   the prior close to 10:00 decides the 15:30-16:00 trade.
3. orb_5min(): Zarattini & Aziz (2023) 5-minute ORB on QQQ: direction of the
   first 5-minute candle, entry at 9:35, stop at the other side of the range,
   10R target, else the close.

All return a daily DataFrame with gross and net return on equity.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _vwap(dm):
    tp = (dm["H"] + dm["L"] + dm["C"]) / 3
    v = np.where(dm["V"] > 0, dm["V"], 1e-9)
    return np.cumsum(tp * v, axis=1) / np.cumsum(v, axis=1)


def noise_area(dm, lookback=14, check_every=30, first_check=30, target_vol=0.02, max_lev=4.0,
               vol_lookback=14, comm_per_share=0.0035, slip_per_share=0.001, use_vwap=True,
               allow_short=True, gap_adjust=True, vm=1.0, entry_vwap=True):
    """Spec: docs/strategy_specs.md section 2 (paper + authors' Python code).
    dm: 1-min matrices (D, 390). Decisions at the CLOSE of minute
    first_check-1, first_check-1+check_every, ... (10:00, 10:30, ... 15:30)
    and filled at that close (the paper's convention; costs charged).
    Returns DataFrame indexed by date with columns ret_gross, ret_net, lev, trades."""
    O, H, L, C = dm["O"], dm["H"], dm["L"], dm["C"]
    D, T = C.shape
    open_ = O[:, 0]
    prev_close = np.r_[np.nan, C[:-1, -1]]
    move = np.abs(C / open_[:, None] - 1)  # (D, T)
    sigma = pd.DataFrame(move).rolling(lookback, min_periods=lookback).mean().shift(1).values
    if gap_adjust:
        ub_base = np.fmax(open_, prev_close)
        lb_base = np.fmin(open_, prev_close)
    else:
        ub_base = lb_base = open_
    UB = ub_base[:, None] * (1 + vm * sigma)
    LB = lb_base[:, None] * (1 - vm * sigma)
    vw = _vwap(dm)
    daily_close = C[:, -1]
    dret = pd.Series(daily_close).pct_change()
    vol = dret.rolling(vol_lookback, min_periods=vol_lookback).std().shift(1).values
    checks = list(range(first_check - 1, T - 1, check_every))  # 10:00 ... 15:30 closes (index 29, 59, ...)
    rows = []
    for d in range(D):
        if np.isnan(sigma[d]).any() or not np.isfinite(vol[d]) or vol[d] <= 0 or not np.isfinite(prev_close[d]):
            continue
        lev = min(max_lev, target_vol / vol[d])
        pos = 0
        entry = 0.0
        pnl = 0.0
        costs = 0.0
        ntr = 0
        for m in checks:
            px = C[d, m]
            if pos == 1:
                stop = max(UB[d, m], vw[d, m]) if use_vwap else UB[d, m]
                if px < stop:
                    pnl += px / entry - 1
                    costs += (comm_per_share + slip_per_share) / px
                    pos = 0
            elif pos == -1:
                stop = min(LB[d, m], vw[d, m]) if use_vwap else LB[d, m]
                if px > stop:
                    pnl += 1 - px / entry
                    costs += (comm_per_share + slip_per_share) / px
                    pos = 0
            if pos == 0:
                # authors' code: long needs close > UB and > VWAP; short close < LB and < VWAP
                if px > UB[d, m] and (not entry_vwap or px > vw[d, m]):
                    pos, entry = 1, px
                elif allow_short and px < LB[d, m] and (not entry_vwap or px < vw[d, m]):
                    pos, entry = -1, px
                if pos != 0:
                    costs += (comm_per_share + slip_per_share) / px
                    ntr += 1
        if pos != 0:
            px = C[d, -1]
            pnl += (px / entry - 1) if pos == 1 else (1 - px / entry)
            costs += (comm_per_share + slip_per_share) / px
        rows.append((dm["dates"][d], lev * pnl, lev * (pnl - costs), lev, ntr))
    return pd.DataFrame(rows, columns=["date", "ret_gross", "ret_net", "lev", "trades"]).set_index("date")


def intraday_momentum(dm, signal_end=30, trade_start=360, cost_bps=1.0, use_overnight=True,
                      also_12th=False):
    """Sign of r1 = C[10:00]/prev close - 1 (or /open if use_overnight=False).
    Trade from the close of minute trade_start-1 (15:30) to the close.
    also_12th: add the 15:00-15:30 return as a second predictor (sum of signs)."""
    O, C = dm["O"], dm["C"]
    prev_close = np.r_[np.nan, C[:-1, -1]]
    base = prev_close if use_overnight else O[:, 0]
    r1 = C[:, signal_end - 1] / base - 1
    sig = np.sign(r1)
    if also_12th:
        r12 = C[:, trade_start - 1] / C[:, trade_start - 31] - 1
        sig = np.sign(np.sign(r1) + np.sign(r12))
    rl = C[:, -1] / C[:, trade_start - 1] - 1
    gross = sig * rl
    net = gross - np.where(sig != 0, 2 * cost_bps * 1e-4, 0.0)
    out = pd.DataFrame({"date": dm["dates"], "ret_gross": gross, "ret_net": net, "signal": sig})
    return out.dropna().set_index("date")


def orb_5min(dm, target_r=10.0, risk_pct=0.01, max_lev=4.0, comm_per_share=0.0005,
             slip_per_share=0.0, allow_short=True, or_minutes=5):
    """Zarattini & Aziz (2023) style. Entry at the open of minute or_minutes
    (9:35) in the direction of the first candle; stop at the other side of the
    range; target_r x risk; else the close. Size: risk_pct of equity at the
    stop, capped at max_lev. Returns daily ret_gross / ret_net and R."""
    O, H, L, C = dm["O"], dm["H"], dm["L"], dm["C"]
    D, T = C.shape
    k = or_minutes
    rows = []
    for d in range(D):
        o, c = O[d, 0], C[d, k - 1]
        if c == o:
            continue
        s = 1 if c > o else -1
        if s < 0 and not allow_short:
            continue
        hi, lo = H[d, :k].max(), L[d, :k].min()
        entry = O[d, k]
        stop = lo if s > 0 else hi
        risk = (entry - stop) * s
        if risk <= 0:
            continue
        tgt = entry + s * target_r * risk
        exitp = C[d, -1]
        for j in range(k, T):
            if s > 0:
                if L[d, j] <= stop:
                    exitp = min(stop, O[d, j]) if j > k else stop; break
                if H[d, j] >= tgt:
                    exitp = max(tgt, O[d, j]); break
            else:
                if H[d, j] >= stop:
                    exitp = max(stop, O[d, j]) if j > k else stop; break
                if L[d, j] <= tgt:
                    exitp = min(tgt, O[d, j]); break
        lev = min(max_lev, risk_pct * entry / risk)
        g = s * (exitp / entry - 1)
        cst = 2 * (comm_per_share + slip_per_share) / entry
        R = s * (exitp - entry) / risk
        rows.append((dm["dates"][d], lev * g, lev * (g - cst), lev, R, s))
    return pd.DataFrame(rows, columns=["date", "ret_gross", "ret_net", "lev", "R", "side"]).set_index("date")
