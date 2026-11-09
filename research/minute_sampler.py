"""Sample candidate reward markets once a minute, as Polymarket does, for a day.

The bot judges a market from one look at its book (every 10 minutes when picking,
every 10 s while quoting). Polymarket pays on the whole day: once a minute, at a
random moment, each maker's score is divided by everyone's, and the day's shares are
averaged. This records, every minute, every candidate's book and what a 20-share bot
quoting at the configured band (or near the edge when alone) would score there, so
``minute_report.py`` can say what the bot's markets really paid over the day and how
far a single look overstates it. It also stores Polymarket's own
``market_competitiveness`` per market, refreshed with the candidate list every hour.

    python research/minute_sampler.py --hours 24 [--markets 80] [--db research/data/minute.sqlite]

No orders, no money: public books only.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import logging
import random
import sqlite3
import sys
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from polymarket import AsyncPublicClient  # noqa: E402

from pmm.config import load_settings  # noqa: E402
from pmm.exchange import fetch_books  # noqa: E402
from pmm.models import Inventory, MarketInfo  # noqa: E402
from pmm.quoting import build_quotes  # noqa: E402
from pmm.rewards import adjusted_mid, competitor_scores, side_scores  # noqa: E402
from pmm.selector import no_price, scan  # noqa: E402

log = logging.getLogger("minute_sampler")
SCHEMA = """
CREATE TABLE IF NOT EXISTS markets (condition_id TEXT PRIMARY KEY, question TEXT, pool REAL, min_size REAL,
    max_spread REAL, first_seen REAL);
CREATE TABLE IF NOT EXISTS listings (ts REAL, condition_id TEXT, pool REAL, competitiveness REAL,
    scan_est_daily REAL, scan_share REAL, eligible INTEGER);
CREATE TABLE IF NOT EXISTS samples (ts REAL, condition_id TEXT, mid REAL, best_bid REAL, best_ask REAL,
    others_q1 REAL, others_q2 REAL, band_q1 REAL, band_q2 REAL, edge_q1 REAL, edge_q2 REAL, no_price INTEGER);
CREATE INDEX IF NOT EXISTS samples_cid ON samples (condition_id, ts);
"""


def hypothetical_scores(market: MarketInfo, book, params) -> tuple[float, float]:
    """(Q_one, Q_two) of a 20-share bot quoting both sides with ``params`` on this book."""
    m = dataclasses.replace(market, tick=book.tick, min_order_size=book.min_order_size)
    quotes = build_quotes(m, book, Inventory(), params, buy_budget=Decimal(10**6))
    mid = adjusted_mid(book, m.reward_min_size)
    if mid is None:
        return 0.0, 0.0
    return side_scores(((o.asset_id, o.side, o.price, o.size) for o in quotes), m, mid)


async def refresh(client, settings, db, tracked: dict[str, MarketInfo], limit: int) -> None:
    """Hourly: the scan's current candidates (as the bot sees them) join the tracked set."""
    now = time.time()
    _, evaluated = await scan(client, settings, settings.capital.paper_cash)
    priced = [c for c in evaluated if c.mid is not None]
    eligible = sorted((c for c in priced if not c.reasons), key=lambda c: -c.expected_daily)
    comp = {}
    async for rm in client.list_reward_markets(
        order_by="rate_per_day", sort_direction="DESC", page_size=500
    ).iter_items():
        comp[str(rm.condition_id)] = float(rm.market_competitiveness or 0)
        if len(comp) >= settings.selection.scan_limit:
            break
    for c in eligible[:limit]:
        m = c.market
        if m.condition_id not in tracked:
            tracked[m.condition_id] = m
            db.execute(
                "INSERT OR IGNORE INTO markets VALUES (?,?,?,?,?,?)",
                (
                    m.condition_id,
                    m.question,
                    float(m.daily_rate),
                    float(m.reward_min_size),
                    float(m.reward_max_spread),
                    now,
                ),
            )
    for c in priced:
        if c.market.condition_id in tracked:
            db.execute(
                "INSERT INTO listings VALUES (?,?,?,?,?,?,?)",
                (
                    now,
                    c.market.condition_id,
                    float(c.market.daily_rate),
                    comp.get(c.market.condition_id),
                    c.expected_daily,
                    c.share,
                    int(not c.reasons),
                ),
            )
    db.commit()
    log.info("tracking %d markets (%d eligible now)", len(tracked), len(eligible))


async def sample(client, settings, db, tracked: dict[str, MarketInfo]) -> None:
    band = settings.quoting.params()
    edge = dataclasses.replace(band, band_fraction=settings.quoting.alone_band_fraction or band.band_fraction)
    books = await fetch_books(client, [m.yes_asset for m in tracked.values()])
    ts = time.time()
    rows = []
    for cid, m in tracked.items():
        book = books.get(m.yes_asset)
        if book is None:
            continue
        m2 = dataclasses.replace(m, tick=book.tick, min_order_size=book.min_order_size)
        mid = adjusted_mid(book, m2.reward_min_size)
        if mid is None:
            continue
        o1, o2 = competitor_scores(book, m2, mid)
        b1, b2 = hypothetical_scores(m2, book, band)
        e1, e2 = hypothetical_scores(m2, book, edge)
        rows.append(
            (
                ts,
                cid,
                float(mid),
                float(book.best_bid) if book.best_bid is not None else None,
                float(book.best_ask) if book.best_ask is not None else None,
                o1,
                o2,
                b1,
                b2,
                e1,
                e2,
                int(no_price(book, settings.risk.max_touch_spread)),
            )
        )
    db.executemany("INSERT INTO samples VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    db.commit()


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=24)
    ap.add_argument("--markets", type=int, default=80, help="new candidates added per hourly refresh")
    ap.add_argument("--config", default="config.small.toml")
    ap.add_argument("--db", default="research/data/minute.sqlite")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = load_settings(Path(args.config), env_file=None)
    settings.selection.measure_limit = 0  # no trade replays: only the book estimate matters here
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(args.db)
    db.executescript(SCHEMA)
    tracked: dict[str, MarketInfo] = {}
    end = time.time() + args.hours * 3600
    next_refresh = 0.0
    async with AsyncPublicClient() as client:
        while time.time() < end:
            minute = time.time() // 60 * 60
            try:
                if time.time() >= next_refresh:
                    await refresh(client, settings, db, tracked, args.markets)
                    next_refresh = time.time() + 3600
                # one sample per minute at a random second, like Polymarket's sampler
                await asyncio.sleep(max(0.0, minute + 60 + random.uniform(0, 50) - time.time()))
                await sample(client, settings, db, tracked)
            except Exception as error:  # a dropped connection: try again next minute
                log.warning("pass failed: %s", error)
                await asyncio.sleep(5)
    log.info("done at %s", datetime.now(UTC).isoformat())


if __name__ == "__main__":
    asyncio.run(main())
