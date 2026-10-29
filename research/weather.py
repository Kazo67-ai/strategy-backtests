"""Are weather-market losses concentrated after forecast model releases?

    python research/weather.py

GFS runs 00/06/12/18 UTC and ECMWF 00/12 UTC; data lands ~3.5-6 h after the run,
so the release windows are 03:30-06:00, 09:30-12:00, 15:30-18:00 and 21:30-24:00 UTC
(10 of 24 hours). Compares simulated fills (base settings, real prints) and real mid
moves inside vs outside those windows.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pmm.sim import replay_trades  # noqa: E402
from research.study2 import BASE, load  # noqa: E402

WINDOWS = [(3.5, 6.0), (9.5, 12.0), (15.5, 18.0), (21.5, 24.0)]
SHARE = sum(b - a for a, b in WINDOWS) / 24


def in_release(ts: float) -> bool:
    hour = (ts % 86400) / 3600
    return any(a <= hour < b for a, b in WINDOWS)


def main() -> None:
    recs = [r for r in load() if r["_category"] == "weather"]
    print(f"{len(recs)} weather markets; release windows cover {SHARE:.0%} of the day")
    fills = []
    trading = 0.0
    days = 0.0
    move = defaultdict(float)
    minutes = defaultdict(int)
    by_hour = defaultdict(float)
    for r in recs:
        log: list = []
        res = replay_trades(
            r["_mids"],
            r["_prints"],
            max_spread=r["max_spread"],
            tick=r["tick"],
            min_size=r["min_size"],
            min_order_size=r["min_order_size"],
            daily_rate=0.0,
            others_q=r["_q_book"],
            fill_log=log,
            **BASE,
        )
        trading += res.trading_pnl
        days += res.days
        fills += log
        mids = r["_mids"]
        for (t0, m0), (_, m1) in zip(mids, mids[1:], strict=False):
            key = in_release(t0)
            move[key] += abs(m1 - m0)
            minutes[key] += 1
            by_hour[int((t0 % 86400) // 3600)] += abs(m1 - m0)
    print(
        f"trading P&L {trading / max(days, 1e-9):+.2f} $/market-day over {days:.1f} market-days, {len(fills)} fills"
    )
    for key, label in ((True, "release windows"), (False, "other hours")):
        sel = [f for f in fills if in_release(f[0]) == key]
        shares = sum(f[3] for f in sel)
        mark = sum(f[4] for f in sel)
        losing = sum(f[4] for f in sel if f[4] < 0)
        print(
            f"  {label:16} fills {len(sel):4} ({len(sel) / max(len(fills), 1):.0%})  markout1h {mark:+7.2f} $ "
            f"({mark / max(shares, 1e-9) * 100:+.2f} c/share)  losing-fill markout {losing:+7.2f} $  "
            f"mid move {move[key] / max(minutes[key], 1) * 100:.3f} c/min"
        )
    total_losing = sum(f[4] for f in fills if f[4] < 0) or -1e-9
    in_losing = sum(f[4] for f in fills if f[4] < 0 and in_release(f[0]))
    print(
        f"share of losing markout inside release windows: {in_losing / total_losing:.0%} (baseline {SHARE:.0%})"
    )
    print("mid movement by UTC hour (sum of |change|, all weather markets):")
    print("  " + " ".join(f"{h:02d}:{by_hour[h]:.2f}" for h in range(24)))


if __name__ == "__main__":
    main()
