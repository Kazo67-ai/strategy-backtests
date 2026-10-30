"""Trade-print fill model and its use in the paper exchange."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal as D
from types import SimpleNamespace

from pmm.exchange import PaperExchange
from pmm.fills import Print, print_from_trade, reaches, yes_terms
from pmm.models import DesiredOrder
from tests.fakes import NO, YES, FakeClient, book, market


def test_trades_are_converted_to_yes_terms():
    assert print_from_trade(asset_id=YES, side="BUY", price=0.6, size=5, ts=0, yes_asset=YES).direction == 1
    p = print_from_trade(asset_id=NO, side="BUY", price=0.55, size=5, ts=0, yes_asset=YES)
    assert (p.direction, p.yes_price) == (-1, 0.45)  # buying NO = selling YES
    assert print_from_trade(asset_id=YES, side="SELL", price=0.4, size=5, ts=0, yes_asset=YES).direction == -1
    p = print_from_trade(asset_id=NO, side="SELL", price=0.3, size=5, ts=0, yes_asset=YES)
    assert (p.direction, p.yes_price) == (1, 0.7)


def test_prints_reach_orders_at_or_through_their_price():
    sell = Print(ts=0, yes_price=0.48, direction=-1, size=1)
    assert reaches(sell, "bid", 0.48)
    assert reaches(Print(0, 0.40, -1, 1), "bid", 0.48)
    assert not reaches(Print(0, 0.49, -1, 1), "bid", 0.48)
    assert not reaches(Print(0, 0.40, 1, 1), "bid", 0.48)  # a buyer never hits a bid
    assert reaches(Print(0, 0.53, 1, 1), "ask", 0.52)
    assert not reaches(Print(0, 0.51, 1, 1), "ask", 0.52)
    assert yes_terms(NO, "BUY", D("0.48"), YES) == ("ask", D("0.52"))
    assert yes_terms(NO, "SELL", D("0.48"), YES) == ("bid", D("0.52"))


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class TradeClient(FakeClient):
    """FakeClient plus a scripted data-api trade feed."""

    def __init__(self):
        super().__init__({YES: book()})
        self.trades = []

    def list_trades(self, **_):
        items = list(reversed(self.trades))

        class Page:
            async def first_page(self_inner):
                return SimpleNamespace(items=items)

        return Page()

    def add(self, asset, side, price, size, ts):
        self.trades.append(
            SimpleNamespace(
                asset_id=asset,
                side=side,
                price=D(price),
                size=D(size),
                timestamp=datetime.fromtimestamp(ts, UTC),
                transaction_hash=f"0x{len(self.trades):064x}",
            )
        )


def run(coro):
    return asyncio.run(coro)


def setup():
    clock = Clock()
    client = TradeClient()
    ex = PaperExchange(client, D(110), clock=clock)
    ex.register(market())
    run(ex.books([YES]))
    return clock, client, ex


def test_paper_fills_partially_from_real_prints():
    clock, client, ex = setup()
    run(ex.place(DesiredOrder(YES, "BUY", D("0.48"), D(20))))
    run(ex.place(DesiredOrder(NO, "BUY", D("0.48"), D(20))))  # YES ask at 0.52
    clock.t += 30
    client.add(YES, "SELL", "0.47", "5", clock.t - 10)  # sold through our bid
    client.add(NO, "BUY", "0.55", "30", clock.t - 5)  # = YES sold at 0.45: hits the rest
    client.add(YES, "BUY", "0.51", "50", clock.t - 1)  # below our ask: no fill
    run(ex.books([YES]))
    inv = run(ex.inventory(market()))
    assert inv.yes == 20 and inv.no == 0
    assert [o.asset_id for o in run(ex.open_orders())] == [NO]
    assert run(ex.cash()) == D(110) - D("0.48") * 20
    assert ex.print_fills == 2


def test_prints_before_placement_or_after_cancel_do_not_fill():
    clock, client, ex = setup()
    client.add(YES, "SELL", "0.40", "100", clock.t + 1)
    clock.t += 5
    oid = run(ex.place(DesiredOrder(YES, "BUY", D("0.48"), D(20))))  # placed after the print
    clock.t += 5
    run(ex.cancel([oid]))
    clock.t += 5
    client.add(YES, "SELL", "0.40", "100", clock.t - 1)  # after the cancel
    run(ex.books([YES]))
    assert run(ex.inventory(market())).yes == 0


def test_late_print_fills_an_order_cancelled_after_the_trade():
    clock, client, ex = setup()
    oid = run(ex.place(DesiredOrder(YES, "BUY", D("0.48"), D(20))))
    clock.t += 10
    run(ex.cancel([oid]))
    clock.t += 20
    client.add(YES, "SELL", "0.48", "8", clock.t - 25)  # happened while the order rested
    run(ex.books([YES]))
    assert run(ex.inventory(market())).yes == 8


def test_best_priced_order_fills_first():
    clock, client, ex = setup()
    ex._tokens = {YES: D(40)}
    run(ex.place(DesiredOrder(YES, "SELL", D("0.55"), D(20))))
    run(ex.place(DesiredOrder(YES, "SELL", D("0.53"), D(20))))
    clock.t += 5
    client.add(YES, "BUY", "0.60", "25", clock.t - 1)
    run(ex.books([YES]))
    left = {o.price: o.size for o in run(ex.open_orders())}
    assert left == {D("0.55"): D(15)}


def test_late_print_cannot_overdraw_cash_reused_by_a_replacement_order():
    import asyncio
    from decimal import Decimal as D

    from pmm.exchange import PaperExchange
    from pmm.fills import print_from_trade
    from pmm.models import DesiredOrder
    from tests.fakes import NO, YES, FakeClient, book, market

    m = market()
    clock = {"t": 1000.0}
    ex = PaperExchange(FakeClient({YES: book()}), D(10), clock=lambda: clock["t"])
    ex.register(m)
    ex.apply_books({YES: book()})
    first = asyncio.run(ex.place(DesiredOrder(YES, "BUY", D("0.48"), D(20))))  # $9.60
    clock["t"] += 5
    asyncio.run(ex.cancel([first]))
    asyncio.run(ex.place(DesiredOrder(NO, "BUY", D("0.48"), D(20))))  # reuses the cash
    late = print_from_trade(asset_id=YES, side="SELL", price=0.48, size=20, ts=1002.0, yes_asset=YES)
    ex.apply_prints(m, [late])
    assert asyncio.run(ex.cash()) >= 0  # the cancelled order may only fill with free cash
