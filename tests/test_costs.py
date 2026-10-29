import asyncio
from datetime import UTC, datetime
from decimal import Decimal as D
from types import SimpleNamespace as NS

import pytest

from pmm.config import Settings
from pmm.costs import (
    FixedCosts,
    MarketCosts,
    TakerTrade,
    measure_markouts,
    rebate_per_day,
    taker_fee_per_share,
    trades_from_sdk,
)
from pmm.selector import Candidate, attach_costs
from tests.fakes import NO, YES, AsyncItems, market

T0 = 1_793_000_000.0


def test_taker_fee_and_rebate_match_the_fee_schedule_shape():
    # real schedule seen on sports reward markets: rate 0.03, rebate 15%, exponent 1
    assert taker_fee_per_share(0.5, 0.03) == pytest.approx(0.0075)
    fee = NS(rate=D("0.03"), exponent=1, rebate_rate=D("0.15"))
    assert rebate_per_day(100, 0.5, fee) == pytest.approx(100 * 0.0075 * 0.15)
    # most reward markets: fees enabled with rate 0, or no schedule at all
    assert rebate_per_day(100, 0.5, NS(rate=D(0), exponent=1, rebate_rate=D(0))) == 0
    assert rebate_per_day(100, 0.5, None) == 0


def test_fixed_costs_per_day():
    fixed = FixedCosts(deposit_usd=1, withdraw_usd=1, fx_spread=0.005, infra_usd_month=0, horizon_days=90)
    assert fixed.per_day(110) == pytest.approx((2 + 0.55) / 90)
    assert FixedCosts(infra_usd_month=5).per_day(110) > fixed.per_day(110) + 0.16


def test_markouts_charge_adverse_selection():
    mids = [(T0 + 60 * i, 0.50) for i in range(30)] + [(T0 + 60 * i, 0.40) for i in range(30, 200)]
    # a taker sells through our 0.48 bid just before the market drops
    trades = [TakerTrade(T0 + 60 * 29 + 5, 0.47, 50, taker_buys_yes=False)]
    m = measure_markouts(trades, mids, distance=0.02, tick=0.01, size=20)
    assert m.shares_per_day > 0
    assert m.pnl_per_share == pytest.approx(0.40 - 0.48)


def test_markouts_reward_benign_round_trips_and_cap_size():
    mids = [(T0 + 60 * i, 0.50) for i in range(200)]
    trades = [
        TakerTrade(T0 + 300, 0.47, 500, taker_buys_yes=False),  # through our bid: full fill, capped at 20
        TakerTrade(T0 + 330, 0.47, 500, taker_buys_yes=False),  # same minute: ignored
        TakerTrade(T0 + 900, 0.52, 10, taker_buys_yes=True),  # exactly at our ask: half weight
    ]
    m = measure_markouts(trades, mids, distance=0.02, tick=0.01, size=20)
    days = (900 - 300) / 86400
    days = max(days, 1 / 24)
    assert m.shares_per_day == pytest.approx((20 + 5) / days)
    assert m.pnl_per_share == pytest.approx(0.02)


def test_trades_from_sdk_translate_no_into_yes_terms():
    rows = [
        NS(asset_id=NO, price=D("0.30"), size=D(10), side="BUY", timestamp=datetime.fromtimestamp(T0, UTC)),
        NS(asset_id=YES, price=D("0.60"), size=D(5), side="SELL", timestamp=datetime.fromtimestamp(T0, UTC)),
    ]
    a, b = trades_from_sdk(rows, YES)
    assert (a.yes_price, a.taker_buys_yes) == (pytest.approx(0.70), False)
    assert (b.yes_price, b.taker_buys_yes) == (0.60, False)


def test_market_costs_total_sign():
    assert MarketCosts(-1.0, 0.1, 0.01, True).total == pytest.approx(0.91)
    assert MarketCosts(0.5, 0.0, 0.01, True).total == pytest.approx(-0.49)


class TapeClient:
    def __init__(self, trades, mids):
        self.trades, self.mids = trades, mids

    def list_trades(self, **_):
        items = self.trades

        class Page:
            async def first_page(self):
                return NS(items=items)

        return Page()

    def list_price_history(self, **_):
        return AsyncItems(NS(timestamp=datetime.fromtimestamp(t, UTC), price=D(str(p))) for t, p in self.mids)

    async def get_market(self, *, id):
        return NS(trading=NS(fee_schedule=None))


def test_selector_hook_nets_costs_and_rejects_losers():
    mids = [(T0 + 60 * i, 0.50) for i in range(60)] + [(T0 + 60 * i, 0.30) for i in range(60, 300)]
    toxic = [
        NS(
            asset_id=YES,
            price=D("0.45"),
            size=D(100),
            side="SELL",
            timestamp=datetime.fromtimestamp(T0 + 60 * k, UTC),
        )
        for k in range(55, 60)
    ]
    good = Candidate(market(), mid=D("0.5"), capital=D("19.2"), expected_daily=3.0)
    bad = Candidate(
        market(condition_id="0x" + "cd" * 32), mid=D("0.5"), capital=D("19.2"), expected_daily=3.0
    )
    asyncio.run(attach_costs(TapeClient([], mids), [good], Settings()))
    asyncio.run(attach_costs(TapeClient(toxic, mids), [bad], Settings()))
    assert good.eligible and good.net_daily == pytest.approx(3.0 - 19.2 * 0.04 / 365)
    assert bad.expected_costs > 3.0
    assert not bad.eligible and "costs" in bad.reasons[0]
    assert bad.daily_return < 0 < good.daily_return
