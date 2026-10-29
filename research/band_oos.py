"""Out-of-sample check of the per-market band choice (0.4 vs 0.6).

    python research/band_oos.py --set original            # the 30 markets of inventory_variants.json
    python research/band_oos.py --set fresh --markets 20  # a fresh shortlist without those 30

For each market: the live book gives our reward share at band 0.6 and at 0.4 through the
selector's own `evaluate` (real tick rounding, min_ticks_from_mid floor, competition), and
`rescale_share` gives the implemented shortcut for comparison. The 7-day tape is split in
half by time. The band is picked on the first half (reward + replayed trading, needing at
least 25 prints in that half, i.e. the implemented 50-in-7-days rule scaled), then all
policies are scored on the second half. Default and strict (queue-safe) fills.
Writes research/data/band_oos_<set>.json. Read-only.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from polymarket import AsyncPublicClient  # noqa: E402

import pmm.fills  # noqa: E402
from pmm.config import load_settings  # noqa: E402
from pmm.exchange import fetch_books  # noqa: E402
from pmm.selector import evaluate, market_from_reward, prefilter, rescale_share  # noqa: E402
from pmm.sim import minute_grid, price_points, replay_trades, trade_prints  # noqa: E402

LOOSE = pmm.fills.reaches


def strict(p, side, price):
    if side == "bid":
        return p.direction < 0 and p.yes_price < price - 1e-9
    return p.direction > 0 and p.yes_price > price + 1e-9


def trading(mids, prints, m, s, band, fill):
    pmm.fills.reaches = fill
    q, r, sel = s.quoting, s.risk, s.selection
    res = replay_trades(
        mids, prints, max_spread=float(m.reward_max_spread), tick=float(m.tick),
        min_size=float(m.reward_min_size), min_order_size=float(m.min_order_size), daily_rate=0.0,
        others_q=0.0, band_fraction=band, size_multiplier=float(q.size_multiplier),
        skew_ticks_per_clip=q.skew_ticks_per_clip, max_skew_ticks=q.max_skew_ticks,
        max_inventory_usd=float(q.max_inventory_usd), vol_move_limit=r.vol_move_limit,
        cooldown_seconds=r.cooldown_seconds, guard_move=r.guard_move,
        max_one_day_change=sel.max_one_day_change,
    )
    pmm.fills.reaches = LOOSE
    return res.trading_pnl / res.days if res.days > 0 else 0.0


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=["original", "fresh"], default="original")
    ap.add_argument("--markets", type=int, default=30)
    args = ap.parse_args()
    s = load_settings(Path("config.toml"))
    deployable = Decimal("88")
    orig = {r["cid"] for r in json.loads(Path("research/data/inventory_variants.json").read_text())}
    now = datetime.now(UTC)
    rows = []
    async with AsyncPublicClient() as client:
        passing, seen = {}, 0
        async for rm in client.list_reward_markets(
            order_by="rate_per_day", sort_direction="DESC", page_size=500
        ).iter_items():
            seen += 1
            if seen > s.selection.scan_limit:
                break
            m = market_from_reward(rm, now)
            if m is None:
                continue
            yes = next((t.price for t in rm.tokens if str(t.asset_id) == m.yes_asset), None)
            in_orig = m.condition_id in orig
            if args.set == "original" and in_orig:
                passing[m.condition_id] = m
            elif args.set == "fresh" and not in_orig and not prefilter(m, yes, s, now) and m.reward_min_size <= 50:
                passing[m.condition_id] = m
        cands = sorted(passing.values(), key=lambda m: m.daily_rate / max(m.reward_min_size, Decimal(1)), reverse=True)
        books = await fetch_books(client, [m.yes_asset for m in cands[:150]])
        for m in cands[:150]:
            if len(rows) >= args.markets:
                break
            book = books.get(m.yes_asset)
            if book is None:
                continue
            c6 = evaluate(m, book, s, deployable)
            if c6.mid is None:
                continue
            s4 = dataclasses.replace(s, quoting=dataclasses.replace(s.quoting, band_fraction=0.4))
            c4 = evaluate(m, book, s4, deployable)
            mids = minute_grid(await price_points(client, m.yes_asset, 7))
            if len(mids) < 3 * 1440:
                continue
            prints = await trade_prints(client, m.condition_id, m.yes_asset, 7, limit=4000)
            if len(prints) < 10:
                continue
            mk = dataclasses.replace(m, tick=book.tick, min_order_size=book.min_order_size)
            half = mids[0][0] + (mids[-1][0] - mids[0][0]) / 2
            m1, m2 = [x for x in mids if x[0] < half], [x for x in mids if x[0] >= half]
            p1, p2 = [p for p in prints if p.ts < half], [p for p in prints if p.ts >= half]
            pool = float(m.daily_rate)
            row = {
                "q": m.question, "cid": m.condition_id, "pool": pool, "prints1": len(p1), "prints2": len(p2),
                "tick": float(book.tick), "v": float(m.reward_max_spread),
                "share6": c6.share, "share4_eval": c4.share,
                "share4_rescale": rescale_share(c6.share, 0.6, 0.4),
                "eligible6": c6.eligible, "reasons6": c6.reasons,
            }
            for fname, fill in (("loose", LOOSE), ("strict", strict)):
                for band in (0.6, 0.4):
                    row[f"{fname}_t1_{band}"] = trading(m1, p1, mk, s, band, fill) if p1 else 0.0
                    row[f"{fname}_t2_{band}"] = trading(m2, p2, mk, s, band, fill) if p2 else 0.0
            rows.append(row)
            print(f"{len(rows):2d} sh6 {c6.share:.3f} sh4 eval {c4.share:.3f} rescale {row['share4_rescale']:.3f} "
                  f"p1 {len(p1):4d} p2 {len(p2):4d}  {m.question[:55]}", flush=True)
    Path(f"research/data/band_oos_{args.set}.json").write_text(json.dumps(rows, indent=1))
    report(rows)


def report(rows) -> None:
    print(f"\n{len(rows)} markets. Second-half net $/day summed (reward = live share x pool):")
    for fname in ("loose", "strict"):
        for share4 in ("share4_eval", "share4_rescale"):
            tot = {"always_0.6": 0.0, "always_0.4": 0.0, "pick": 0.0}
            n4 = 0
            for r in rows:
                rw6, rw4 = r["share6"] * r["pool"], r[share4] * r["pool"]
                net2_6 = rw6 + r[f"{fname}_t2_0.6"]
                net2_4 = rw4 + r[f"{fname}_t2_0.4"]
                pick4 = r["prints1"] >= 25 and rw4 + r[f"{fname}_t1_0.4"] > rw6 + r[f"{fname}_t1_0.6"]
                n4 += pick4
                tot["always_0.6"] += net2_6
                tot["always_0.4"] += net2_4
                tot["pick"] += net2_4 if pick4 else net2_6
            print(f"  fills={fname:6s} reward@0.4 from {share4:15s}: "
                  + ", ".join(f"{k} {v:+7.2f}" for k, v in tot.items()) + f"  (pick chose 0.4 in {n4})")
        t6 = sum(r[f"{fname}_t2_0.6"] for r in rows)
        t4 = sum(r[f"{fname}_t2_0.4"] for r in rows)
        print(f"  fills={fname:6s} second-half trading only: 0.6 {t6:+.2f}, 0.4 {t4:+.2f}")
    ratios = [(r["share4_eval"] / r["share6"], r["share4_rescale"] / r["share6"]) for r in rows if 0 < r["share6"] < 0.5]
    if ratios:
        import statistics
        print(f"  share ratio 0.4/0.6 (contested markets, n={len(ratios)}): evaluate median "
              f"{statistics.median(a for a, _ in ratios):.2f}, rescale median {statistics.median(b for _, b in ratios):.2f}")


if __name__ == "__main__":
    asyncio.run(main())
