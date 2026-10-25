"""Daily strategies on the Yahoo data from the `data` branch.

Start-year rule: 2018; if fewer than 80 % of the S&P 500 members on Jan 2 have
prices (with a year of warm-up), move to 2019, 2020, ...  Results that need the
whole S&P 500 use that start; ETF strategies start in 2018 regardless (all ETFs
here have data back to 2008 or earlier).

Writes results/daily_*.csv and prints a summary.
"""
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from btk import data, strat_daily as sd  # noqa: E402
from btk.engine import perf  # noqa: E402

OUT = os.path.join(ROOT, "results")
os.makedirs(OUT, exist_ok=True)
END = None


def stats_row(name, ret, start, bench=None, note=""):
    r = ret[ret.index >= start]
    p = perf(r)
    row = {"strategy": name, "start": str(r.index[0].date()), "end": str(r.index[-1].date()),
           "cagr": p.get("cagr"), "sharpe": p.get("sharpe"), "maxdd": p.get("maxdd"),
           "exposure": float((r != 0).mean()), "note": note}
    if bench is not None:
        b = bench.reindex(r.index).fillna(0.0)
        x = r - b
        row["excess_ann"] = x.mean() * 252
        row["t_excess"] = x.mean() / x.std(ddof=1) * np.sqrt(len(x)) if x.std() > 0 else np.nan
    return row


def halves(name, ret, start, split, bench):
    a = stats_row(name + " [IS]", ret[(ret.index >= start) & (ret.index < split)], start, bench)
    b = stats_row(name + " [OOS]", ret[ret.index >= split], split, bench)
    return [a, b]


def main():
    prices = data.load_all_daily()
    print("tickers loaded:", len(prices))
    mem = data.sp500_membership()
    year, cov = data.choose_start_year(prices, mem)
    cov.to_csv(os.path.join(OUT, "daily_coverage_by_year.csv"), index=False)
    print(cov.to_string(index=False))
    print("S&P 500 start year:", year)
    START_ETF = pd.Timestamp("2018-01-01")
    START_SPX = pd.Timestamp(f"{year}-01-01") if year else None
    SPLIT = pd.Timestamp("2022-01-01")

    spy = prices["SPY"]
    bench = spy["close"].pct_change().fillna(0.0)
    rows = [stats_row("SPY buy & hold", bench, START_ETF)]

    # ---- index ETF strategies
    for etf in ("SPY", "QQQ", "IWM"):
        df = prices[etf]
        oi = sd.overnight_intraday(df, cost_bps=1.0)
        rows.append(stats_row(f"{etf} overnight only (close->open)", oi["overnight"], START_ETF, bench))
        rows.append(stats_row(f"{etf} intraday only (open->close)", oi["intraday"], START_ETF, bench))
        rows.append(stats_row(f"{etf} turn of month (last 1 + first 3 days)", sd.turn_of_month(df), START_ETF, bench))
        rows.append(stats_row(f"{etf} RSI(2)<10 above SMA200, exit > SMA5", sd.rsi2_connors(df), START_ETF, bench))

    # ---- Faber GTAA, 5 asset classes, cash = BIL
    gtaa = [t for t in ("SPY", "EFA", "IEF", "DBC", "VNQ") if t in prices]
    closes = pd.DataFrame({t: prices[t]["close"] for t in gtaa}).dropna()
    cash = prices["BIL"]["close"].pct_change() if "BIL" in prices else None
    rows.append(stats_row("Faber GTAA 10-month SMA (SPY EFA IEF DBC VNQ)", sd.faber_sma(closes, cash=cash), START_ETF, bench))
    ew = closes.pct_change().fillna(0.0).mean(axis=1)
    rows.append(stats_row("Equal-weight same 5 ETFs, buy & hold (monthly rebal approx.)", ew, START_ETF, bench))

    # ---- S&P 500 cross-section
    if START_SPX is not None:
        members_daily = mem.reindex(pd.date_range(mem.index.min(), spy.index.max(), freq="D"), method="ffill")
        universe = sorted(set(members_daily.columns) & set(prices))
        cl = pd.DataFrame({t: prices[t]["close"] for t in universe}).sort_index()
        cl = cl[cl.index >= START_SPX - pd.DateOffset(years=1, months=2)]
        mem_m = members_daily.reindex(cl.resample("ME").last().index, method="ffill")[universe]
        mom = sd.xs_momentum(cl, members=mem_m, top_frac=0.1, cost_bps=5)
        rows.append(stats_row("S&P 500 12-1 momentum, top decile, monthly", mom, START_SPX, bench,
                              "point-in-time members that still have Yahoo data"))
        ew_spx = cl.pct_change().where(members_daily.reindex(cl.index, method="ffill")[universe].astype(bool)).mean(axis=1)
        rows.append(stats_row("S&P 500 equal weight (same surviving data)", ew_spx.fillna(0.0), START_SPX, bench,
                              "survivorship check: compare with RSP"))
        # weekly short-term reversal: buy the 50 worst 5-day performers each Friday, hold a week
        wk = cl.resample("W-FRI").last()
        r5 = wk.pct_change()
        memw = members_daily.reindex(wk.index, method="ffill")[universe].astype(bool)
        r5 = r5.where(memw)
        w = (r5.rank(axis=1) <= 50).astype(float)
        w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
        wd = w.reindex(cl.index, method="ffill").shift(1).fillna(0.0)
        rev = (wd * cl.pct_change().fillna(0.0).clip(-0.95, 3)).sum(axis=1) - wd.diff().abs().sum(axis=1).fillna(0) * 5e-4
        rows.append(stats_row("S&P 500 weekly reversal, 50 biggest losers", rev, START_SPX, bench))

        # ---- trader-scanner daily setups (event study on point-in-time members)
        panel = {t: prices[t][prices[t].index >= START_SPX - pd.Timedelta(days=60)] for t in universe}
        members_map = {t: members_daily[t] for t in universe}
        ev = sd.scanner_event_study(panel, members=members_map)
        ev = ev[ev["date"] >= START_SPX]
        tab = sd.summarize_events(ev, ["breakout_20d", "bull_flag", "reclaim_ma20", "oversold", "oversold_bounce"])
        tab.to_csv(os.path.join(OUT, "daily_scanner_setups.csv"), index=False)
        print("\ntrader-scanner setups (S&P 500 members, from", START_SPX.date(), ")")
        print(tab.round(4).to_string(index=False))

    res = pd.DataFrame(rows)
    res.to_csv(os.path.join(OUT, "daily_strategies.csv"), index=False)
    pd.set_option("display.width", 220)
    print(res.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
