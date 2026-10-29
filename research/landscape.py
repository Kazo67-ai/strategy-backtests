"""Snapshot of the whole reward-market landscape, priced against live books.

Read-only public calls only. For every reward market with an active pool:
pool start date, market created_at, event, native + sponsored daily rate, and (for
pools >= --min-rate) the live YES book priced with the bot's own selector.evaluate():
in-band competition, our estimated share at min size and expected $/day.

Used by research/MAKER_PLAYBOOK.md for: new-pool contest speed (pool age vs
competition), new pools per day, sponsored pools, multi-outcome events.

    python research/landscape.py --min-rate 2
    -> research/data/landscape_<utc>.csv (+ .json with the sponsored list)
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from polymarket import AsyncPublicClient  # noqa: E402

from pmm.config import Settings  # noqa: E402
from pmm.exchange import book_from_sdk  # noqa: E402
from pmm.selector import evaluate, market_from_reward, prefilter  # noqa: E402

OUT = Path(__file__).parent / "data"


def pool_start(rm, now):
    starts = [c.start_date for c in rm.rewards_config if c.start_date <= now]
    return min(starts) if starts else None


async def main(min_rate: float) -> None:
    now = datetime.now(UTC)
    OUT.mkdir(exist_ok=True)
    stamp = now.strftime("%Y%m%dT%H%MZ")
    settings = Settings()
    loose = Settings()
    loose.selection.max_one_day_change = 1.0
    loose.selection.min_hours_to_end = 0
    async with AsyncPublicClient() as client:
        t0 = time.time()
        rows = []
        seen = set()
        async for page in client.list_reward_markets(
            order_by="rate_per_day", sort_direction="DESC", page_size=500
        ):
            fresh = [rm for rm in page.items if str(rm.condition_id) not in seen]
            seen.update(str(rm.condition_id) for rm in fresh)
            rows += fresh
            print(f"  {len(rows)} markets ({time.time() - t0:.0f}s)", flush=True)
            # Sorted by rate DESC: stop once a whole page pays nothing (the listing also
            # carries markets with empty or expired configs) or the cursor stops advancing.
            if not fresh or not any(market_from_reward(rm, now) for rm in fresh):
                break
            if len(rows) >= 40_000:
                break
        print(f"{len(rows)} reward markets in {time.time() - t0:.0f}s")

        sponsored = {}
        async for cr in client.list_current_rewards(sponsored=True).iter_items():
            sponsored[str(cr.condition_id)] = cr
        print(f"{len(sponsored)} markets with a sponsored pool")

        event_count = Counter(str(rm.event_id) for rm in rows)
        priced = []
        for rm in rows:
            m = market_from_reward(rm, now)
            if m is None or float(m.daily_rate) < min_rate:
                continue
            priced.append((rm, m))
        print(f"{len(priced)} with an active native pool >= ${min_rate}/day; fetching books")

        books = {}
        ids = [m.yes_asset for _, m in priced]
        for i in range(0, len(ids), 400):
            for ob in await client.get_order_books(asset_ids=ids[i : i + 400]):
                books[str(ob.asset_id)] = book_from_sdk(ob)
            await asyncio.sleep(0.5)
        print(f"{len(books)} books")

        out_rows = []
        for rm, m in priced:
            book = books.get(m.yes_asset)
            sp = sponsored.get(m.condition_id)
            yes_price = next((t.price for t in rm.tokens if str(t.asset_id) == m.yes_asset), None)
            row = {
                "condition_id": m.condition_id,
                "event_id": str(rm.event_id),
                "event_markets": event_count[str(rm.event_id)],
                "question": m.question[:120],
                "slug": rm.market_slug,
                "created_at": rm.created_at.isoformat(),
                "pool_start": (pool_start(rm, now) or now).isoformat(),
                "end_date": rm.end_date.isoformat() if rm.end_date else "",
                "rate": float(m.daily_rate),
                "sponsored_rate": float(sp.sponsored_daily_rate or 0) if sp else 0.0,
                "min_size": float(m.reward_min_size),
                "max_spread": float(m.reward_max_spread),
                "competitiveness": rm.market_competitiveness,
                "volume_24h": float(rm.volume_24hr),
                "one_day_change": float(rm.one_day_price_change),
                "yes_price": float(yes_price) if yes_price is not None else "",
                "filtered_strict": ";".join(prefilter(m, yes_price, settings, now)),
                "filtered_loose": ";".join(prefilter(m, yes_price, loose, now)),
            }
            if book is not None:
                c = evaluate(m, book, settings, Decimal(10**9))
                row.update(
                    best_bid=float(book.best_bid) if book.best_bid is not None else "",
                    best_ask=float(book.best_ask) if book.best_ask is not None else "",
                    tick=float(book.tick),
                    mid=float(c.mid) if c.mid is not None else "",
                    competition=round(c.competition, 2),
                    share=round(c.share, 4),
                    expected_daily=round(c.expected_daily, 3),
                    capital=float(c.capital),
                    eval_reasons=";".join(r for r in c.reasons if not r.startswith("~$")),
                )
            out_rows.append(row)

    keys = sorted({k for r in out_rows for k in r}, key=lambda k: list(out_rows[0]).index(k) if k in out_rows[0] else 99)
    path = OUT / f"landscape_{stamp}.csv"
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(out_rows)
    sp_path = OUT / f"sponsored_{stamp}.json"
    sp_path.write_text(
        json.dumps(
            [
                {
                    "condition_id": cid,
                    "sponsored_daily_rate": float(cr.sponsored_daily_rate or 0),
                    "native_daily_rate": float(cr.native_daily_rate or 0),
                    "sponsors_count": cr.sponsors_count,
                    "max_spread": cr.rewards_max_spread,
                    "min_size": float(cr.rewards_min_size or 0),
                    "starts": [c.start_date.isoformat() for c in cr.rewards_config],
                }
                for cid, cr in sponsored.items()
            ]
        )
    )
    # Full market list too (cheap) for pool-start / created_at statistics.
    all_path = OUT / f"allmarkets_{stamp}.json"
    all_path.write_text(
        json.dumps(
            [
                {
                    "condition_id": str(rm.condition_id),
                    "event_id": str(rm.event_id),
                    "created_at": rm.created_at.isoformat(),
                    "configs": [
                        (c.start_date.isoformat(), float(c.rate_per_day), str(c.asset_address))
                        for c in rm.rewards_config
                    ],
                    "competitiveness": rm.market_competitiveness,
                    "question": rm.question[:100],
                }
                for rm in rows
            ]
        )
    )
    print(f"wrote {path}, {sp_path}, {all_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-rate", type=float, default=2.0)
    args = parser.parse_args()
    asyncio.run(main(args.min_rate))
