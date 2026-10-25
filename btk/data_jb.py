"""Survivorship-free S&P 500 daily data: github.com/Johnbrick123/sp500-data
(release `data`, prices.parquet + membership_intervals.parquet). Includes names
that left the index or were delisted (SIVB, FRC, TWTR, ...).

Prices: adjusted OHLC = raw OHLC x adj_close / close (splits + dividends as
total return); volume as reported.
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd

JB_DIR = os.environ.get("JB_DIR", "/home/claude/data/johnbrick-sp500-release")


def load_prices(start="2015-01-01", tickers=None) -> dict:
    filters = [("date", ">=", pd.Timestamp(start))]
    if tickers is not None:
        filters.append(("ticker", "in", list(tickers)))
    p = pd.read_parquet(os.path.join(JB_DIR, "prices.parquet"), filters=filters,
                        columns=["date", "ticker", "open", "high", "low", "close", "volume", "adj_close"])
    p = p.dropna(subset=["open", "high", "low", "close", "adj_close"])
    p = p[(p["close"] > 0) & (p["open"] > 0)]
    f = p["adj_close"] / p["close"]
    for c in ("open", "high", "low"):
        p[c] = p[c] * f
    p["close"] = p["adj_close"]
    p["date"] = pd.to_datetime(p["date"])
    out = {}
    for t, g in p.groupby("ticker", sort=False):
        g = g.drop(columns=["ticker", "adj_close"]).set_index("date").sort_index()
        out[t] = g[~g.index.duplicated(keep="last")]
    return out


def membership_intervals() -> pd.DataFrame:
    return pd.read_parquet(os.path.join(JB_DIR, "membership_intervals.parquet"))


def member_mask(index: pd.DatetimeIndex, tickers) -> pd.DataFrame:
    """(dates x tickers) boolean: was the ticker an index member on that date."""
    mi = membership_intervals()
    mi = mi[mi["ticker"].isin(set(tickers))]
    m = pd.DataFrame(False, index=index, columns=list(tickers))
    for t, s, e in zip(mi["ticker"], mi["start"], mi["end"]):
        e = pd.Timestamp("2100-01-01") if pd.isna(e) else pd.Timestamp(e)
        m.loc[(index >= pd.Timestamp(s)) & (index < e), t] = True
    return m
