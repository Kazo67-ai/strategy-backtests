"""Polymarket liquidity-reward scoring (docs.polymarket.com, "Liquidity Rewards").

Every minute Polymarket samples the book and scores each maker's resting orders:

    S(v, s) = ((v - s) / v) ** 2 * size      v = max spread, s = distance from adjusted mid

Orders are summed per side. Q_one is liquidity that is long YES (YES bids, NO asks),
Q_two is liquidity that is short YES (YES asks, NO bids). A maker's sample score is

    Q_min = max(min(Q_one, Q_two), max(Q_one, Q_two) / c)   if 0.10 <= mid <= 0.90
    Q_min = min(Q_one, Q_two)                               otherwise (two-sided only)

with c = 3. Each sample is normalised on its own (our Q_min / everyone's Q_min), the
per-sample shares are summed over the epoch (one UTC day, up to 1,440 samples taken
once a minute at a random offset) and normalised again, then multiplied by the
market's own daily rate (``rate_per_day`` belongs to one condition id, not the event).
So a maker who is alone in the band gets the whole pool for every minute they are
alone. Only orders of at least the market's min size score. Payouts under $1 are not
paid; rewards are paid daily at midnight UTC.

The docs do not define the "size-cutoff-adjusted midpoint" beyond its name, and the
docs' worked example for Q_two disagrees with its own equation; the equation is used.

Everything here is an estimate built from the public book. Use the account's
``get_orders_scoring`` and the daily earnings endpoints to check it against reality.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable
from decimal import Decimal

from pmm.models import ONE, Book, Level, MarketInfo, Order

SCALING_C = 3.0
SINGLE_SIDED_LOW = 0.10
SINGLE_SIDED_HIGH = 0.90


def max_spread_to_price(value: float | Decimal | None) -> Decimal:
    """The rewards API reports max spread in cents (3.5); some endpoints use dollars (0.035)."""
    if value is None:
        return Decimal(0)
    v = Decimal(str(value))
    return v / 100 if v >= Decimal("0.5") else v


def order_score(max_spread: float, distance: float, size: float) -> float:
    if max_spread <= 0 or distance < 0 or distance > max_spread:
        return 0.0
    return ((max_spread - distance) / max_spread) ** 2 * size


def q_min(q_one: float, q_two: float, mid: float, c: float = SCALING_C) -> float:
    if SINGLE_SIDED_LOW <= mid <= SINGLE_SIDED_HIGH:
        return max(min(q_one, q_two), max(q_one, q_two) / c)
    return min(q_one, q_two)


DISPLAY_SPREAD = Decimal("0.10")


def touch_mid(book: Book | None) -> Decimal | None:
    """Polymarket's displayed price while it is the touch midpoint (spread at most 10c), else None.

    Above 10c Polymarket shows the last trade, but the book's ``last_trade_price`` is the
    market's last trade on either token: on 2026-11-08 22:21 the YES book of "Japan Q3 GDP
    0.8-1.6%" reported 0.760, a NO trade, while YES stood near 0.21. Read as YES, it valued
    15 NO bought at 0.768 at 0.24 and halted five runs on the daily loss limit.
    """
    if book is not None and book.best_bid is not None and book.best_ask is not None:
        if book.best_ask - book.best_bid <= DISPLAY_SPREAD:
            return (book.best_bid + book.best_ask) / 2
    return None


def adjusted_mid(book: Book, min_size: Decimal) -> Decimal | None:
    """Midpoint after skipping dust: walk each side until ``min_size`` shares are covered.

    Polymarket scores against a "size-cutoff-adjusted midpoint" so tiny orders cannot
    move the reference price. This reproduces the idea; the exact server rule may differ.
    """

    def cutoff_price(levels: tuple) -> Decimal | None:
        total = Decimal(0)
        for level in levels:
            total += level.size
            if total >= min_size:
                return level.price
        return levels[-1].price if levels else None

    bid = cutoff_price(book.bids)
    ask = cutoff_price(book.asks)
    if bid is None or ask is None:
        return book.mid
    return (bid + ask) / 2


def _as_yes_terms(order_side: str, is_yes: bool, price: Decimal) -> tuple[str, Decimal]:
    """Translate an order into the YES book: BUY NO @ p is an ask @ 1-p, SELL NO a bid."""
    if is_yes:
        return ("bid" if order_side == "BUY" else "ask"), price
    return ("ask" if order_side == "BUY" else "bid"), ONE - price


def side_scores(
    orders: Iterable[tuple[str, str, Decimal, Decimal]],
    market: MarketInfo,
    mid: Decimal,
) -> tuple[float, float]:
    """(Q_one, Q_two) for orders given as (asset_id, side, price, size)."""
    v = float(market.reward_max_spread)
    q_one = q_two = 0.0
    for asset_id, side, price, size in orders:
        if size < market.reward_min_size:
            continue
        book_side, yes_price = _as_yes_terms(side, asset_id == market.yes_asset, price)
        if book_side == "bid":
            q_one += order_score(v, float(mid - yes_price), float(size))
        else:
            q_two += order_score(v, float(yes_price - mid), float(size))
    return q_one, q_two


def _own_sizes(
    market: MarketInfo, orders: Iterable[Order]
) -> tuple[dict[Decimal, Decimal], dict[Decimal, Decimal]]:
    """Our orders in YES-book terms: (bid sizes by price, ask sizes by price)."""
    bids: dict[Decimal, Decimal] = {}
    asks: dict[Decimal, Decimal] = {}
    for order in orders:
        if order.asset_id not in (market.yes_asset, market.no_asset):
            continue
        book_side, yes_price = _as_yes_terms(order.side, order.asset_id == market.yes_asset, order.price)
        target = bids if book_side == "bid" else asks
        target[yes_price] = target.get(yes_price, Decimal(0)) + order.size
    return bids, asks


def strip_orders(book: Book, market: MarketInfo, orders: Iterable[Order]) -> Book:
    """The book without our own resting orders: what everyone else is quoting.

    Live books contain our orders. Where we are the only maker they are the top of book,
    so a mid taken from the raw book follows our own quotes: a one-tick inventory skew
    would move the mid a tick, the next pass would skew from there, and the quotes would
    walk away from fair value pass after pass.
    """
    bids, asks = _own_sizes(market, orders)
    if not bids and not asks:
        return book

    def strip(levels: tuple[Level, ...], own: dict[Decimal, Decimal]) -> tuple[Level, ...]:
        kept = []
        for level in levels:
            size = level.size - own.get(level.price, Decimal(0))
            if size > 0:
                kept.append(Level(level.price, size))
        return tuple(kept)

    return dataclasses.replace(book, bids=strip(book.bids, bids), asks=strip(book.asks, asks))


def overlay_orders(book: Book, market: MarketInfo, orders: Iterable[Order]) -> Book:
    """The book with our orders added, as a live book would show them (paper trading)."""
    bids, asks = _own_sizes(market, orders)
    if not bids and not asks:
        return book

    def add(levels: tuple[Level, ...], own: dict[Decimal, Decimal], descending: bool) -> tuple[Level, ...]:
        sizes = {level.price: level.size for level in levels}
        for price, size in own.items():
            sizes[price] = sizes.get(price, Decimal(0)) + size
        return tuple(Level(p, q) for p, q in sorted(sizes.items(), reverse=descending))

    return dataclasses.replace(book, bids=add(book.bids, bids, True), asks=add(book.asks, asks, False))


def scoring_mid(book: Book, market: MarketInfo, ours: Iterable, fallback: Decimal) -> Decimal:
    """The size-adjusted midpoint Polymarket scores against, with our own orders in the book.

    Polymarket walks the whole book, ours included, until the minimum size is covered on
    each side (Polymarket US's CFTC rule filing §6.C spells out the walk). In a thin,
    lopsided book our orders are those levels: 2026-11-10, others 0.31 / 0.37 (1 share)
    / 0.94: our 0.33 / 0.71 put the midpoint at 0.52, both quotes 19c from it, so they
    scored nothing while the others-only midpoint (0.65) said half the pool.
    """
    mid = adjusted_mid(overlay_orders(book, market, ours), market.reward_min_size)
    return fallback if mid is None else mid


def competitor_scores(
    book: Book, market: MarketInfo, mid: Decimal, mine: Iterable[Order] = ()
) -> tuple[float, float]:
    """Upper-bound estimate of everyone else's (Q_one, Q_two) from the YES book.

    Levels aggregate orders, so a level smaller than the min size cannot hold a scoring
    order and is skipped, and a larger level is counted in full. ``mine`` are orders
    still in ``book`` that must be subtracted first; pass nothing for a stripped book.
    """
    others = strip_orders(book, market, mine)
    v = float(market.reward_max_spread)
    q_one = q_two = 0.0
    for level in others.bids:
        if level.size >= market.reward_min_size:
            q_one += order_score(v, float(mid - level.price), float(level.size))
    for level in others.asks:
        if level.size >= market.reward_min_size:
            q_two += order_score(v, float(level.price - mid), float(level.size))
    return q_one, q_two


# A pool nobody contests right now rarely stays that way for a whole UTC day: the
# uncontested $200/day pools seen on 2026-10-29 had all started the day before. Cap the
# planning share so an empty band reads as "half the pool", not "all of it".
MAX_PLANNING_SHARE = 0.5


def estimated_share(
    my_q: tuple[float, float],
    others_q: tuple[float, float],
    mid: float,
    max_share: float = MAX_PLANNING_SHARE,
) -> float:
    """Our expected fraction of the pool if the book stayed as it is all day, capped.

    Other makers' Q_min is approximated by the average of the two sides, which is right
    for symmetric two-sided makers and overstates one-sided ones (a conservative bias).
    """
    mine = q_min(my_q[0], my_q[1], mid)
    if mine <= 0:
        return 0.0
    others = (others_q[0] + others_q[1]) / 2
    return min(mine / (mine + others), max_share)


def expected_daily_reward(share: float, market: MarketInfo) -> float:
    return share * float(market.daily_rate)
