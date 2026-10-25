"""Loaders for the data the GitHub Actions jobs commit to the `data` branch,
and the start-year rule: start in 2018; if fewer than `min_cov` of the
universe has data that year, try 2019, 2020, ..."""
from __future__ import annotations

import glob
import os

import numpy as np
import pandas as pd

DATA_DIR = os.environ.get("BT_DATA", os.path.join(os.path.dirname(__file__), "..", "data"))


def load_daily(ticker: str, root: str | None = None) -> pd.DataFrame | None:
    root = root or os.path.join(DATA_DIR, "daily")
    path = os.path.join(root, f"{ticker}.csv.gz")
    if not os.path.exists(path):
        return None
    df = pd.read_csv(path, parse_dates=["date"], index_col="date")
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.dropna(subset=["open", "high", "low", "close"])
    df = df[(df["close"] > 0) & (df["open"] > 0)]
    return df


def load_all_daily(root: str | None = None, tickers=None) -> dict:
    root = root or os.path.join(DATA_DIR, "daily")
    files = glob.glob(os.path.join(root, "*.csv.gz"))
    out = {}
    for f in files:
        t = os.path.basename(f)[:-7]
        if tickers is not None and t not in tickers:
            continue
        df = load_daily(t, root)
        if df is not None and len(df) > 0:
            out[t] = df
    return out


def sp500_membership(path: str | None = None) -> pd.DataFrame:
    """Point-in-time membership as a (date x ticker) boolean frame, forward-filled daily."""
    path = path or os.path.join(DATA_DIR, "sp500_membership.csv")
    m = pd.read_csv(path, parse_dates=["date"])
    rows = {}
    for d, t in zip(m["date"], m["tickers"]):
        rows[d] = {x.strip(): True for x in t.split(",")}
    df = pd.DataFrame.from_dict(rows, orient="index").fillna(False).astype(bool).sort_index()
    df.columns = [c.replace(".", "-") if False else c for c in df.columns]
    return df


def members_on(membership: pd.DataFrame, day) -> list:
    i = membership.index.searchsorted(pd.Timestamp(day), side="right") - 1
    if i < 0:
        return []
    row = membership.iloc[i]
    return list(row.index[row.values])


def choose_start_year(prices: dict, membership: pd.DataFrame | None = None, first: int = 2018,
                      last: int = 2025, min_cov: float = 0.8, warmup_days: int = 260) -> tuple:
    """First year from `first` where at least min_cov of the universe (index members on
    Jan 2 of that year, or every ticker if no membership) has prices from warmup_days
    calendar-trading days before Jan 1 through that year. Returns (year, coverage table)."""
    rows = []
    for y in range(first, last + 1):
        start = pd.Timestamp(f"{y}-01-01")
        universe = members_on(membership, start) if membership is not None else list(prices)
        if not universe:
            continue
        ok = 0
        for t in universe:
            df = prices.get(t) if t in prices else prices.get(t.replace(".", "-"))
            if df is None:
                continue
            before = df.index[df.index < start]
            during = df.index[(df.index >= start) & (df.index < start + pd.DateOffset(years=1))]
            if len(before) >= warmup_days and len(during) >= 200:
                ok += 1
        cov = ok / len(universe)
        rows.append({"year": y, "universe": len(universe), "with_data": ok, "coverage": cov})
    tab = pd.DataFrame(rows)
    good = tab[tab["coverage"] >= min_cov]
    year = int(good["year"].iloc[0]) if not good.empty else None
    return year, tab
