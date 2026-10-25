"""trader-pelosi as a strategy: copy Congress stock purchases once disclosed.

Data: /home/claude/data/kadoa-ctm-flat/congress_trades.csv (House + Senate PTRs,
2014-2026, from github.com/kadoa-org/congress-trading-monitor) and Yahoo daily
prices from the data branch. Start-year rule: 2018 unless fewer than 80 % of
that year's copied purchases have prices.
"""
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from btk import data, strat_congress as sc  # noqa: E402
from btk.engine import perf  # noqa: E402

TRADES = os.environ.get("CONGRESS_CSV", "/home/claude/data/kadoa-ctm-flat/congress_trades.csv")
OUT = os.path.join(ROOT, "results")
H = (5, 20, 60, 120)


def main():
    t = sc.load_kadoa(TRADES)
    buys = t[(t["side"] == 1) & t["is_stock"]].copy()
    buys = buys.drop_duplicates(["filer_id", "ticker", "filing_date", "transaction_date", "amount_range_low", "owner"])
    prices = data.load_all_daily()
    spy = prices["SPY"]
    have = set(prices)
    # start-year rule on price coverage of the copied purchases
    start = None
    cov_rows = []
    for y in range(2018, 2026):
        yr = buys[buys["filing_date"].dt.year == y]
        cov = yr["ticker"].str.replace(".", "-", regex=False).isin(have).mean() if len(yr) else 0
        cov_rows.append({"year": y, "purchases": len(yr), "with_prices": cov})
        if start is None and cov >= 0.8:
            start = y
    cov = pd.DataFrame(cov_rows)
    print(cov.round(3).to_string(index=False))
    if start is None:
        start = int(cov.sort_values("with_prices").iloc[-1]["year"])
        print("no year reached 80 %; using the best-covered year", start)
    print("start year:", start)
    buys = buys[buys["filing_date"] >= pd.Timestamp(f"{start}-01-01")]
    buys["ticker"] = buys["ticker"].str.replace(".", "-", regex=False)

    r_disc = sc.event_returns(buys, prices, spy, H, date_col="filing_date")
    r_trade = sc.event_returns(buys, prices, spy, H, date_col="transaction_date")
    sets = [
        ("All members, enter after DISCLOSURE (tradable)", r_disc),
        ("All members, enter after TRADE date (not tradable)", r_trade),
        ("House, disclosure", r_disc[r_disc["chamber"] == "house"]),
        ("Senate, disclosure", r_disc[r_disc["chamber"] == "senate"]),
        ("Purchases >= $50k, disclosure", r_disc[r_disc["amount_low"] >= 50001]),
        ("Purchases >= $250k, disclosure", r_disc[r_disc["amount_low"] >= 250001]),
        ("Pelosi only, disclosure", r_disc[r_disc["filer"].str.contains("Pelosi", na=False)]),
        ("Pelosi only, trade date (not tradable)", r_trade[r_trade["filer"].str.contains("Pelosi", na=False)]),
    ]
    tab = pd.DataFrame([sc.summarize(r, H, lab) for lab, r in sets])
    pd.set_option("display.width", 220)
    print(tab.round(4).to_string(index=False))
    os.makedirs(OUT, exist_ok=True)
    tab.to_csv(os.path.join(OUT, "congress_event_study.csv"), index=False)

    # equal-weight book of every copied purchase, held 60 trading days
    port = sc.portfolio(r_disc, prices, hold=60)
    port = port[port.index >= pd.Timestamp(f"{start}-01-01")]
    b = spy["close"].pct_change().reindex(port.index).fillna(0)
    rows = [{"book": "Copy all disclosed purchases, hold 60d", **perf(port)},
            {"book": "SPY same days", **perf(b)}]
    pel = r_disc[r_disc["filer"].str.contains("Pelosi", na=False)]
    if len(pel) >= 10:
        pp = sc.portfolio(pel, prices, hold=60)
        bb = spy["close"].pct_change().reindex(pp.index).fillna(0)
        rows += [{"book": "Copy Pelosi disclosed purchases, hold 60d (days held only)", **perf(pp)},
                 {"book": "SPY same days", **perf(bb)}]
    pt = pd.DataFrame(rows)
    print(pt.round(3).to_string(index=False))
    pt.to_csv(os.path.join(OUT, "congress_portfolio.csv"), index=False)


if __name__ == "__main__":
    main()
