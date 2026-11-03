from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from pmm.config import Blackout, RiskSettings, SelectionSettings
from pmm.risk import RiskManager
from tests.fakes import market

T0 = datetime(2026, 11, 2, 12, tzinfo=UTC)


def manager(**risk) -> RiskManager:
    return RiskManager(RiskSettings(**risk), SelectionSettings())


def test_daily_loss_limit_halts_and_resets_next_utc_day():
    r = manager(max_daily_loss_usd=D(10), loss_check_passes=1)  # every reading counts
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
    assert r.unconfirmed("m") and not r.cooling_down("m", 21)  # held back, not yet paused
    r.record_mid("m", 0.54, 30)  # still there on the next pass: a real move
    assert r.cooling_down("m", 31) and not r.unconfirmed("m")
    assert not r.cooling_down("m", 400)


def test_without_confirmation_one_pass_is_enough():
    r = manager(vol_window_seconds=60, vol_move_limit=0.03, cooldown_seconds=300, vol_confirm=False)
    r.record_mid("m", 0.50, 0)
    r.record_mid("m", 0.54, 10)
    assert r.cooling_down("m", 11)


def test_a_flash_that_reverts_costs_one_pass_not_a_cooldown():
    """Run L: a bid flashed for ~10 s and moved the mid 0.2285 -> 0.2625 -> 0.2285."""
    r = manager(vol_window_seconds=120, vol_move_limit=0.03)
    r.record_mid("m", 0.2285, 0)
    r.record_mid("m", 0.2625, 10)
    assert r.unconfirmed("m")
    r.record_mid("m", 0.2285, 20)
    assert not r.unconfirmed("m") and not r.cooling_down("m", 21)
    r.record_mid("m", 0.2285, 30)  # the flash is forgotten, it can't trigger the window later
    assert not r.unconfirmed("m") and not r.cooling_down("m", 31)


def test_a_flickering_level_never_starts_a_cooldown():
    """Run N: one ask flipping 0.65 / 0.73 moved the size-adjusted mid 0.58 / 0.61."""
    r = manager(vol_window_seconds=120, vol_move_limit=0.03)
    held = 0
    for i, mid in enumerate([0.57, 0.58, 0.61, 0.58, 0.58, 0.61, 0.58, 0.61, 0.58, 0.58]):
        r.record_mid("m", mid, i * 10)
        assert not r.cooling_down("m", i * 10 + 1)
        held += r.unconfirmed("m")
    assert held == 3  # one pass held back per flicker


def test_a_steady_trend_still_pauses():
    r = manager(vol_window_seconds=120, vol_move_limit=0.03)
    for i, mid in enumerate([0.50, 0.51, 0.52, 0.53, 0.54]):
        r.record_mid("m", mid, i * 10)
    assert r.cooling_down("m", 41)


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


def test_one_flickering_low_reading_does_not_halt():
    """2026-11-02 23:02: thin-book mids swung equity ~$2 per pass; one low reading ($99.37
    after $101.17) halted the run."""
    r = manager(max_daily_loss_usd=D(10))
    assert not r.update_equity(D(110), T0)
    for eq in ("101.2", "101.6", "101.2", "101.6", "101.2"):
        assert not r.update_equity(D(eq), T0 + timedelta(minutes=1))
    assert not r.update_equity(D("99.37"), T0 + timedelta(minutes=2))  # one flicker
    for _ in range(3):
        r.update_equity(D("99.0"), T0 + timedelta(minutes=3))
    assert r.update_equity(D("99.0"), T0 + timedelta(minutes=3))  # a loss that holds still halts


def test_quiet_hours():
    r = manager(quiet_hours_utc=[[15, 18], [23, 1]])
    assert r.quiet(datetime(2026, 11, 3, 15, 0, tzinfo=UTC)) == "quiet hours (15-18 UTC)"
    assert r.quiet(datetime(2026, 11, 3, 17, 59, tzinfo=UTC))
    assert r.quiet(datetime(2026, 11, 3, 18, 0, tzinfo=UTC)) is None
    assert r.quiet(datetime(2026, 11, 3, 0, 30, tzinfo=UTC))  # wraps past midnight
    assert manager().quiet(datetime(2026, 11, 3, 16, tzinfo=UTC)) is None
