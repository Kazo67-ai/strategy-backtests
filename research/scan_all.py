"""Rank ALL current reward markets for a ~$110 bankroll by expected NET $/day per $ locked.

    python research/scan_all.py

1. List every reward market (10,000+), keep those a small account can quote:
   min size <= 45, price 0.10-0.90, > 72 h to end, 24 h move <= 10c, no fast or
   weather keywords.
2. Price each against its live book with the bot's own selector (band 0.6): our
   reward share (capped at 50% when nobody else is in the band), cash locked.
3. For the best gross candidates with a book no wider than 3x the band, measure the
   trading cost from the last 7 days of real prints with the bot's replay.
   No trades = unmeasured: charged the average measured cost instead of zero.
"""

from __future__ import annotations

import asyncio
import statistics
import sys
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from polymarket import AsyncPublicClient  # noqa: E402

from pmm.config import Settings  # noqa: E402
from pmm.exchange import fetch_books  # noqa: E402
from pmm.selector import evaluate, market_from_reward, prefilter  # noqa: E402
from pmm.sim import minute_grid, price_points, replay_trades, trade_prints  # noqa: E402

MAX_MIN_SIZE = Decimal(45)
MAX_WIDTH = 3.0
MEASURE = 45
LIST_SECONDS = 360


async def main() -> None:
    settings = Settings()
    settings.selection.exclude_keywords = [*settings.selection.exclude_keywords, "temperature"]
    now = datetime.now(UTC)
    t0 = time.time()
    listed = kept = 0
    pool = []
    async with AsyncPublicClient() as client:
        seen: set[str] = set()
        repeats = 0
        async for rm in client.list_reward_markets(page_size=500).iter_items():
            listed += 1
            if time.time() - t0 > LIST_SECONDS:
                print("listing time limit reached")
                break
            if str(rm.condition_id) in seen:  # guard against repeated rows across pages
                repeats += 1
                if repeats >= 2000:
                    break
                continue
            repeats = 0
            seen.add(str(rm.condition_id))
            m = market_from_reward(rm, now)
            if m is None or m.reward_min_size > MAX_MIN_SIZE:
                continue
            yes_price = next((t.price for t in rm.tokens if str(t.asset_id) == m.yes_asset), None)
            if prefilter(m, yes_price, settings, now):
                continue
            kept += 1
            pool.append(m)
        print(
            f"listed {listed} rows = {len(seen)} unique reward markets in {time.time() - t0:.0f}s; "
            f"{kept} pass the small-account filters"
        )
        books = await fetch_books(client, [m.yes_asset for m in pool])
        deployable = Decimal(88)
        priced = []
        for m in pool:
            book = books.get(m.yes_asset)
            if book is None or book.best_bid is None or book.best_ask is None:
                continue
            c = evaluate(m, book, settings, deployable)
            if c.mid is None or c.capital <= 0:
                continue
            width = float(book.best_ask - book.best_bid) / float(m.reward_max_spread)
            share = min(c.share, 0.5) if c.competition == 0 else c.share
            priced.append(
                dict(m=c.market, c=c, width=width, share=share, reward=share * float(m.daily_rate), book=book)
            )
        narrow = [p for p in priced if p["width"] <= MAX_WIDTH]
        print(f"{len(priced)} priced; {len(narrow)} with a book no wider than {MAX_WIDTH}x the band")
        narrow.sort(key=lambda p: p["reward"] / float(p["c"].capital), reverse=True)
        for p in narrow[:MEASURE]:
            m = p["m"]
            mids = minute_grid(await price_points(client, m.yes_asset, 7))
            prints = await trade_prints(client, m.condition_id, m.yes_asset, 7, limit=4000)
            p["trades"] = len(prints)
            if len(mids) < 120 or not prints:
                p["trading"] = None
                continue
            res = replay_trades(
                mids,
                prints,
                max_spread=float(m.reward_max_spread),
                tick=float(p["book"].tick),
                min_size=float(m.reward_min_size),
                min_order_size=float(p["book"].min_order_size),
                daily_rate=0.0,
                others_q=p["c"].competition,
                band_fraction=settings.quoting.band_fraction,
                vol_move_limit=settings.risk.vol_move_limit,
                cooldown_seconds=settings.risk.cooldown_seconds,
                guard_move=settings.risk.guard_move,
                max_one_day_change=settings.selection.max_one_day_change,
            )
            p["trading"] = res.trading_pnl / max(res.days, 1e-9)
    measured = [p["trading"] for p in narrow[:MEASURE] if p.get("trading") is not None]
    prior = min(statistics.mean(measured), -0.25) if measured else -0.5
    print(
        f"measured {len(measured)} markets; mean trading {statistics.mean(measured):+.2f} $/day; prior for unmeasured {prior:+.2f}"
    )
    for p in narrow[:MEASURE]:
        cost = p["trading"] if p.get("trading") is not None else prior
        p["net"] = p["reward"] + cost
        p["per_dollar"] = p["net"] / float(p["c"].capital)
    ranked = sorted(narrow[:MEASURE], key=lambda p: p["per_dollar"], reverse=True)
    print(
        "\n  pool  min  band   mid spread width comp  share est.rew trading    net  net/$ locked  cost  market"
    )
    for p in ranked[:15]:
        m, c, b = p["m"], p["c"], p["book"]
        cost = "measured" if p.get("trading") is not None else "unmeasured"
        trading = p["trading"] if p.get("trading") is not None else prior
        print(
            f"{float(m.daily_rate):6.0f} {float(m.reward_min_size):4.0f} {float(m.reward_max_spread):5.3f} "
            f"{float(c.mid):5.2f} {float(b.best_ask - b.best_bid):6.3f} {p['width']:5.1f} {c.competition:5.0f} "
            f"{p['share']:5.0%} {p['reward']:7.2f} {trading:+7.2f} {p['net']:+6.2f} {p['net'] / float(c.capital):6.1%} "
            f"${float(c.capital):5.1f} {cost:10} {m.question[:55]} [{p.get('trades', 0)} trades]"
        )
    good = [p for p in ranked if p["net"] >= 1.0 and p.get("trading") is not None]
    print(f"\n{len(good)} measured markets with an estimated net >= $1/day")


if __name__ == "__main__":
    asyncio.run(main())
