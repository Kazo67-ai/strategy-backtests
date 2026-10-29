"""Grid search over quote distance and size on the collected real data.

    python research/study.py

Train/test split by market (alternate markets after sorting by condition id).
Reports per-setting totals and per-market-type breakdowns.
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from decimal import Decimal  # noqa: E402

from pmm.fills import Print  # noqa: E402
from pmm.models import Book, Level, MarketInfo  # noqa: E402
from pmm.rewards import adjusted_mid, competitor_scores  # noqa: E402
from pmm.sim import minute_grid, replay_trades  # noqa: E402

DATA = Path(__file__).parent / "data"
BANDS = (0.2, 0.4, 0.6, 0.8)
SIZES = (1.0, 1.5)


def others_q(rec: dict) -> float:
    book = Book(
        bids=tuple(Level(Decimal(str(p)), Decimal(str(s))) for p, s in rec["book"]["bids"]),
        asks=tuple(Level(Decimal(str(p)), Decimal(str(s))) for p, s in rec["book"]["asks"]),
        tick=Decimal(str(rec["tick"])),
        min_order_size=Decimal(str(rec["min_order_size"])),
    )
    m = MarketInfo(
        condition_id=rec["condition_id"],
        question=rec["question"],
        yes_asset=rec["yes_asset"],
        no_asset=rec["no_asset"],
        reward_min_size=Decimal(str(rec["min_size"])),
        reward_max_spread=Decimal(str(rec["max_spread"])),
        daily_rate=Decimal(str(rec["rate"])),
    )
    mid = adjusted_mid(book, m.reward_min_size)
    if mid is None:
        return 0.0
    q1, q2 = competitor_scores(book, m, mid)
    return (q1 + q2) / 2


def run_market(rec: dict, band: float, size: float, reward_scale: float = 1.0):
    mids = minute_grid([tuple(x) for x in rec["history"]])
    prints = [Print(*t) for t in rec["trades"]]
    return replay_trades(
        mids,
        prints,
        max_spread=rec["max_spread"],
        tick=rec["tick"],
        min_size=rec["min_size"],
        min_order_size=rec["min_order_size"],
        daily_rate=rec["rate"] * reward_scale,
        others_q=rec["_others"],
        band_fraction=band,
        size_multiplier=size,
    )


def main() -> None:
    recs = []
    for path in sorted(DATA.glob("*.json")):
        rec = json.loads(path.read_text())
        if len(rec["history"]) < 60:
            continue
        rec["_others"] = others_q(rec)
        recs.append(rec)
    train = recs[::2]
    test = recs[1::2]
    n_trades = sum(len(r["trades"]) for r in recs)
    days = [((r["history"][-1][0] - r["history"][0][0]) / 86400) for r in recs]
    print(
        f"{len(recs)} markets, {n_trades} taker trades, {sum(days):.1f} market-days (median {statistics.median(days):.1f})"
    )
    print("\nband size | set   | reward$/d trade$/d  net$/d  fills/d  markout1h$/d")
    table = {}
    for band in BANDS:
        for size in SIZES:
            for name, group in (("train", train), ("test", test)):
                res = [run_market(r, band, size) for r in group]
                d = sum(x.days for x in res) or 1
                row = (
                    sum(x.reward for x in res) / d,
                    sum(x.trading_pnl for x in res) / d,
                    sum(x.reward + x.trading_pnl for x in res) / d,
                    sum(x.fills for x in res) / d,
                    sum(x.markout_1h for x in res) / d,
                )
                table[(band, size, name)] = row
                print(
                    f"{band:4.1f} {size:4.1f} | {name:5} | {row[0]:9.2f} {row[1]:8.2f} {row[2]:7.2f} {row[3]:8.2f} {row[4]:12.2f}"
                )
    print("\nTrading P&L only (rewards ignored), all markets, per market-day:")
    for band in BANDS:
        res = [run_market(r, band, 1.0) for r in recs]
        d = sum(x.days for x in res) or 1
        losers = sum(1 for x in res if x.trading_pnl < 0)
        print(
            f"band {band:.1f}: trade$/d {sum(x.trading_pnl for x in res) / d:7.2f}, markets losing on trades {losers}/{len(res)}"
        )
    print("\nPer market at band 0.6, size 1.0 (type breakdown):")
    for r in recs:
        x = run_market(r, 0.6, 1.0)
        t = r["type"]
        print(
            f"  vol24h {t['volume_24h']:>10.0f} spread {t['spread']:.3f} price {r['yes_price']:.2f} "
            f"rate {r['rate']:>6.0f} others_q {r['_others']:>8.1f} trades {len(r['trades']):>5} | "
            f"reward/d {x.reward / max(x.days, 1e-9):7.2f} trade/d {x.trading_pnl / max(x.days, 1e-9):7.2f} "
            f"fills {x.fills:>4} | {r['question'][:45]}"
        )


if __name__ == "__main__":
    main()
