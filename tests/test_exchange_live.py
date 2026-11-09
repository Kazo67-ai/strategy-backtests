from datetime import UTC, datetime
from decimal import Decimal as D
from types import SimpleNamespace as NS

from pmm.exchange import parse_maker_fills

ME = "0xabc"


def trade(tid, ts, makers):
    return NS(id=tid, matched_at=datetime.fromtimestamp(ts, UTC), maker_orders=makers)


def maker(addr, asset="1", side="BUY", price="0.14", amount="50"):
    return NS(maker_address=addr, asset_id=asset, side=side, price=D(price), matched_amount=D(amount))


def test_only_our_new_maker_fills_are_reported():
    seen: set[str] = set()
    trades = [
        trade("t1", 2000, [maker(ME), maker("0xother", amount="10")]),
        trade("t0", 900, [maker(ME)]),  # before we started
    ]
    assert parse_maker_fills(trades, ME, 1000, seen) == [("1", "BUY", D("0.14"), D("50"), 2000.0)]
    assert parse_maker_fills(trades, ME, 1000, seen) == []  # not reported twice


def test_failed_trades_are_not_fills():
    failed = trade("t2", 2000, [maker(ME)])
    failed.status = "FAILED"
    assert parse_maker_fills([failed], ME, 1000, set()) == []
