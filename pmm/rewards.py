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

from collections.abc import Iterable
from decimal import Decimal

from pmm.models import ONE, Book, MarketInfo, Order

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


def competitor_scores(
    book: Book, market: MarketInfo, mid: Decimal, mine: Iterable[Order] = ()
) -> tuple[float, float]:
    """Upper-bound estimate of everyone else's (Q_one, Q_two) from the YES book.

    Levels aggregate orders, so a level smaller than the min size cannot hold a scoring
    order and is skipped, and a larger level is counted in full. Our own resting orders
    are subtracted first.
    """
    own_bids: dict[Decimal, Decimal] = {}
    own_asks: dict[Decimal, Decimal] = {}
    for order in mine:
        book_side, yes_price = _as_yes_terms(order.side, order.asset_id == market.yes_asset, order.price)
        target = own_bids if book_side == "bid" else own_asks
        target[yes_price] = target.get(yes_price, Decimal(0)) + order.size

    v = float(market.reward_max_spread)
    q_one = q_two = 0.0
    for level in book.bids:
        size = level.size - own_bids.get(level.price, Decimal(0))
        if size >= market.reward_min_size:
            q_one += order_score(v, float(mid - level.price), float(size))
    for level in book.asks:
        size = level.size - own_asks.get(level.price, Decimal(0))
        if size >= market.reward_min_size:
            q_two += order_score(v, float(level.price - mid), float(size))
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
