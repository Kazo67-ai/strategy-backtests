"""Selector rules backed by the real-data study: book width and trade-tape costs."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from types import SimpleNamespace as NS

from pmm.config import DEFAULT_EXCLUDES, Settings
from pmm.selector import Candidate, evaluate, measure_costs
from tests.fakes import AsyncItems, FakeClient, book, market

NOW = datetime.now(UTC)


class TapeClient(FakeClient):
    """FakeClient plus price history and taker trades per market."""

    def __init__(self, prices, trades):
        super().__init__({})
        self.prices = prices  # yes asset -> [(datetime, Decimal)]
        self.trades = trades  # condition id -> trade namespaces, newest first

    def list_price_history(self, *, asset_id, **_):
        return AsyncItems(NS(timestamp=t, price=p) for t, p in self.prices.get(asset_id, []))

    def list_trades(self, *, condition_id, **_):
        return AsyncItems(self.trades.get(condition_id, []))


def tape(minutes, start="0.50", step="0"):
    return [(NOW - timedelta(minutes=minutes - i), D(start) - D(step) * i) for i in range(minutes)]


def test_books_much_wider_than_the_band_are_rejected():
    s = Settings()
    wide = evaluate(market(), book(bids=(("0.30", 50),), asks=(("0.70", 50),)), s, D(100))
    assert any("wider than the reward band" in r for r in wide.reasons)
    normal = evaluate(market(), book(), s, D(100))
    assert not any("wider" in r for r in normal.reasons)


def test_scan_skips_duplicate_listing_rows():
    from pmm.selector import scan
    from tests.fakes import YES, reward_market

    rm = reward_market()
    client = FakeClient({YES: book(bids=(("0.49", 30),), asks=(("0.51", 30),))}, [rm, rm, rm])
    s = Settings()
    s.quoting.band_fraction = 0.5
    chosen, evaluated = asyncio.run(scan(client, s, D(110)))
    assert len(evaluated) == 1 and len(chosen) == 1


def test_weather_is_excluded_by_default():
    assert "temperature" in DEFAULT_EXCLUDES


def test_release_and_debut_markets_are_excluded_by_default():
    from pmm.selector import prefilter

    s = Settings()
    for question in (
        "Gemini Carbon released by November 6, 2026?",
        "Will Gemini Carbon be released on November 8, 2026?",
        "Will Gemini Carbon debut at a score of at least 1520 by June 30, 2027?",
    ):
        assert "excluded keyword (fast market)" in prefilter(market(question=question), None, s, NOW)
    kept = market(question="Will Shas be in the next Israeli government?")
    assert prefilter(kept, None, s, NOW) == []


def test_measured_trading_cost_ranks_by_net_and_rejects_toxic_markets():
    toxic = market(condition_id="0x" + "01" * 32, yes_asset="11", no_asset="12")
    quiet = market(condition_id="0x" + "02" * 32, yes_asset="21", no_asset="22")
    # Sellers keep hitting the bid while the mid slides from 0.50 to 0.30: adverse selection.
    dumps = [
        NS(asset_id="11", side="SELL", price=D("0.30"), size=D(20), timestamp=NOW - timedelta(minutes=m))
        for m in range(30, 1900, 60)
    ]
    client = TapeClient(
        prices={"11": tape(2000, step="0.0001"), "21": tape(2000)},
        trades={toxic.condition_id: dumps},
    )
    a = Candidate(toxic, mid=D("0.5"), capital=D(19), expected_daily=2.0, competition=0.0)
    b = Candidate(quiet, mid=D("0.5"), capital=D(19), expected_daily=1.5, competition=0.0)
    s = Settings()
    asyncio.run(measure_costs(client, [a, b], s))
    assert a.measured and a.trading_daily < -2.0
    assert not a.eligible and "eats the reward" in a.reasons[0]
    assert not b.measured and b.trading_daily == -s.selection.unmeasured_cost_per_day
    assert b.net_daily == 1.5 - 0.25 and b.eligible
    assert b.daily_return > a.daily_return


def test_one_markets_failed_trade_tape_does_not_stop_the_others():
    """2026-11-10: a timeout on one download abandoned the replay for every later candidate."""
    first = market(condition_id="0x" + "03" * 32, yes_asset="31", no_asset="32")
    second = market(condition_id="0x" + "04" * 32, yes_asset="41", no_asset="42")
    dumps = [
        NS(asset_id="41", side="SELL", price=D("0.30"), size=D(20), timestamp=NOW - timedelta(minutes=m))
        for m in range(30, 1900, 60)
    ]

    class Flaky(TapeClient):
        calls = 0

        def list_price_history(self, *, asset_id, **kw):
            if asset_id == "31":
                Flaky.calls += 1
                raise TimeoutError("request timed out")
            return super().list_price_history(asset_id=asset_id, **kw)

    client = Flaky(prices={"41": tape(2000, step="0.0001")}, trades={second.condition_id: dumps})
    a = Candidate(first, mid=D("0.5"), capital=D(19), expected_daily=3.0, competition=0.0)
    b = Candidate(second, mid=D("0.5"), capital=D(19), expected_daily=2.0, competition=0.0)
    s = Settings()
    asyncio.run(measure_costs(client, [a, b], s))
    assert Flaky.calls == 2  # retried once
    assert not a.measured and a.trading_daily == -s.selection.unmeasured_cost_per_day
    assert b.measured and b.trading_daily < -2.0  # still replayed: its toxic tape shows


def test_a_market_that_just_jumped_is_not_picked_but_a_quoted_one_stays():
    """r10 picked Newsom 66 s after a 0.655 -> 0.81 move and was filled 31 s after quoting."""
    jumpy = market(condition_id="0x" + "05" * 32, yes_asset="51", no_asset="52")
    prices = tape(2000)[:-10] + [(NOW - timedelta(minutes=9 - i), D("0.60")) for i in range(10)]  # +10c
    client = TapeClient(prices={"51": prices}, trades={})
    s = Settings()
    fresh = Candidate(jumpy, mid=D("0.6"), capital=D(19), expected_daily=3.0, competition=0.0)
    asyncio.run(measure_costs(client, [fresh], s))
    assert any("just jumped" in r for r in fresh.reasons)
    kept = Candidate(jumpy, mid=D("0.6"), capital=D(19), expected_daily=3.0, competition=0.0)
    asyncio.run(measure_costs(client, [kept], s, incumbents=frozenset({jumpy.condition_id})))
    assert not any("just jumped" in r for r in kept.reasons)  # our own volatility pause covers it
