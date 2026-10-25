"""Daily strategies. Inputs are DataFrames indexed by date with open, high,
low, close, volume (prices split- and dividend-consistent), one per symbol.

Each strategy returns a daily net return Series on equity (0 when flat).
Costs: cost_bps per side, charged on every change in position.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .skills_logic import scanner_setups, wilder_rsi


def _costs(pos: pd.Series, cost_bps: float) -> pd.Series:
    return pos.diff().abs().fillna(pos.abs()) * cost_bps * 1e-4


def overnight_intraday(df: pd.DataFrame, cost_bps: float = 1.0) -> pd.DataFrame:
    """Close->open (overnight) and open->close (intraday) legs, each traded daily."""
    on = df["open"] / df["close"].shift(1) - 1
    intra = df["close"] / df["open"] - 1
    c = 2 * cost_bps * 1e-4
    return pd.DataFrame({"overnight": on - c, "intraday": intra - c,
                         "overnight_gross": on, "intraday_gross": intra, "buyhold": df["close"].pct_change()}).dropna()


def turn_of_month(df: pd.DataFrame, before: int = 1, after: int = 3, cost_bps: float = 1.0) -> pd.Series:
    """Long from the close `before+1` trading days before month end to the close of
    the `after`-th trading day of the new month (i.e. holds the last `before` days
    and the first `after` days)."""
    idx = df.index
    s = pd.Series(idx, index=idx)
    month = pd.Series([d.year * 12 + d.month for d in idx], index=idx)
    pos_in_month = s.groupby(month.values).cumcount() + 1
    from_end = s.groupby(month.values).cumcount(ascending=False) + 1
    hold = (from_end <= before) | (pos_in_month <= after)  # the day's return is earned if held into it
    pos = hold.astype(float)
    ret = df["close"].pct_change()
    return (pos * ret - _costs(pos, cost_bps)).fillna(0.0)


def rsi2_connors(df: pd.DataFrame, entry_rsi: float = 10, sma_long: int = 200, sma_exit: int = 5,
                 cost_bps: float = 1.0) -> pd.Series:
    """Buy at the close when close > SMA200 and RSI(2) < entry_rsi; sell at the
    close when close > SMA5. Long only."""
    c = df["close"]
    r2 = wilder_rsi(c, 2)
    up = c > c.rolling(sma_long).mean()
    ex = c > c.rolling(sma_exit).mean()
    pos = np.zeros(len(c))
    p = 0
    for i in range(len(c)):
        if p == 0 and up.iloc[i] and r2.iloc[i] < entry_rsi:
            p = 1
        elif p == 1 and ex.iloc[i]:
            p = 0
        pos[i] = p
    pos = pd.Series(pos, index=c.index).shift(1).fillna(0.0)  # position held during the next day
    ret = c.pct_change().fillna(0.0)
    return pos * ret - _costs(pos, cost_bps)


def faber_sma(closes: pd.DataFrame, months: int = 10, cost_bps: float = 2.0,
              cash: pd.Series | None = None) -> pd.Series:
    """Faber (2007) GTAA: each asset equal weight, held when its month-end close is
    above its `months`-month SMA, else that slice in cash. Monthly rebalance."""
    m = closes.resample("ME").last()
    sig = (m > m.rolling(months).mean()).astype(float)
    w = sig / closes.shape[1]
    w_d = w.reindex(closes.index, method="ffill").shift(1).fillna(0.0)
    rets = closes.pct_change().fillna(0.0)
    cash_r = cash.reindex(closes.index).fillna(0.0) if cash is not None else 0.0
    port = (w_d * rets).sum(axis=1) + (1 - w_d.sum(axis=1)) * cash_r
    turn = w_d.diff().abs().sum(axis=1).fillna(0.0)
    return port - turn * cost_bps * 1e-4


def xs_momentum(closes: pd.DataFrame, members: pd.DataFrame | None = None, lookback: int = 12,
                skip: int = 1, top_frac: float = 0.1, cost_bps: float = 5.0) -> pd.Series:
    """Monthly 12-1 momentum: long the top decile, equal weight, rebalance monthly.
    members: boolean month-end membership matrix (same columns) to avoid survivorship."""
    m = closes.resample("ME").last()
    score = m.shift(skip) / m.shift(lookback) - 1
    if members is not None:
        score = score.where(members.reindex(score.index, method="ffill").reindex(columns=score.columns).fillna(False).astype(bool))
    rank = score.rank(axis=1, pct=True)
    w = (rank > 1 - top_frac).astype(float)
    w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    w_d = w.reindex(closes.index, method="ffill").shift(1).fillna(0.0)
    rets = closes.pct_change().fillna(0.0).clip(-0.95, 3.0)
    turn = w_d.diff().abs().sum(axis=1).fillna(0.0)
    return (w_d * rets).sum(axis=1) - turn * cost_bps * 1e-4


def scanner_event_study(panel: dict, min_price: float = 5.0, min_volume: float = 1e6,
                        cost_bps: float = 5.0, members: dict | None = None) -> pd.DataFrame:
    """trader-scanner's daily setups -> what happened next.
    For every (stock, date) that matches a setup and passes the scanner's
    liquidity filter, record: next session open->close (the pack's day-trade use),
    next close->close, and 5/20-day close->close, each minus the same-day mean of all
    liquid stocks (excess), and the raw value minus round-trip costs."""
    recs = []
    for sym, df in panel.items():
        if len(df) < 60:
            continue
        tags = scanner_setups(df["close"])
        liquid = (df["close"] >= min_price) & (df["volume"] >= min_volume)
        if members is not None and sym in members:
            liquid &= members[sym].reindex(df.index).fillna(False).astype(bool)
        nxt_oc = df["close"].shift(-1) / df["open"].shift(-1) - 1
        f1 = df["close"].shift(-1) / df["close"] - 1
        f5 = df["close"].shift(-5) / df["close"] - 1
        f20 = df["close"].shift(-20) / df["close"] - 1
        base = pd.DataFrame({"sym": sym, "liquid": liquid, "oc1": nxt_oc, "f1": f1, "f5": f5, "f20": f20})
        base = pd.concat([base, tags], axis=1)
        base = base[base["liquid"]].dropna(subset=["oc1", "f1"])
        recs.append(base)
    allr = pd.concat(recs)
    allr.index.name = "date"
    allr = allr.reset_index()
    for col in ("oc1", "f1", "f5", "f20"):
        allr[col + "_x"] = allr[col] - allr.groupby("date")[col].transform("mean")
    return allr


def summarize_events(ev: pd.DataFrame, setups, cost_bps: float = 5.0) -> pd.DataFrame:
    rows = []
    c = 2 * cost_bps * 1e-4
    for s in list(setups) + ["ALL_LIQUID"]:
        sub = ev if s == "ALL_LIQUID" else ev[ev[s]]
        if sub.empty:
            continue
        # cluster by date: mean per date, then mean/SE across dates
        def m_se(col):
            per_day = sub.groupby("date")[col].mean().dropna()
            return per_day.mean(), per_day.std(ddof=1) / np.sqrt(len(per_day)) if len(per_day) > 1 else np.nan
        row = {"setup": s, "n": len(sub), "days": sub["date"].nunique()}
        for col in ("oc1", "f1", "f5", "f20"):
            mu, se = m_se(col)
            mx, sex = m_se(col + "_x")
            row[col + "_net"] = mu - c
            row[col + "_excess"] = mx
            row[col + "_excess_t"] = mx / sex if sex and sex > 0 else np.nan
        rows.append(row)
    return pd.DataFrame(rows)
