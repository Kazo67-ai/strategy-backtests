"""Summarise a landscape_<utc>.csv from landscape.py for MAKER_PLAYBOOK.md.

Pool age vs competition (is new-pool sniping real?), affordable markets for $110,
extreme-mid markets, sponsored pools.

    python research/landscape_summary.py research/data/landscape_<utc>.csv [--bankroll 110]
"""

from __future__ import annotations

import argparse
import csv
import statistics
from datetime import datetime
from pathlib import Path


def f(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", type=Path)
    ap.add_argument("--bankroll", type=float, default=110.0)
    a = ap.parse_args()
    rows = list(csv.DictReader(a.csv.open()))
    snap = datetime.fromisoformat(max(r["pool_start"] for r in rows))
    priced = [r for r in rows if r.get("share") not in (None, "")]
    print(f"{len(rows)} rows, {len(priced)} priced against a book")

    def age_days(r):
        return (snap - datetime.fromisoformat(r["pool_start"])).total_seconds() / 86400

    buckets = [(0, 1), (1, 2), (2, 7), (7, 30), (30, 10**6)]
    print("pool age (d) | n | median share | share>=30% | median rate | median $/d (ours, unfiltered)")
    for lo, hi in buckets:
        sub = [r for r in priced if lo <= age_days(r) < hi]
        if not sub:
            continue
        sh = [f(r["share"]) for r in sub]
        print(
            f"  [{lo},{hi}) {len(sub):>5} {statistics.median(sh):>8.3f} "
            f"{sum(1 for s in sh if s >= 0.3) / len(sh):>8.0%} "
            f"{statistics.median(f(r['rate']) for r in sub):>8.1f} "
            f"{statistics.median(f(r['expected_daily']) for r in sub):>8.2f}"
        )

    ok = [
        r
        for r in priced
        if not r["filtered_strict"] and f(r["capital"], 1e9) <= a.bankroll * 0.4
    ]
    ok.sort(key=lambda r: -f(r["expected_daily"]))
    print(f"\npass strict filters, capital <= {a.bankroll * 0.4:.0f}: {len(ok)}; top 15 by expected $/day")
    for r in ok[:15]:
        print(
            f"  ${f(r['expected_daily']):>6.2f}/d share {f(r['share']):.2f} pool ${f(r['rate']):>6.0f} "
            f"cap ${f(r['capital']):>5.0f} mid {r['mid']} age {age_days(r):.1f}d {r['question'][:60]}"
        )

    ext = [r for r in priced if r["mid"] not in ("", None) and not 0.10 <= f(r["mid"]) <= 0.90]
    ext.sort(key=lambda r: -f(r["rate"]))
    print(f"\nextreme mid (outside [0.10,0.90]): {len(ext)}; by pool")
    for r in ext[:12]:
        print(
            f"  pool ${f(r['rate']):>6.0f} share {f(r['share']):.2f} est ${f(r['expected_daily']):.2f}/d "
            f"min {f(r['min_size']):.0f} mid {r['mid']} {r['question'][:60]}"
        )

    sp = [r for r in rows if f(r["sponsored_rate"]) > 0]
    print(f"\nsponsored: {len(sp)} markets, ${sum(f(r['sponsored_rate']) for r in sp):,.0f}/day sponsored")
    for r in sorted(sp, key=lambda r: -f(r["sponsored_rate"]))[:8]:
        print(f"  sponsored ${f(r['sponsored_rate']):>6.1f} native ${f(r['rate']):>6.1f} {r['question'][:60]}")


if __name__ == "__main__":
    main()
