"""Calibrate the reward estimate against real payouts, without money.

Polymarket's reward payouts are public (``list_activity(type=REWARD)``) but not split by
market. A maker that trades in only one reward market is the exception: its payout is
that market's payout. For each such maker this script compares

    realized share  = its average daily reward over 7 days / the market's daily pool
    predicted share = what ``selector.evaluate`` gives a 20-share maker in that market now

and prints the ratio. Makers are found on the maker side of recent trades (the full
trade feed minus the taker-only feed).

RESULT (2026-11-09, 400 largest pools): it does not work. Rewards are paid for resting
orders whether or not anyone trades with them, so "traded in one market" does not mean
"quoted in one market": two wallets that traded only in "Iran leadership change" were
paid 3.5-3.7x that market's whole $100/day pool. Public data cannot pin a payout to a
market; only a live account's own earnings (``pmm report``) can calibrate the estimate.

    python research/real_share_check.py [--markets 400] [--max-markets-per-wallet 1]
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import json
import statistics
import sys
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from polymarket import AsyncPublicClient  # noqa: E402

from pmm.config import load_settings  # noqa: E402
from pmm.exchange import fetch_books  # noqa: E402
from pmm.selector import evaluate, market_from_reward  # noqa: E402

TRADES = "https://data-api.polymarket.com/v2/trades"
OUT = Path(__file__).parent / "data"
DAYS = 7


async def makers_of(h: httpx.AsyncClient, cid: str) -> dict[str, list[float]]:
    """Maker wallets in a market's last 500 trades, with their fill sizes."""
    full = (await h.get(TRADES, params={"condition_id": cid, "taker_only": "false", "limit": 500})).json()[
        "data"
    ]
    taker = (await h.get(TRADES, params={"condition_id": cid, "taker_only": "true", "limit": 500})).json()[
        "data"
    ]
    takers = {(t["transaction_hash"], t["proxy_wallet"]) for t in taker}
    out: dict[str, list[float]] = collections.defaultdict(list)
    for t in full:
        if (t["transaction_hash"], t["proxy_wallet"]) not in takers:
            out[t["proxy_wallet"]].append(float(t["size"]))
    return out


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--markets", type=int, default=400, help="largest reward pools to look in")
    ap.add_argument("--max-markets-per-wallet", type=int, default=1)
    args = ap.parse_args()
    settings = load_settings(Path("config.small.toml"), env_file=None)
    now = datetime.now(UTC)
    since = int(time.time() - DAYS * 86400)
    sem = asyncio.Semaphore(8)

    async with httpx.AsyncClient(timeout=30) as h, AsyncPublicClient() as pm:
        markets = {}
        async for rm in pm.list_reward_markets(
            order_by="rate_per_day", sort_direction="DESC", page_size=500
        ).iter_items():
            m = market_from_reward(rm, now)
            if m is not None:
                markets[m.condition_id] = m
            if len(markets) >= args.markets:
                break
        print(
            f"{len(markets)} reward markets, pools ${min(float(m.daily_rate) for m in markets.values()):.0f}"
            f"-{max(float(m.daily_rate) for m in markets.values()):.0f}/day",
            flush=True,
        )

        async def one(cid: str):
            async with sem:
                try:
                    return cid, await makers_of(h, cid)
                except Exception:  # a market without trades or a transient error
                    return cid, {}

        seen: dict[str, dict[str, list[float]]] = collections.defaultdict(dict)
        for cid, mk in await asyncio.gather(*(one(c) for c in markets)):
            for w, sizes in mk.items():
                seen[w][cid] = sizes
        local = {w: c for w, c in seen.items() if len(c) <= args.max_markets_per_wallet}
        print(
            f"{len(seen)} maker wallets; {len(local)} make in at most {args.max_markets_per_wallet} of these markets",
            flush=True,
        )

        async def history(w: str):
            """All markets the wallet traded in over DAYS (any market, not only reward ones) and its rewards."""
            async with sem:
                try:
                    traded, n = set(), 0
                    async for a in pm.list_activity(
                        user=w, activity_types=["TRADE"], start=since, page_size=500
                    ).iter_items():
                        traded.add(a.condition_id)
                        n += 1
                        if n >= 2000:
                            break
                    daily = collections.Counter()
                    async for a in pm.list_activity(
                        user=w, activity_types=["REWARD"], start=since, page_size=100
                    ).iter_items():
                        daily[a.timestamp.date().isoformat()] += float(a.amount)
                    return w, traded, daily
                except Exception:
                    return w, None, None

        rows = []
        for w, traded, daily in await asyncio.gather(*(history(w) for w in local)):
            if traded is None or not daily or len(traded) > args.max_markets_per_wallet:
                continue  # trades elsewhere too (its payout can't be pinned to one market) or earned nothing
            cid = next(iter(local[w]))
            if traded != {cid}:
                continue
            rows.append(
                {
                    "wallet": w,
                    "condition_id": cid,
                    "reward_per_day": sum(daily.values()) / DAYS,
                    "days_paid": len(daily),
                    "fill_sizes": local[w][cid],
                }
            )
        print(f"{len(rows)} wallets traded in exactly one reward market and were paid rewards", flush=True)

        books = await fetch_books(pm, [markets[r["condition_id"]].yes_asset for r in rows])
        for r in rows:
            m = markets[r["condition_id"]]
            book = books.get(m.yes_asset)
            c = evaluate(m, book, settings, Decimal(36)) if book is not None else None
            r.update(
                question=m.question,
                pool=float(m.daily_rate),
                min_size=float(m.reward_min_size),
                realized_share=r["reward_per_day"] / float(m.daily_rate),
                predicted_share=c.share if c is not None and c.mid is not None else None,
            )

    OUT.mkdir(exist_ok=True)
    path = OUT / f"real_share_{now:%Y%m%dT%H%M}.json"
    path.write_text(json.dumps(rows, indent=1, default=str))
    print(
        f"\n{'market':46} {'pool':>5} {'paid/day':>8} {'real share':>10} {'model share':>11} {'fill size':>9}"
    )
    for r in sorted(rows, key=lambda r: -r["reward_per_day"]):
        ps = r["predicted_share"]
        print(
            f"{r['question'][:46]:46} {r['pool']:5.0f} {r['reward_per_day']:8.2f} {r['realized_share']:10.1%}"
            f" {(f'{ps:.1%}' if ps is not None else '-'):>11} {statistics.median(r['fill_sizes']):9.1f}"
        )
    both = [r for r in rows if r["predicted_share"]]
    if both:
        ratios = [r["realized_share"] / r["predicted_share"] for r in both]
        print(
            f"\nreal / model share over {len(both)} makers: median {statistics.median(ratios):.2f}, "
            f"quartiles {statistics.quantiles(ratios, n=4)[0]:.2f}-{statistics.quantiles(ratios, n=4)[2]:.2f}"
            if len(both) >= 4
            else f"\nreal / model share: {[round(x, 2) for x in ratios]}"
        )
    print(f"saved {path}")


if __name__ == "__main__":
    asyncio.run(main())
