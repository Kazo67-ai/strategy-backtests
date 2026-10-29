"""Do one-sided quoting while holding inventory, or stronger skew, cut trading losses?

    python research/inventory_variants.py --markets 20

Takes the selector's shortlist (config.toml filters, best pool per min size first),
downloads 7 days of 1-minute mids and real taker prints for markets with enough
history, and replays the bot (pmm.sim.replay_trades, base settings from config.toml)
under variants:
  - base: config as is
  - one_sided: max_inventory_usd = 1 -> once any inventory is held, only the side that
    reduces it is quoted (that is what the exposure cap does in pmm.quoting / sim)
  - inv_10: max_inventory_usd = 10
  - skew_2 / skew_2_max6: more aggressive inventory skew
  - band_7 / band_5 / band_4 / band_3: other band_fraction values
Reward is reported relative to base (score share against a huge fixed competitor, so it
is proportional to our time-weighted Q_min score). Writes research/data/inventory_variants.json.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from polymarket import AsyncPublicClient  # noqa: E402

from pmm.config import load_settings  # noqa: E402
from pmm.selector import market_from_reward, prefilter  # noqa: E402
from pmm.sim import minute_grid, price_points, replay_trades, trade_prints  # noqa: E402

VARIANTS = {
    "base": {},
    "one_sided": {"max_inventory_usd": 1.0},
    "inv_10": {"max_inventory_usd": 10.0},
    "skew_2": {"skew_ticks_per_clip": 2.0},
    "skew_2_max6": {"skew_ticks_per_clip": 2.0, "max_skew_ticks": 6},
    "band_7": {"band_fraction": 0.7},
    "band_5": {"band_fraction": 0.5},
    "band_4": {"band_fraction": 0.4},
    "band_3": {"band_fraction": 0.3},
}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--markets", type=int, default=20)
    ap.add_argument("--shortlist", type=int, default=60)
    ap.add_argument("--strict", action="store_true", help="fill only on prints strictly through our price (queue-safe)")
    args = ap.parse_args()
    if args.strict:
        import pmm.fills

        def strict(p, side, price):
            if side == "bid":
                return p.direction < 0 and p.yes_price < price - 1e-9
            return p.direction > 0 and p.yes_price > price + 1e-9

        pmm.fills.reaches = strict
    s = load_settings(Path("config.toml"))
    sel, q, r = s.selection, s.quoting, s.risk
    now = datetime.now(UTC)
    rows = []
    async with AsyncPublicClient() as client:
        passing, seen = [], 0
        async for rm in client.list_reward_markets(
            order_by="rate_per_day", sort_direction="DESC", page_size=500
        ).iter_items():
            seen += 1
            if seen > sel.scan_limit:
                break
            m = market_from_reward(rm, now)
            if m is None:
                continue
            yes = next((t.price for t in rm.tokens if str(t.asset_id) == m.yes_asset), None)
            if not prefilter(m, yes, s, now) and m.reward_min_size <= 50:
                passing.append(m)
        uniq = {m.condition_id: m for m in passing}
        passing = sorted(uniq.values(), key=lambda m: m.daily_rate / max(m.reward_min_size, Decimal(1)), reverse=True)
        for m in passing[: args.shortlist]:
            if len(rows) >= args.markets:
                break
            mids = minute_grid(await price_points(client, m.yes_asset, 7))
            if len(mids) < 3 * 1440:  # need >= 3 days of history
                continue
            prints = await trade_prints(client, m.condition_id, m.yes_asset, 7, limit=4000)
            if len(prints) < 20:
                continue
            base = dict(
                max_spread=float(m.reward_max_spread), tick=float(m.tick), min_size=float(m.reward_min_size),
                min_order_size=float(m.min_order_size), daily_rate=1e6, others_q=1e9,
                band_fraction=q.band_fraction, size_multiplier=float(q.size_multiplier),
                skew_ticks_per_clip=q.skew_ticks_per_clip, max_skew_ticks=q.max_skew_ticks,
                max_inventory_usd=float(q.max_inventory_usd), vol_move_limit=r.vol_move_limit,
                cooldown_seconds=r.cooldown_seconds, guard_move=r.guard_move,
                max_one_day_change=sel.max_one_day_change,
            )
            row = {"q": m.question, "cid": m.condition_id, "pool": float(m.daily_rate), "prints": len(prints)}
            for name, over in VARIANTS.items():
                res = replay_trades(mids, prints, **{**base, **over})
                row[name] = {
                    "trading_per_day": res.trading_pnl / res.days if res.days else 0.0,
                    "reward_units": res.reward,
                    "fills": res.fills,
                    "days": res.days,
                }
            rows.append(row)
            b = row["base"]
            print(f"{len(rows):2d} {b['trading_per_day']:+7.2f}/d one_sided {row['one_sided']['trading_per_day']:+7.2f}/d "
                  f"rew x{row['one_sided']['reward_units'] / max(b['reward_units'], 1e-9):.2f}  {m.question[:60]}", flush=True)
    Path("research/data").mkdir(parents=True, exist_ok=True)
    name = "inventory_variants_strict.json" if args.strict else "inventory_variants.json"
    Path("research/data", name).write_text(json.dumps(rows, indent=1))
    print("\nvariant        trading$/d(sum)  mean/mkt  reward vs base  fills")
    for name in VARIANTS:
        tp = sum(x[name]["trading_per_day"] for x in rows)
        rw = sum(x[name]["reward_units"] for x in rows) / max(sum(x["base"]["reward_units"] for x in rows), 1e-9)
        fl = sum(x[name]["fills"] for x in rows)
        print(f"{name:14s} {tp:+14.2f} {tp / max(len(rows), 1):+9.3f} {rw:14.2f} {fl:6d}")


if __name__ == "__main__":
    asyncio.run(main())
