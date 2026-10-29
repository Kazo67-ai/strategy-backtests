from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from pmm.config import Blackout, RiskSettings, SelectionSettings
from pmm.risk import RiskManager
from tests.fakes import market

T0 = datetime(2026, 11, 2, 12, tzinfo=UTC)


def manager(**risk) -> RiskManager:
    return RiskManager(RiskSettings(**risk), SelectionSettings())


def test_daily_loss_limit_halts_and_resets_next_utc_day():
    r = manager(max_daily_loss_usd=D(10))
    assert not r.update_equity(D(100), T0)
    assert not r.update_equity(D(91), T0 + timedelta(hours=1))
    assert r.update_equity(D(90), T0 + timedelta(hours=2))
    assert not r.update_equity(D(90), T0 + timedelta(days=1))


def test_volatility_triggers_cooldown():
    r = manager(vol_window_seconds=60, vol_move_limit=0.03, cooldown_seconds=300)
    r.record_mid("m", 0.50, 0)
    r.record_mid("m", 0.51, 10)
    assert not r.cooling_down("m", 11)
    r.record_mid("m", 0.54, 20)
    assert r.cooling_down("m", 21)
    assert not r.cooling_down("m", 400)


def test_old_prices_leave_the_window():
    r = manager(vol_window_seconds=60, vol_move_limit=0.03)
    r.record_mid("m", 0.50, 0)
    r.record_mid("m", 0.53, 100)
    assert not r.cooling_down("m", 101)


def test_blackouts():
    r = manager(blackouts=[Blackout("test pass", T0 - timedelta(hours=1), T0 + timedelta(hours=1))])
    assert "blackout" in r.blackout(market(), T0)
    assert r.blackout(market(), T0 + timedelta(hours=2)) is None
    assert (
        r.blackout(market(end_date=T0 + timedelta(hours=5)), T0 + timedelta(hours=2))
        == "close to its end date"
    )
