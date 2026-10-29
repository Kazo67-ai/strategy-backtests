"""Download real data for the parameter study.

For every current reward market that passes the selector's keyword/price filters and
fits a ~$110 bankroll: the live YES book (competition estimate), up to 14 days of
1-minute price history, and every taker trade in that window (both outcomes,
converted to YES terms). Writes one JSON file per market to research/data/.

    python research/collect.py --per-source 12
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from polymarket import AsyncPublicClient  # noqa: E402

from pmm.config import Settings  # noqa: E402
from pmm.exchange import book_from_sdk  # noqa: E402
from pmm.selector import market_from_reward, prefilter  # noqa: E402

OUT = Path(__file__).parent / "data"
DAYS = 7
MAX_TRADES = 4_000


def permissive_settings() -> Settings:
    """Keep the keyword and price-range filters; leave the move/end-date filters to the study."""
    s = Settings()
    s.selection.max_one_day_change = 1.0
    s.selection.min_hours_to_end = 0
    return s


SOURCES = (
    ("rate_per_day", "DESC"),  # the biggest pools (what `pmm scan` sees)
    ("volume_24hr", "DESC"),  # the most traded reward markets, any pool size
    ("created_at", "DESC"),  # new markets: small pools, thin and wide books
)


async def reward_markets(client, now, order_by: str, direction: str, limit: int = 400, query=None):
    out = []
    async for rm in client.list_reward_markets(
        query=query, order_by=order_by, sort_direction=direction, page_size=500
    ).iter_items():
        if len(out) >= limit:  # the full listing has 10,000+ markets
            break
        m = market_from_reward(rm, now)
        if m is None:
            continue
        yes_price = next((t.price for t in rm.tokens if str(t.asset_id) == m.yes_asset), None)
        out.append((rm, m, yes_price))
    return out


async def trades_for(client, condition_id: str, yes_asset: str, since: datetime):
    rows = []
    async for t in client.list_trades(
        condition_id=condition_id, taker_only=True, page_size=1000
    ).iter_items():
        if t.timestamp < since:
            break
        price = float(t.price)
        is_yes = str(t.asset_id) == yes_asset
        yes_price = price if is_yes else 1 - price
        # +1: the taker bought YES (or sold NO): it lifts YES asks at or below yes_price.
        # -1: the taker sold YES (or bought NO): it hits YES bids at or above yes_price.
        direction = 1 if (t.side == "BUY") == is_yes else -1
        rows.append((t.timestamp.timestamp(), round(yes_price, 6), direction, float(t.size)))
        if len(rows) >= MAX_TRADES:
            break
    rows.sort()
    return rows


async def history_for(client, asset_id: str, start: datetime, end: datetime):
    points = client.list_price_history(asset_id=asset_id, start=start, end=end, bucket_seconds=60)
    return [(p.timestamp.timestamp(), float(p.price)) async for p in points.iter_items()]


def market_type(rm, m) -> dict:
    return {
        "volume_24h": float(rm.volume_24hr),
        "spread": float(rm.spread),
        "competitiveness": float(rm.market_competitiveness),
        "one_day_change": float(rm.one_day_price_change),
        "event_slug": rm.event_slug,
        "end_date": m.end_date.isoformat() if m.end_date else None,
        "created_at": rm.created_at.isoformat(),
    }


async def main(per_source: int, max_min_size: float, query: str | None = None) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    since = now - timedelta(days=DAYS)
    loose = permissive_settings()
    strict = Settings()
    async with AsyncPublicClient() as client:
        sample = []
        taken = {p.stem for p in OUT.glob("*.json")}
        sources = SOURCES if query is None else (("volume_24hr", "DESC"),)
        for order_by, direction in sources:
            markets = await reward_markets(client, now, order_by, direction, query=query)
            eligible = []
            for rm, m, yes_price in markets:
                if m.condition_id in taken or prefilter(m, yes_price, loose, now):
                    continue
                if m.reward_min_size > Decimal(str(max_min_size)):
                    continue
                eligible.append((rm, m, yes_price, not prefilter(m, yes_price, strict, now), order_by))
            # Spread each source's sample across volume levels.
            eligible.sort(key=lambda e: float(e[0].volume_24hr))
            step = max(1, len(eligible) // per_source)
            picked = eligible[::step][:per_source]
            if query is not None:
                picked = [(*e[:4], f"query:{query}") for e in picked]
            taken.update(e[1].condition_id for e in picked)
            sample.extend(picked)
            print(f"{order_by}: {len(markets)} listed, {len(eligible)} eligible, {len(picked)} sampled")
        for i, (rm, m, yes_price, strict_ok, source) in enumerate(sample):
            path = OUT / f"{m.condition_id}.json"
            if path.exists():
                continue
            t0 = time.time()
            book = book_from_sdk(await client.get_order_book(asset_id=m.yes_asset))
            history = await history_for(client, m.yes_asset, since, now)
            trades = await trades_for(client, m.condition_id, m.yes_asset, since)
            try:
                full = await client.get_market(id=m.market_id)
                taker_delay = full.trading.seconds_delay or 0
            except Exception:
                taker_delay = None
            record = {
                "source": source,
                "taker_delay": taker_delay,
                "condition_id": m.condition_id,
                "question": m.question,
                "yes_asset": m.yes_asset,
                "no_asset": m.no_asset,
                "rate": float(m.daily_rate),
                "min_size": float(m.reward_min_size),
                "max_spread": float(m.reward_max_spread),
                "tick": float(book.tick),
                "min_order_size": float(book.min_order_size),
                "yes_price": float(yes_price) if yes_price is not None else None,
                "passes_default_prefilter": strict_ok,
                "type": market_type(rm, m),
                "book": {
                    "bids": [(float(lv.price), float(lv.size)) for lv in book.bids],
                    "asks": [(float(lv.price), float(lv.size)) for lv in book.asks],
                },
                "history": history,
                "trades": trades,
                "collected_at": now.timestamp(),
            }
            path.write_text(json.dumps(record))
            print(
                f"[{i + 1}/{len(sample)}] {m.question[:60]!r}: {len(history)} prices, "
                f"{len(trades)} trades ({time.time() - t0:.1f}s)"
            )
            await asyncio.sleep(0.5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-source", type=int, default=12)
    parser.add_argument("--max-min-size", type=float, default=90)
    parser.add_argument("--query", help="only reward markets matching this text (e.g. temperature)")
    args = parser.parse_args()
    asyncio.run(main(args.per_source, args.max_min_size, args.query))
