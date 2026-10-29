"""Fill model shared by paper trading and the backtest: real trade prints decide fills.

A resting order is filled when a real taker trade prints AT or THROUGH its price:

* our YES bid at p (BUY YES at p, or SELL NO at 1 - p) is reached by a print where the
  taker sold YES-equivalent (SELL YES, or BUY NO) at a YES price <= p;
* our YES ask at a (SELL YES at a, or BUY NO at 1 - a) is reached by a print where the
  taker bought YES-equivalent (BUY YES, or SELL NO) at a YES price >= a.

The fill is min(what is left of our order, the print's size). Queue position is
unknown: a print *through* our price would certainly have reached us first (price
priority), while a print exactly *at* our price assumes we were first in the queue,
which is optimistic. Prints from before an order was placed or after it was
cancelled never fill it. Market impact is ignored: the print happens either way.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

BookSide = Literal["bid", "ask"]


@dataclass(frozen=True)
class Print:
    ts: float
    yes_price: float
    direction: int  # +1: taker bought YES-equivalent; -1: taker sold YES-equivalent
    size: float


def print_from_trade(
    *, asset_id: str, side: str, price: float, size: float, ts: float, yes_asset: str
) -> Print:
    """Convert a taker trade on either outcome into YES terms."""
    is_yes = asset_id == yes_asset
    yes_price = price if is_yes else 1 - price
    direction = 1 if (side == "BUY") == is_yes else -1
    return Print(ts=ts, yes_price=round(yes_price, 6), direction=direction, size=size)


def yes_terms(asset_id: str, side: str, price: Decimal, yes_asset: str) -> tuple[BookSide, Decimal]:
    """Where an order of ours sits in the YES book: BUY NO @ q is an ask @ 1 - q."""
    is_yes = asset_id == yes_asset
    book_side: BookSide = "bid" if (side == "BUY") == is_yes else "ask"
    return book_side, price if is_yes else 1 - price


def reaches(p: Print, book_side: BookSide, yes_price: float) -> bool:
    """Whether a print would have traded against our order resting at ``yes_price``."""
    if book_side == "bid":
        return p.direction < 0 and p.yes_price <= yes_price + 1e-9
    return p.direction > 0 and p.yes_price >= yes_price - 1e-9
