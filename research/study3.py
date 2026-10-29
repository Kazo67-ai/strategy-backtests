"""Daily net distribution per market-day for candidate settings.

    python research/study3.py

Only whole days are used (each market's first and last partial day are dropped).
Net = estimated reward (conservative competition B, see study2) + mark-to-market
trading P&L from real prints. "Uncontested" = no competitor inside the reward band in
today's book, or a book wider than 3x the band: the reward there is the least certain.
"""

from __future__ import annotations

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research.study2 import BASE, load, run  # noqa: E402

CANDIDATES = {
    "base (band .6, skew 1)": {},
    "band .8, skew 1": {"band_fraction": 0.8},
    "band .6, skew 0": {"skew_ticks_per_clip": 0.0},
    "band .8, skew 0": {"band_fraction": 0.8, "skew_ticks_per_clip": 0.0},
    "band .7, skew 0": {"band_fraction": 0.7, "skew_ticks_per_clip": 0.0},
}


def uncontested(rec) -> bool:
    ratio = rec["type"]["spread"] / rec["max_spread"] if rec["max_spread"] else 99
    return rec["_q_book"] == 0 or ratio > 3


def pct(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, max(0, round(q * (len(values) - 1))))]


def describe(days: list[float]) -> str:
    if not days:
        return "no whole days"
    return (
        f"n={len(days):3} mean {statistics.mean(days):+6.2f} median {statistics.median(days):+6.2f} "
        f"p10 {pct(days, 0.1):+6.2f} >=0 {sum(d >= 0 for d in days) / len(days):4.0%} worst {min(days):+7.2f}"
    )


def main() -> None:
    recs = load()
    groups = {
        "all markets": recs,
        "contested only": [r for r in recs if not uncontested(r)],
        "uncontested only": [r for r in recs if uncontested(r)],
        "new selector set": [r for r in recs if not uncontested(r) and r["_category"] != "weather"],
        "weather only": [r for r in recs if r["_category"] == "weather"],
    }
    print({k: len(v) for k, v in groups.items()})
    for name, override in CANDIDATES.items():
        params = {**BASE, **override}
        print(f"\n{name}")
        trading_days = {}
        for gname, group in groups.items():
            days, trade_days = [], []
            for r in group:
                res = run(r, params, "all", "alt")
                inner = res.daily_net[1:-1]
                days += inner
                book = run(r, params, "all", "book")
                trade_days += [d for d in book.daily_net[1:-1]]
            trading_days[gname] = days
            print(f"  {gname:17} {describe(days)}")
    print("\nShare of estimated reward (B) coming from uncontested markets at base:")
    total = unc = 0.0
    for r in recs:
        x = run(r, BASE, "all", "alt")
        total += x.reward
        if uncontested(r):
            unc += x.reward
    print(f"  {unc / total:.0%} of ${total:.0f} over the sample")


if __name__ == "__main__":
    main()
