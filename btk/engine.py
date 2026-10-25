"""Vectorised intraday backtest engine.

Data model: one symbol at a time, regular-session bars reshaped into
(days x bars_per_day) matrices O, H, L, C, V. Only FULL sessions are kept
(390 one-minute bars or 78 five-minute bars), so half days are skipped.

Every simulator returns a trades DataFrame with one row per trade:
date, symbol, side (+1 long / -1 short), entry, exit, risk (per share, >0),
R (net of costs), ret (net return on notional), plus strategy columns.

Cost model (per share, per side): commission + slippage, where slippage is
max(slip_cents, slip_bps * price). Both are charged on entry AND exit.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

NY = "America/New_York"


# ----------------------------------------------------------------------------
# data shaping
# ----------------------------------------------------------------------------

def to_rth(df: pd.DataFrame) -> pd.DataFrame:
    """df: DatetimeIndex (tz-aware or naive NY) + open/high/low/close/volume.
    Returns regular-session bars only, index tz-aware NY."""
    idx = df.index
    if idx.tz is None:
        idx = idx.tz_localize(NY)
    else:
        idx = idx.tz_convert(NY)
    df = df.copy()
    df.index = idx
    mins = idx.hour * 60 + idx.minute
    df = df[(mins >= 570) & (mins < 960)]
    return df[["open", "high", "low", "close", "volume"]].astype(float)


def day_matrix(df: pd.DataFrame, bar_minutes: int = 1):
    """Reshape RTH bars into full-session matrices.
    Returns dict(dates, O, H, L, C, V) with arrays shaped (D, T)."""
    T = 390 // bar_minutes
    df = to_rth(df)
    if df.empty:
        return None
    mins = df.index.hour * 60 + df.index.minute
    slot = ((mins - 570) // bar_minutes).astype(int)
    dates = df.index.date
    frame = pd.DataFrame({"d": dates, "s": slot})
    counts = frame.groupby("d")["s"].nunique()
    full = counts[counts == T].index
    keep = np.isin(dates, full)
    sub = df[keep]
    sslot = slot[keep]
    sdates = np.array(dates)[keep]
    udates = np.array(sorted(full))
    if len(udates) == 0:
        return None
    di = np.searchsorted(udates, sdates)
    out = {"dates": udates}
    for col, key in (("open", "O"), ("high", "H"), ("low", "L"), ("close", "C"), ("volume", "V")):
        m = np.full((len(udates), T), np.nan)
        m[di, sslot] = sub[col].values
        out[key] = m
    # forward-fill any NaN inside a session (duplicate slots / missing prints)
    for key in "OHLCV":
        m = out[key]
        if np.isnan(m).any():
            m = pd.DataFrame(m).ffill(axis=1).bfill(axis=1).values
            out[key] = m
    return out


def resample_matrix(dm: dict, k: int) -> dict:
    """Aggregate a (D, T) bar matrix into k-bar groups, e.g. 1-min -> 5-min."""
    D, T = dm["O"].shape
    assert T % k == 0
    n = T // k
    O = dm["O"].reshape(D, n, k)[:, :, 0]
    H = dm["H"].reshape(D, n, k).max(axis=2)
    L = dm["L"].reshape(D, n, k).min(axis=2)
    C = dm["C"].reshape(D, n, k)[:, :, -1]
    V = dm["V"].reshape(D, n, k).sum(axis=2)
    return {"dates": dm["dates"], "O": O, "H": H, "L": L, "C": C, "V": V}


def daily_from_matrix(dm: dict) -> pd.DataFrame:
    """Daily OHLCV built from intraday bars (RTH only)."""
    return pd.DataFrame({
        "open": dm["O"][:, 0], "high": dm["H"].max(axis=1), "low": dm["L"].min(axis=1),
        "close": dm["C"][:, -1], "volume": dm["V"].sum(axis=1),
    }, index=pd.Index(dm["dates"], name="date"))


def atr_prior(daily: pd.DataFrame, n: int = 14) -> np.ndarray:
    """ATR(n) using only days BEFORE each date (no look-ahead). Wilder-free simple mean of TR."""
    h, l, c = daily["high"].values, daily["low"].values, daily["close"].values
    pc = np.r_[np.nan, c[:-1]]
    tr = np.nanmax(np.vstack([h - l, np.abs(h - pc), np.abs(l - pc)]), axis=0)
    s = pd.Series(tr).rolling(n, min_periods=n).mean().shift(1)
    return s.values


def first_hit(mask: np.ndarray, start: np.ndarray) -> np.ndarray:
    """For each row, first column >= start[row] where mask is True; -1 if none."""
    D, T = mask.shape
    cols = np.arange(T)[None, :]
    m = mask & (cols >= start[:, None])
    any_ = m.any(axis=1)
    idx = np.where(any_, m.argmax(axis=1), -1)
    return idx


# ----------------------------------------------------------------------------
# costs
# ----------------------------------------------------------------------------

def side_cost(price, commission=0.0035, slip_cents=0.01, slip_bps=0.0):
    """Cost per share for ONE side of a trade."""
    return commission + np.maximum(slip_cents, slip_bps * 1e-4 * price)


# ----------------------------------------------------------------------------
# strategy 1: the repo's ORB (trader-scanner + trader-entry + trader-exit)
# ----------------------------------------------------------------------------

def sim_repo_orb(dm5: dict, symbol: str, or_bars: int = 3, stop_rule: str = "mid",
                 target_r: float | None = 1.0, fill: str = "close",
                 last_entry_bar: int = 71, flat_bar: int = 77, costs: dict | None = None):
    """dm5: 5-minute matrix (78 bars). Long only.
    Trigger: first 5-min CLOSE above the OR high, bar index >= or_bars and
    <= last_entry_bar (71 = the 15:25 bar, closes 15:30).
    Entry at that close (fill='close', what the repo's history check does) or
    the next bar's open (fill='next_open', realistic).
    Stop OR midpoint (or OR low). Target k*R or none. Flat at the open of
    flat_bar (77 = 15:55). Stop checked before target in a bar, a bar
    touching both = stop. Gaps through the stop fill at the bar open."""
    costs = costs or {}
    O, H, L, C = dm5["O"], dm5["H"], dm5["L"], dm5["C"]
    D, T = O.shape
    orh = H[:, :or_bars].max(axis=1)
    orl = L[:, :or_bars].min(axis=1)
    stop = (orh + orl) / 2 if stop_rule == "mid" else orl
    trig = first_hit(C > orh[:, None], np.full(D, or_bars))
    ok = (trig >= 0) & (trig <= last_entry_bar)
    rows = []
    for d in np.where(ok)[0]:
        i = trig[d]
        if fill == "close":
            entry, start = C[d, i], i + 1
        else:
            entry, start = O[d, i + 1], i + 1
        risk = entry - stop[d]
        if risk <= 0:
            continue
        tgt = entry + target_r * risk if target_r else np.inf
        exitp, reason = None, "flat"
        for j in range(start, T):
            if j >= flat_bar:
                exitp = O[d, j]; break
            if L[d, j] <= stop[d]:
                exitp = min(stop[d], O[d, j]); reason = "stop"; break
            if H[d, j] >= tgt:
                exitp = max(tgt, O[d, j]); reason = "target"; break
        if exitp is None:
            exitp = C[d, -1]
        cst = side_cost(entry, **costs) + side_cost(exitp, **costs)
        gross = exitp - entry
        rows.append((dm5["dates"][d], symbol, 1, entry, exitp, risk, (gross - cst) / risk,
                     (gross - cst) / entry, gross / risk, reason, i))
    return pd.DataFrame(rows, columns=["date", "symbol", "side", "entry", "exit", "risk", "R", "ret",
                                       "R_gross", "reason", "entry_bar"])


# ----------------------------------------------------------------------------
# strategy 2: Stocks-in-Play ORB (Zarattini, Barbon, Aziz 2024) - parametrised
# ----------------------------------------------------------------------------

def sip_features(dm1: dict, or_minutes: int = 5, lookback: int = 14) -> pd.DataFrame:
    """Per-day features with NO look-ahead: OR open/close/high/low, OR volume,
    RVOL = OR volume / mean OR volume of the previous `lookback` sessions,
    ATR(14) and average daily volume of the previous 14 sessions, prior close."""
    daily = daily_from_matrix(dm1)
    k = or_minutes
    orv = dm1["V"][:, :k].sum(axis=1)
    f = pd.DataFrame(index=daily.index)
    f["or_open"] = dm1["O"][:, 0]
    f["or_close"] = dm1["C"][:, k - 1]
    f["or_high"] = dm1["H"][:, :k].max(axis=1)
    f["or_low"] = dm1["L"][:, :k].min(axis=1)
    f["or_vol"] = orv
    f["rvol"] = orv / pd.Series(orv).rolling(lookback, min_periods=lookback).mean().shift(1).values
    f["atr14"] = atr_prior(daily, 14)
    f["avgvol14"] = daily["volume"].rolling(14, min_periods=14).mean().shift(1).values
    f["prev_close"] = daily["close"].shift(1).values
    f["day_close"] = daily["close"].values
    return f


def sim_sip(dm1: dict, feats: pd.DataFrame, symbol: str, or_minutes: int = 5,
            stop_atr: float = 0.10, allow_short: bool = True, same_bar: str = "worst",
            target_r: float | None = None, eod_slot: int = -1, costs: dict | None = None,
            cand_mask: np.ndarray | None = None, direction: str = "candle"):
    """One trade per eligible day.
    direction='candle': long if the OR candle closed up, short if down, none if doji.
    Entry: stop order at OR high (long) / OR low (short), live from the end of
    the OR to the close; fill = worse of level and bar open (gaps) + costs.
    Stop: stop_atr * ATR14 from the entry. Exit: stop, optional target, else
    the close of the last bar. same_bar='worst' assumes the stop is hit in the
    entry bar whenever that bar also reached the stop level ('best' ignores it)."""
    costs = costs or {}
    O, H, L, C = dm1["O"], dm1["H"], dm1["L"], dm1["C"]
    D, T = O.shape
    k = or_minutes
    f = feats
    dirn = np.sign(f["or_close"].values - f["or_open"].values)
    if not allow_short:
        dirn = np.where(dirn > 0, 1, 0)
    elig = (dirn != 0) & np.isfinite(f["atr14"].values) & (f["atr14"].values > 0)
    if cand_mask is not None:
        elig &= cand_mask
    start = np.full(D, k)
    lt = first_hit(H >= f["or_high"].values[:, None], start)
    st = first_hit(L <= f["or_low"].values[:, None], start)
    rows = []
    for d in np.where(elig)[0]:
        s = int(dirn[d])
        atr = f["atr14"].values[d]
        if s > 0:
            i = lt[d]
            if i < 0:
                continue
            entry = max(f["or_high"].values[d], O[d, i])
            stop = entry - stop_atr * atr
            tgt = entry + target_r * (entry - stop) if target_r else np.inf
            # stop / target search
            lo = L[d, :] <= stop
            hi = H[d, :] >= tgt
            j0 = i if same_bar == "worst" else i + 1
            js = np.argmax(lo[j0:]) + j0 if lo[j0:].any() else -1
            jt = np.argmax(hi[i + 1:]) + i + 1 if (np.isfinite(tgt) and hi[i + 1:].any()) else -1
            if js >= 0 and (jt < 0 or js <= jt):
                exitp = stop if js == i else min(stop, O[d, js]); reason = "stop"
            elif jt >= 0:
                exitp = max(tgt, O[d, jt]); reason = "target"
            else:
                exitp = C[d, eod_slot]; reason = "eod"
            gross = exitp - entry
        else:
            i = st[d]
            if i < 0:
                continue
            entry = min(f["or_low"].values[d], O[d, i])
            stop = entry + stop_atr * atr
            tgt = entry - target_r * (stop - entry) if target_r else -np.inf
            hi = H[d, :] >= stop
            lo = L[d, :] <= tgt
            j0 = i if same_bar == "worst" else i + 1
            js = np.argmax(hi[j0:]) + j0 if hi[j0:].any() else -1
            jt = np.argmax(lo[i + 1:]) + i + 1 if (np.isfinite(tgt) and lo[i + 1:].any()) else -1
            if js >= 0 and (jt < 0 or js <= jt):
                exitp = stop if js == i else max(stop, O[d, js]); reason = "stop"
            elif jt >= 0:
                exitp = min(tgt, O[d, jt]); reason = "target"
            else:
                exitp = C[d, eod_slot]; reason = "eod"
            gross = entry - exitp
        risk = stop_atr * atr
        cst = side_cost(entry, **costs) + side_cost(exitp, **costs)
        rows.append((dm1["dates"][d], symbol, s, entry, exitp, risk, (gross - cst) / risk,
                     (gross - cst) / entry, gross / risk, reason, i, f["rvol"].values[d], atr,
                     f["avgvol14"].values[d], f["prev_close"].values[d]))
    return pd.DataFrame(rows, columns=["date", "symbol", "side", "entry", "exit", "risk", "R", "ret",
                                       "R_gross", "reason", "entry_bar", "rvol", "atr14", "avgvol14",
                                       "prev_close"])


# ----------------------------------------------------------------------------
# portfolio + statistics
# ----------------------------------------------------------------------------

def portfolio_daily(trades: pd.DataFrame, risk_pct: float = 0.01, max_lev: float = 4.0,
                    n_slots: int = 20) -> pd.Series:
    """Daily portfolio return when each trade risks risk_pct of equity
    (shares = risk_pct*E/risk), notional capped at max_lev*E/n_slots.
    Returns the daily return series (sum over that day's trades)."""
    if trades.empty:
        return pd.Series(dtype=float)
    t = trades.copy()
    notional_frac = np.minimum(risk_pct * t["entry"] / t["risk"], max_lev / n_slots)
    t["pnl_frac"] = notional_frac * t["ret"]
    return t.groupby("date")["pnl_frac"].sum().sort_index()


def perf(daily: pd.Series, all_dates=None) -> dict:
    """Annualised stats from a daily return series. Days without trades count as 0."""
    if all_dates is not None:
        daily = daily.reindex(sorted(all_dates), fill_value=0.0)
    if len(daily) < 2:
        return {}
    eq = (1 + daily).cumprod()
    yrs = len(daily) / 252
    cagr = eq.iloc[-1] ** (1 / yrs) - 1 if eq.iloc[-1] > 0 else -1.0
    sd = daily.std(ddof=1)
    sharpe = daily.mean() / sd * np.sqrt(252) if sd > 0 else np.nan
    dd = (eq / eq.cummax() - 1).min()
    return {"days": len(daily), "total": eq.iloc[-1] - 1, "cagr": cagr, "sharpe": sharpe, "maxdd": dd}


def r_stats(trades: pd.DataFrame, col: str = "R", n_boot: int = 2000, seed: int = 7) -> dict:
    """Mean R with a day-block bootstrap CI (trades on the same day are not independent)."""
    if trades.empty:
        return {"n": 0}
    r = trades[col].values
    by_day = trades.groupby("date")[col].apply(np.array).values
    rng = np.random.default_rng(seed)
    nd = len(by_day)
    means = np.empty(n_boot)
    for b in range(n_boot):
        pick = rng.integers(0, nd, nd)
        arr = np.concatenate([by_day[p] for p in pick])
        means[b] = arr.mean()
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"n": len(r), "days": nd, "win": float((r > 0).mean()), "meanR": float(r.mean()),
            "ci_lo": float(lo), "ci_hi": float(hi), "medianR": float(np.median(r)),
            "p_le_0": float((means <= 0).mean())}
