"""trader-pelosi as a strategy: copy Congress members' stock purchases,
but only once they are public.

Entry: the open of the first trading day AFTER the filing (disclosure) date.
Exit: the close H trading days later. Benchmark: SPY over the same window.
A second, untradeable version enters the day after the TRADE date: the gap
between the two is what the disclosure delay costs a copier.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

OPTION_RE = re.compile(r"\boption", re.I)


def load_kadoa(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, low_memory=False)
    df = df[df["chamber"].isin(["house", "senate", "House", "Senate"])].copy()
    df["chamber"] = df["chamber"].str.lower()
    for c in ("filing_date", "transaction_date"):
        df[c] = pd.to_datetime(df[c], errors="coerce")
    df["ticker"] = df["ticker"].astype(str).str.strip().str.upper()
    txt = (df["asset_name"].fillna("") + " " + df["comment"].fillna("") + " " + df["asset_type"].fillna(""))
    df["is_option"] = df["asset_type"].isin(["OP", "Stock Option"]) | txt.str.contains(OPTION_RE)
    df["is_stock"] = (~df["is_option"]) & df["ticker"].str.match(r"^[A-Z]{1,5}([.-][A-Z])?$") & \
        (df["asset_type"].isna() | df["asset_type"].isin(["ST", "Stock", "CS"]))
    df["side"] = np.where(df["transaction_type"].str.startswith("Purchase", na=False), 1,
                          np.where(df["transaction_type"].str.startswith("Sale", na=False), -1, 0))
    return df


def event_returns(events: pd.DataFrame, prices: dict, spy: pd.DataFrame, horizons=(5, 20, 60, 120),
                  date_col: str = "filing_date", cost_bps: float = 20.0) -> pd.DataFrame:
    """One row per event with net stock return and SPY return per horizon."""
    out = []
    spy_idx = spy.index
    for ev in events.itertuples(index=False):
        px = prices.get(ev.ticker)
        d0 = getattr(ev, date_col)
        if px is None or pd.isna(d0):
            continue
        idx = px.index
        i = idx.searchsorted(d0 + pd.Timedelta(days=1))  # first trading day after the date
        if i >= len(idx):
            continue
        entry_day = idx[i]
        if (entry_day - d0).days > 7:  # price history gap: skip
            continue
        entry = px["open"].iat[i]
        j0 = spy_idx.searchsorted(entry_day)
        if j0 >= len(spy_idx) or spy_idx[j0] != entry_day or not np.isfinite(entry) or entry <= 0:
            continue
        rec = {"ticker": ev.ticker, "filer": ev.filer_name, "chamber": ev.chamber, "entry_day": entry_day,
               "amount_low": ev.amount_range_low, "owner": ev.owner}
        for h in horizons:
            k = i + h - 1
            kj = j0 + h - 1
            if k >= len(idx) or kj >= len(spy_idx):
                rec[f"r{h}"] = np.nan; rec[f"spy{h}"] = np.nan; continue
            rec[f"r{h}"] = px["close"].iat[k] / entry - 1 - 2 * cost_bps * 1e-4
            rec[f"spy{h}"] = spy["close"].iat[kj] / spy["open"].iat[j0] - 1
        out.append(rec)
    r = pd.DataFrame(out)
    for h in horizons:
        if f"r{h}" in r:
            r[f"x{h}"] = r[f"r{h}"] - r[f"spy{h}"]
    return r


def summarize(r: pd.DataFrame, horizons=(5, 20, 60, 120), label: str = "") -> dict:
    """Mean excess return per horizon, clustered by entry day (same-day events are not independent)."""
    row = {"set": label, "events": len(r)}
    for h in horizons:
        col = f"x{h}"
        if col not in r or r[col].notna().sum() < 10:
            continue
        per_day = r.dropna(subset=[col]).groupby("entry_day")[col].mean()
        mu = per_day.mean()
        se = per_day.std(ddof=1) / np.sqrt(len(per_day))
        row[f"excess_{h}d"] = mu
        row[f"t_{h}d"] = mu / se if se > 0 else np.nan
        row[f"hit_{h}d"] = (r[col] > 0).mean()
    return row


def portfolio(events_r: pd.DataFrame, prices: dict, hold: int = 60) -> pd.Series:
    """Daily return of an equal-weight book of every copied purchase held for
    `hold` trading days from its entry open (first day: open->close)."""
    acc_sum, acc_n = {}, {}
    for ev in events_r.itertuples(index=False):
        px = prices[ev.ticker]
        i = px.index.searchsorted(ev.entry_day)
        seg = px.iloc[i:i + hold]
        if len(seg) < 2:
            continue
        rets = seg["close"].pct_change()
        rets.iloc[0] = seg["close"].iat[0] / seg["open"].iat[0] - 1
        for d, x in rets.items():
            if np.isfinite(x):
                acc_sum[d] = acc_sum.get(d, 0.0) + x
                acc_n[d] = acc_n.get(d, 0) + 1
    s = pd.Series(acc_sum).sort_index()
    n = pd.Series(acc_n).reindex(s.index)
    return s / n
