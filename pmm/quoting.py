"""Turn a book, a reward band and our inventory into the orders we want resting.

Polymarket lets you quote both sides with cash only: a YES bid is BUY YES, a YES ask
is BUY NO at (1 - ask). If both fill you hold a YES+NO pair that is worth exactly $1,
so the spread is locked in (the "both sides" trade from the video). When we already
hold shares, the ask side sells YES (or the bid side sells NO) instead of buying the
opposite outcome, which frees cash without needing a merge.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from pmm.models import ONE, Book, DesiredOrder, Inventory, MarketInfo, Order, ceil_tick, floor_tick
from pmm.rewards import adjusted_mid

CENT = Decimal("0.01")


@dataclass(frozen=True)
class QuoteParams:
    band_fraction: float = 0.5  # 0 = quote at the mid, 1 = at the edge of the reward band
    min_ticks_from_mid: int = 1
    size_multiplier: Decimal = Decimal(1)  # order size = reward min size x this
    skew_ticks_per_clip: float = 1.0  # shift per order-size of net inventory
    max_skew_ticks: int = 3
    max_inventory_usd: Decimal = Decimal(30)  # stop adding to a side beyond this exposure


def quote_size(market: MarketInfo, params: QuoteParams) -> Decimal:
    size = max(market.reward_min_size * params.size_multiplier, market.min_order_size)
    return size.to_integral_value(rounding=ROUND_CEILING)


def _shares(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_FLOOR)


def quote_prices(
    market: MarketInfo, book: Book, inventory: Inventory, params: QuoteParams
) -> tuple[Decimal, Decimal, Decimal] | None:
    """(mid, bid, ask) in YES terms, skewed against inventory and never crossing the book."""
    if book.best_bid is None or book.best_ask is None:
        return None
    mid = adjusted_mid(book, market.reward_min_size)
    if mid is None:
        return None
    tick = book.tick
    size = quote_size(market, params)
    distance = max(
        market.reward_max_spread * Decimal(str(params.band_fraction)),
        tick * params.min_ticks_from_mid,
    )
    skew_ticks = round(float(inventory.net_yes / size) * params.skew_ticks_per_clip)
    skew_ticks = max(-params.max_skew_ticks, min(params.max_skew_ticks, skew_ticks))
    center = mid - tick * skew_ticks

    bid = floor_tick(center - distance, tick)
    ask = ceil_tick(center + distance, tick)
    # Rounding away from the mid can land on the band edge, where an order scores nothing:
    # at 0.85 of a 4.5c band, a 0.575 mid gave a 0.53 bid, 4.5c out (the 6 h test lost half
    # its passes in the best markets that way). Keep both quotes strictly inside the band.
    band = market.reward_max_spread
    bid = max(bid, floor_tick(mid - band, tick) + tick)
    ask = min(ask, ceil_tick(mid + band, tick) - tick)
    bid = min(bid, book.best_ask - tick)
    ask = max(ask, book.best_bid + tick)
    # The scoring mid skips thin levels, so it can sit far from the touch (0.76 against a
    # 0.70 / 0.75 book in run I). Never bid above or offer below the touch mid itself:
    # that made us the best price by several ticks and the first one hit.
    touch = (book.best_bid + book.best_ask) / 2
    bid = min(bid, floor_tick(touch - tick * params.min_ticks_from_mid, tick))
    ask = max(ask, ceil_tick(touch + tick * params.min_ticks_from_mid, tick))
    bid = max(bid, tick)
    ask = min(ask, ONE - tick)
    if bid >= ask:
        return None
    return mid, bid.quantize(tick), ask.quantize(tick)


def build_quotes(
    market: MarketInfo,
    book: Book,
    inventory: Inventory,
    params: QuoteParams,
    buy_budget: Decimal,
    exit_only: bool = False,
) -> list[DesiredOrder]:
    """Orders to keep resting for one market.

    ``buy_budget`` is the cash this market may lock in BUY orders. ``exit_only`` quotes
    only the sells that reduce inventory (used when leaving a market).
    """
    prices = quote_prices(market, book, inventory, params)
    if prices is None:
        return []
    mid, bid, ask = prices
    size = quote_size(market, params)
    net = inventory.net_yes
    long_full = net > 0 and inventory.exposure(mid) >= params.max_inventory_usd
    short_full = net < 0 and inventory.exposure(mid) >= params.max_inventory_usd

    orders: list[DesiredOrder] = []
    buys: list[DesiredOrder] = []
    # Held shares are offered at the others' best price when that sits inside the reward band
    # and inside our quotes: they sell sooner and score more than at our normal, wider quote.
    band = market.reward_max_spread
    exit_bid, exit_ask = bid, ask
    if book.best_bid is not None and bid < book.best_bid < ask and mid - book.best_bid < band:
        exit_bid = book.best_bid
    if book.best_ask is not None and bid < book.best_ask < ask and book.best_ask - mid < band:
        exit_ask = book.best_ask

    # Bid side (gets longer YES): sell NO we hold, otherwise buy YES.
    sold = Decimal(0)
    if inventory.no >= market.min_order_size:
        sold = _shares(min(inventory.no, size))
        orders.append(DesiredOrder(market.no_asset, "SELL", ONE - exit_bid, sold, "exit"))
    if sold < size and not long_full and not exit_only:
        buys.append(DesiredOrder(market.yes_asset, "BUY", bid, size, "bid"))

    # Ask side (gets shorter YES): sell YES we hold, otherwise buy NO.
    sold = Decimal(0)
    if inventory.yes >= market.min_order_size:
        sold = _shares(min(inventory.yes, size))
        orders.append(DesiredOrder(market.yes_asset, "SELL", exit_ask, sold, "exit"))
    if sold < size and not short_full and not exit_only:
        buys.append(DesiredOrder(market.no_asset, "BUY", ONE - ask, size, "ask"))

    orders.extend(_fit_budget(buys, buy_budget, net, market))
    return orders


def pause_exits(market: MarketInfo, book: Book, inventory: Inventory) -> list[DesiredOrder]:
    """Sells that keep working held shares while quoting is paused.

    Each joins the cheapest other seller of that token, never below it, so a price jump
    can't make us sell cheaper than the market already offers. Without these, run
    small30mid (2026-11-05) held 20 NO for 40+ minutes with no order up: a flickering book
    kept it paused, and the shares it could not sell left no cash for another market.
    """
    orders: list[DesiredOrder] = []
    if inventory.yes >= market.min_order_size and book.best_ask is not None and book.best_ask < ONE:
        orders.append(DesiredOrder(market.yes_asset, "SELL", book.best_ask, _shares(inventory.yes), "exit"))
    # The cheapest NO seller mirrors the best YES buyer: selling NO at p == buying YES at 1 - p.
    if inventory.no >= market.min_order_size and book.best_bid is not None and book.best_bid > 0:
        orders.append(
            DesiredOrder(market.no_asset, "SELL", ONE - book.best_bid, _shares(inventory.no), "exit")
        )
    return orders


def _fit_budget(
    buys: list[DesiredOrder], budget: Decimal, net: Decimal, market: MarketInfo
) -> list[DesiredOrder]:
    """Drop buys until they fit the budget, first the one that adds to our exposure."""

    def adds_exposure(order: DesiredOrder) -> bool:
        if net > 0:
            return order.asset_id == market.yes_asset
        if net < 0:
            return order.asset_id == market.no_asset
        return False

    kept = list(buys)
    while kept and sum(o.price * o.size for o in kept) > budget:
        kept.sort(key=lambda o: (adds_exposure(o), o.price * o.size))
        kept.pop()
    return kept


def reconcile(
    desired: list[DesiredOrder],
    open_orders: list[Order],
    tick: Decimal,
    requote_ticks: int = 1,
    size_tolerance: Decimal = Decimal("0.1"),
    min_size: Decimal = Decimal(0),
) -> tuple[list[str], list[DesiredOrder]]:
    """(order ids to cancel, orders to place) to turn ``open_orders`` into ``desired``.

    An open order is kept when it is on the same asset and side, less than
    ``requote_ticks`` ticks from the wanted price and within ``size_tolerance`` of the
    wanted size. Keeping orders avoids needless cancel/replace churn. An order partly
    filled below ``min_size`` (the reward minimum) is replaced: it no longer scores, which
    cut the market's reward to a third (one-sided) until the price moved a tick.
    """
    remaining = list(open_orders)
    to_place: list[DesiredOrder] = []
    for want in desired:
        match = next(
            (
                o
                for o in remaining
                if o.asset_id == want.asset_id
                and o.side == want.side
                and abs(o.price - want.price) < tick * requote_ticks
                and abs(o.size - want.size) <= want.size * size_tolerance
                and (o.size >= min_size or want.size < min_size)
            ),
            None,
        )
        if match is None:
            to_place.append(want)
        else:
            remaining.remove(match)
    return [o.id for o in remaining], to_place
