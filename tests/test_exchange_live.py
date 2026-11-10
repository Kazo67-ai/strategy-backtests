from datetime import UTC, datetime
from decimal import Decimal as D  # noqa: F811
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


class _Items:
    def __init__(self, items):
        self.items = items

    async def _gen(self):
        for item in self.items:
            yield item

    def iter_items(self):
        return self._gen()


def test_the_fill_feed_reads_every_page_since_the_newest_trade():
    import asyncio
    import time

    from pmm.exchange import TRADE_OVERLAP_SECONDS, LiveExchange

    start = time.time() - 60
    trades = [trade(f"t{i}", start + i, [maker(ME, amount="1")]) for i in range(1, 251)]  # > one page

    class Client:
        wallet = ME
        asked = []

        def list_account_trades(self, *, after, maker_address):
            assert maker_address == ME  # required by the API
            self.asked.append(int(after))
            return _Items([t for t in trades if t.matched_at.timestamp() >= int(after)])

    ex = LiveExchange(Client())
    ex._since = ex._newest_trade = start
    assert len(asyncio.run(ex.drain_fills())) == 250
    assert asyncio.run(ex.drain_fills()) == []  # nothing new, nothing twice
    assert Client.asked == [int(start), int(start)]  # newest - 15 min is before the start
    ex._newest_trade = start + 2 * TRADE_OVERLAP_SECONDS
    asyncio.run(ex.drain_fills())
    assert Client.asked[-1] == int(start + TRADE_OVERLAP_SECONDS)


def test_v2_position_ids_are_told_apart_by_the_id_itself():
    from pmm.exchange import is_v2_asset

    ctf_token = "71321045679252212594626385532706912750332728571942532289631379312455583992563"
    assert not is_v2_asset(ctf_token)
    assert is_v2_asset("111")  # no bits in the reserved range


def test_rewards_in_another_token_than_the_trading_cash_are_flagged(caplog):
    import asyncio
    import logging

    caplog.set_level(logging.INFO)
    from types import SimpleNamespace as NS

    from pmm.exchange import LiveExchange

    pusd, other = "0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB", "0x2791bca1f2de4661ed88a30c99a7a9449aa84174"

    class Client:
        _ctx = NS(environment_config=NS(collateral_token=pusd))

        def list_user_earnings_for_day(self, *, date):
            return _Items([NS(condition_id="0xc1", earnings=D("1.5"), asset_address=other)])

    ex = LiveExchange(Client())
    assert asyncio.run(ex.earnings("2026-11-10")) == {"0xc1": D("1.5")}
    assert ex.reward_assets == {other}
    assert "not in pUSD" in caplog.text


def test_a_merge_asks_polymarket_to_reread_our_balances():
    import asyncio
    from types import SimpleNamespace as NS

    from pmm.exchange import LiveExchange
    from tests.fakes import market

    calls = []

    class Clob:
        async def get_bytes(self, path, *, params):
            calls.append((path, params["asset_type"], params.get("token_id")))
            return b""

    ex = LiveExchange(NS(_ctx=NS(wallet_type="DEPOSIT_WALLET", secure_clob=Clob())))
    m = market(yes_asset="7" * 77, no_asset="8" * 77)
    asyncio.run(ex._refresh_balances(m))
    assert calls == [
        ("/balance-allowance/update", "COLLATERAL", None),
        ("/balance-allowance/update", "CONDITIONAL", "7" * 77),
        ("/balance-allowance/update", "CONDITIONAL", "8" * 77),
    ]


def test_cancelling_a_market_names_each_token_as_the_api_requires():
    import asyncio

    from pmm.exchange import LiveExchange
    from tests.fakes import CID, NO, YES, market

    calls = []

    class Client:
        async def cancel_market_orders(self, *, market, asset_id):
            calls.append((market, asset_id))

    asyncio.run(LiveExchange(Client()).cancel_market(market()))
    assert calls == [(CID, YES), (CID, NO)]
