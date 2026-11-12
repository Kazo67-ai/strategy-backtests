"""Plain data types shared by the bot. Prices and sizes are Decimals on the tick grid."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Literal

Side = Literal["BUY", "SELL"]
ONE = Decimal(1)
ZERO = Decimal(0)


def floor_tick(price: Decimal, tick: Decimal) -> Decimal:
    return (price / tick).to_integral_value(rounding=ROUND_FLOOR) * tick


def ceil_tick(price: Decimal, tick: Decimal) -> Decimal:
    return (price / tick).to_integral_value(rounding=ROUND_CEILING) * tick


@dataclass(frozen=True)
class Level:
    price: Decimal
    size: Decimal


@dataclass(frozen=True)
class Book:
    """Order book of the YES token. Best price first on both sides.

    Polymarket shows one unified book per market: a BUY NO at 0.40 appears here as
    an ask at 0.60, so the YES book alone describes all resting liquidity.
    """

    bids: tuple[Level, ...]
    asks: tuple[Level, ...]
    tick: Decimal
    min_order_size: Decimal
    last_trade: Decimal | None = None

    @property
    def best_bid(self) -> Decimal | None:
        return self.bids[0].price if self.bids else None

    @property
    def best_ask(self) -> Decimal | None:
        return self.asks[0].price if self.asks else None

    @property
    def mid(self) -> Decimal | None:
        if self.best_bid is None or self.best_ask is None:
            return None
        return (self.best_bid + self.best_ask) / 2


@dataclass(frozen=True)
class MarketInfo:
    """A binary market with an active liquidity-reward program."""

    condition_id: str
    question: str
    yes_asset: str
    no_asset: str
    reward_min_size: Decimal  # shares an order needs to score
    reward_max_spread: Decimal  # price units (0.035 = 3.5 cents) from the adjusted midpoint
    daily_rate: Decimal  # USD paid per day to all scoring makers in this market
    end_date: datetime | None = None
    tick: Decimal = Decimal("0.01")
    min_order_size: Decimal = Decimal(5)
    v2: bool = False  # Polymarket V2 position ids use a different balance endpoint
    market_id: str | None = None
    slug: str | None = None
    one_day_change: Decimal = ZERO
    volume_24h: Decimal = ZERO
    fee_rate: Decimal = ZERO
    rebate_rate: Decimal = ZERO
    holding_rewards: bool = False
    pool_age_hours: float | None = None  # hours since the market was created (None: unknown)
    event_id: str | None = None  # markets of one event (e.g. date variants) share news and books
    snipe: bool = False  # a new pool we may quote before competition arrives
    band_fraction: float | None = None  # per-market quote distance chosen from its trade tape


@dataclass(frozen=True)
class Order:
    """A resting order of ours. ``size`` is what is still open."""

    id: str
    asset_id: str
    side: Side
    price: Decimal
    size: Decimal


@dataclass(frozen=True)
class DesiredOrder:
    asset_id: str
    side: Side
    price: Decimal
    size: Decimal
    purpose: str = ""  # "bid", "ask", "exit"


@dataclass
class Inventory:
    yes: Decimal = ZERO
    no: Decimal = ZERO

    @property
    def net_yes(self) -> Decimal:
        """Directional exposure in YES shares. A YES+NO pair is worth exactly $1."""
        return self.yes - self.no

    @property
    def pairs(self) -> Decimal:
        return min(self.yes, self.no)

    def value(self, mid: Decimal) -> Decimal:
        return self.yes * mid + self.no * (ONE - mid)

    def exposure(self, mid: Decimal) -> Decimal:
        """Dollars lost if the market resolved against our net position."""
        net = self.net_yes
        return net * mid if net >= 0 else -net * (ONE - mid)


@dataclass
class Fill:
    condition_id: str
    asset_id: str
    side: Side
    price: Decimal
    size: Decimal
    mid: Decimal | None
    ts: float = 0.0
    outcome: str = field(default="")
