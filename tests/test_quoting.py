from decimal import Decimal as D

from pmm.models import Inventory, Order
from pmm.quoting import QuoteParams, build_quotes, quote_prices, reconcile
from tests.fakes import NO, YES, book, market

BIG = D(1000)


def by_purpose(orders):
    return {(o.asset_id, o.side): o for o in orders}


def test_flat_inventory_quotes_buy_yes_and_buy_no_inside_the_band():
    m = market()
    orders = by_purpose(build_quotes(m, book(), Inventory(), QuoteParams(band_fraction=0.5), BIG))
    assert set(orders) == {(YES, "BUY"), (NO, "BUY")}
    assert orders[(YES, "BUY")].price == D("0.48")
    assert orders[(NO, "BUY")].price == D("0.48")  # = YES ask at 0.52
    assert all(o.size == 20 for o in orders.values())


def test_quotes_never_cross_the_book():
    m = market(reward_max_spread=D("0.10"))
    tight = book(bids=(("0.50", 100),), asks=(("0.51", 100),))
    mid, bid, ask = quote_prices(m, tight, Inventory(), QuoteParams(band_fraction=0.0))
    assert bid < D("0.51") and ask > D("0.50")


def test_long_yes_sells_yes_and_skews_down():
    m = market()
    params = QuoteParams(band_fraction=0.5, skew_ticks_per_clip=1.0)
    flat = quote_prices(m, book(), Inventory(), params)
    long = quote_prices(m, book(), Inventory(yes=D(20)), params)
    assert long[1] < flat[1] and long[2] < flat[2]
    orders = by_purpose(build_quotes(m, book(), Inventory(yes=D(20)), params, BIG))
    assert orders[(YES, "SELL")].size == 20
    assert (NO, "BUY") not in orders  # the sell already covers the ask side
    assert (YES, "BUY") in orders


def test_inventory_limit_stops_adding_to_the_position():
    m = market()
    params = QuoteParams(max_inventory_usd=D(10))
    orders = by_purpose(build_quotes(m, book(), Inventory(yes=D(40)), params, BIG))
    assert (YES, "BUY") not in orders
    assert (YES, "SELL") in orders


def test_budget_drops_the_exposure_adding_buy_first():
    m = market()
    orders = build_quotes(m, book(), Inventory(yes=D(3)), QuoteParams(), D(12))
    assert [(o.asset_id, o.side) for o in orders] == [(NO, "BUY")]


def test_exit_only_places_only_sells():
    m = market()
    orders = build_quotes(m, book(), Inventory(no=D(12)), QuoteParams(), BIG, exit_only=True)
    assert [(o.asset_id, o.side, o.size) for o in orders] == [(NO, "SELL", D(12))]


def test_dust_inventory_below_min_order_size_is_not_sold():
    orders = by_purpose(build_quotes(market(), book(), Inventory(yes=D(2)), QuoteParams(), BIG))
    assert (YES, "SELL") not in orders


def test_reconcile_keeps_matching_orders_and_replaces_the_rest():
    tick = D("0.01")
    m = market()
    desired = build_quotes(m, book(), Inventory(), QuoteParams(), BIG)
    keep = Order("keep", YES, "BUY", D("0.48"), D(20))
    stale = Order("stale", NO, "BUY", D("0.45"), D(20))
    extra = Order("extra", YES, "SELL", D("0.60"), D(5))
    cancel, place = reconcile(desired, [keep, stale, extra], tick)
    assert sorted(cancel) == ["extra", "stale"]
    assert [(o.asset_id, o.side, o.price) for o in place] == [(NO, "BUY", D("0.48"))]


def test_reconcile_replaces_partially_filled_orders():
    desired = build_quotes(market(), book(), Inventory(), QuoteParams(), BIG)
    partial = Order("p", YES, "BUY", D("0.48"), D(8))
    cancel, place = reconcile(desired, [partial], D("0.01"))
    assert cancel == ["p"]
    assert len(place) == 2


def test_exposure_counts_the_side_that_can_lose():
    assert Inventory(yes=D(10)).exposure(D("0.3")) == D(3)
    assert Inventory(no=D(10)).exposure(D("0.3")) == D(7)
    assert Inventory(yes=D(10), no=D(10)).exposure(D("0.3")) == 0


def test_quotes_never_cross_the_touch_mid_when_the_scoring_mid_is_far():
    """Run I: thin asks pushed the size-adjusted mid to 0.76 over a 0.70 / 0.75 book, so
    the bid went to 0.73 (above the 0.725 touch mid) and was filled 11 s later at a loss."""
    from pmm.quoting import quote_prices

    m = market(reward_max_spread=D("0.045"))
    b = book(bids=(("0.70", 100),), asks=(("0.75", 5), ("0.82", 100)))
    mid, bid, ask = quote_prices(m, b, Inventory(), QuoteParams(band_fraction=0.6))
    assert mid == D("0.76")
    assert bid == D("0.71") and ask >= D("0.79")  # was 0.73: above the touch mid
    plain = quote_prices(m, book(), Inventory(), QuoteParams(band_fraction=0.6))
    assert plain[1:] == (D("0.47"), D("0.53"))  # normal books: unchanged


def test_rounding_never_pushes_a_quote_out_of_the_reward_band():
    """6 h test: at 0.85 of a 4.5c band, a 0.575 mid rounded the bid to 0.53, 4.5c away:
    on the band edge, scoring nothing, in half of the passes of the best market."""
    from pmm.quoting import quote_prices

    m = market(reward_max_spread=D("0.045"))
    b = book(bids=(("0.40", 100),), asks=(("0.75", 100),))  # alone: adjusted mid 0.575
    mid, bid, ask = quote_prices(m, b, Inventory(), QuoteParams(band_fraction=0.85))
    assert mid == D("0.575")
    assert mid - bid < m.reward_max_spread and ask - mid < m.reward_max_spread
    assert (bid, ask) == (D("0.54"), D("0.61"))


def test_pause_exits_join_the_cheapest_other_seller():
    from pmm.quoting import pause_exits

    b = book(bids=(("0.38", 50),), asks=(("0.41", 50),))
    held_no = pause_exits(market(), b, Inventory(no=D(20)))
    assert [(o.asset_id, o.side, o.price, o.size) for o in held_no] == [(NO, "SELL", D("0.62"), D(20))]
    held_yes = pause_exits(market(), b, Inventory(yes=D("7.5")))
    assert [(o.asset_id, o.side, o.price, o.size) for o in held_yes] == [(YES, "SELL", D("0.41"), D("7.5"))]
    assert pause_exits(market(), b, Inventory(yes=D(3))) == []  # below the exchange minimum
    assert pause_exits(market(), book(bids=(), asks=(("0.41", 50),)), Inventory(no=D(20))) == []


def test_a_partly_filled_order_below_the_reward_size_is_replaced():
    """18.5 of 20 shares left is within the size tolerance but no longer scores."""
    from decimal import Decimal as D

    from pmm.models import DesiredOrder, Order
    from pmm.quoting import reconcile

    want = [DesiredOrder("1", "BUY", D("0.48"), D(20))]
    partly = [Order("o1", "1", "BUY", D("0.48"), D("18.5"))]
    assert reconcile(want, partly, D("0.01")) == ([], [])  # the old rule kept it
    assert reconcile(want, partly, D("0.01"), min_size=D(20)) == (["o1"], want)
    exit_sell = [DesiredOrder("1", "SELL", D("0.52"), D(7))]  # under the minimum by design
    assert reconcile(
        exit_sell, [Order("o2", "1", "SELL", D("0.52"), D("6.5"))], D("0.01"), min_size=D(20)
    ) == ([], [])
