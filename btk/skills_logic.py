"""The day-trader-skill pack's rules, vectorised for backtesting.

- scanner_setups(): trader-scanner's five daily setups (find_setups in
  trader-scanner/scan.py), computed for every date at once. A test checks it
  against the repo's own find_setups on real closes.
- tm_simulate(): trader-timemachine's Monte Carlo (simulate in
  timemachine.py): every remaining 5-min bar drawn independently from the
  same slot +-2 of the prior full sessions, stop checked before target.
  Vectorised with numpy; a test checks it against the repo's own simulate.
- budget_shares(): trader-budget's sizing (max loss per trade / risk a share,
  whole shares, position cap, cash buffer).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


# ----------------------------------------------------------------------------
# trader-scanner: daily setups
# ----------------------------------------------------------------------------

def wilder_rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """Wilder RSI with the scanner's initialisation: simple mean of the first n
    changes, then Wilder smoothing. NaN until n+1 closes exist."""
    c = close.values.astype(float)
    out = np.full(len(c), np.nan)
    if len(c) < n + 1:
        return pd.Series(out, index=close.index)
    d = np.diff(c)
    g = np.maximum(d, 0.0)
    lo = np.maximum(-d, 0.0)
    ag, al = g[:n].mean(), lo[:n].mean()
    out[n] = 100 - 100 / (1 + ag / al) if al else 100.0
    for i in range(n, len(d)):
        ag = (ag * (n - 1) + g[i]) / n
        al = (al * (n - 1) + lo[i]) / n
        out[i + 1] = 100 - 100 / (1 + ag / al) if al else 100.0
    return pd.Series(out, index=close.index)


def scanner_setups(close: pd.Series) -> pd.DataFrame:
    """Boolean columns per date, each evaluated with closes up to and including
    that date (so a signal on date t is known after t's close)."""
    c = close.astype(float)
    hi20 = c.shift(1).rolling(20).max()
    ma20 = c.rolling(20).mean()
    ma20_prev = c.shift(1).rolling(20).mean()
    run = c.shift(5) / c.shift(15) - 1
    rng5 = (c.rolling(5).max() - c.rolling(5).min()) / c
    r = wilder_rsi(c)
    r_prev = r.shift(1)
    out = pd.DataFrame(index=c.index)
    out["breakout_20d"] = c > hi20
    out["bull_flag"] = (run > 0.10) & (rng5 < 0.05)
    out["reclaim_ma20"] = (c.shift(1) < ma20_prev) & (c > ma20)
    out["oversold"] = r < 30
    out["oversold_bounce"] = (r_prev < 30) & (c > c.shift(1))
    valid = c.notna() & c.shift(20).notna()
    return out & valid.values[:, None]


# ----------------------------------------------------------------------------
# trader-timemachine: vectorised Monte Carlo
# ----------------------------------------------------------------------------

SESSION_BARS = 78


def tm_pool(O, H, L, C):
    """Pool of bar ratios from full 5-min sessions (arrays shaped (S, 78)).
    Returns ratios shaped (78, S, 4): (o, h, l, c) / previous bar close."""
    pc = C[:, :-1]
    rat = np.stack([O[:, 1:] / pc, H[:, 1:] / pc, L[:, 1:] / pc, C[:, 1:] / pc], axis=-1)  # (S, 77, 4)
    pool = np.full((SESSION_BARS, O.shape[0], 4), np.nan)
    pool[1:] = np.transpose(rat, (1, 0, 2))
    return pool


def tm_simulate(pool, entry, stop, target, k, last, replays=4000, seed=19, window=2):
    """Long only. Bars k+1..last drawn from slot i+-window (clipped to 1..77),
    a random past session each draw. Returns p_target, p_stop, p_neither, avg_R."""
    rng = np.random.default_rng(seed)
    S = pool.shape[1]
    risk = entry - stop
    r_t = (target - entry) / risk
    p = np.full(replays, float(entry))
    outcome = np.zeros(replays, dtype=np.int8)  # 0 open, 1 target, -1 stop
    for i in range(k + 1, last + 1):
        if window:
            slots = np.clip(i + rng.integers(-window, window + 1, replays), 1, SESSION_BARS - 1)
        else:
            slots = np.full(replays, i)
        sess = rng.integers(0, S, replays)
        bar = pool[slots, sess]  # (replays, 4)
        hi, lo = p * bar[:, 1], p * bar[:, 2]
        open_ = outcome == 0
        st = open_ & (lo <= stop)
        tg = open_ & ~st & (hi >= target)
        outcome[st] = -1
        outcome[tg] = 1
        p = p * bar[:, 3]
    R = np.where(outcome == 1, r_t, np.where(outcome == -1, -1.0, (p - entry) / risk))
    return {"p_target": float((outcome == 1).mean()), "p_stop": float((outcome == -1).mean()),
            "p_neither": float((outcome == 0).mean()), "avg_R": float(R.mean())}


# ----------------------------------------------------------------------------
# trader-budget: sizing
# ----------------------------------------------------------------------------

def budget_shares(entry, risk_per_share, budget, max_loss, max_position_pct=75.0,
                  cash_buffer_pct=10.0, fractional=False):
    """Shares = floor(max_loss / risk), capped by max_position_pct of the
    budget and by cash after the buffer. 0 if nothing fits."""
    q = max_loss / risk_per_share
    cap_pos = budget * max_position_pct / 100.0 / entry
    cap_cash = budget * (1 - cash_buffer_pct / 100.0) / entry
    q = min(q, cap_pos, cap_cash)
    return q if fractional else float(np.floor(q))
