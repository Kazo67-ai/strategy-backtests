"""Offline stand-ins for the Polymarket SDK objects the bot touches."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from types import SimpleNamespace

from pmm.models import Book, Level, MarketInfo

YES = "111"
NO = "222"
CID = "0x" + "ab" * 32


def market(**overrides) -> MarketInfo:
    values = dict(
        condition_id=CID,
        question="Will the test pass?",
        yes_asset=YES,
        no_asset=NO,
        reward_min_size=D(20),
        reward_max_spread=D("0.04"),
        daily_rate=D(10),
        end_date=datetime(2030, 1, 1, tzinfo=UTC),
        tick=D("0.01"),
        min_order_size=D(5),
    )
    values.update(overrides)
    return MarketInfo(**values)


def book(bids=((D("0.49"), D(100)),), asks=((D("0.51"), D(100)),), tick=D("0.01")) -> Book:
    return Book(
        bids=tuple(Level(D(p), D(s)) for p, s in bids),
        asks=tuple(Level(D(p), D(s)) for p, s in asks),
        tick=D(tick),
        min_order_size=D(5),
    )


class AsyncItems:
    def __init__(self, items):
        self.items = list(items)

    async def _gen(self):
        for item in self.items:
            yield item

    def iter_items(self):
        return self._gen()


def sdk_book(asset_id: str, b: Book) -> SimpleNamespace:
    """Shape of polymarket.models.clob.OrderBook (bids ascending, asks descending)."""
    return SimpleNamespace(
        asset_id=asset_id,
        bids=[SimpleNamespace(price=l.price, size=l.size) for l in reversed(b.bids)],
        asks=[SimpleNamespace(price=l.price, size=l.size) for l in reversed(b.asks)],
        tick_size=b.tick,
        min_order_size=b.min_order_size,
        last_trade_price=b.last_trade,
    )


def reward_market(
    condition_id=CID,
    question="Will the test pass?",
    rate=10,
    min_size=20,
    max_spread=4.0,
    yes_price="0.50",
    one_day_change="0.01",
    end_days=60,
    yes=YES,
    no=NO,
) -> SimpleNamespace:
    now = datetime.now(UTC)
    return SimpleNamespace(
        condition_id=condition_id,
        market_id="42",
        market_slug="test-market",
        question=question,
        rewards_config=(
            SimpleNamespace(start_date=now - timedelta(days=1), end_date=None, rate_per_day=D(rate)),
        ),
        rewards_max_spread=max_spread,
        rewards_min_size=D(min_size),
        tokens=(
            SimpleNamespace(asset_id=yes, outcome="Yes", price=D(yes_price)),
            SimpleNamespace(asset_id=no, outcome="No", price=1 - D(yes_price)),
        ),
        one_day_price_change=D(one_day_change),
        volume_24hr=D(1000),
        end_date=now + timedelta(days=end_days),
    )


class FakeClient:
    """Enough of AsyncPublicClient for the selector, paper exchange and bot."""

    def __init__(self, books: dict[str, Book], reward_markets=()):
        self.books = books
        self.reward_markets = list(reward_markets)
        self.closed = False

    async def get_order_books(self, *, asset_ids):
        return tuple(sdk_book(a, self.books[a]) for a in asset_ids if a in self.books)

    def list_reward_markets(self, **kwargs):
        if kwargs.get("tag_slugs"):
            return AsyncItems(getattr(self, "tagged", []))
        return AsyncItems(self.reward_markets)

    async def get_market(self, *, id):
        raise LookupError("offline")

    async def close(self):
        self.closed = True
