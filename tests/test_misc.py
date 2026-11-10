from decimal import Decimal as D
from pathlib import Path

import pytest

from pmm import report, sim
from pmm.config import load_settings
from pmm.journal import Journal
from pmm.models import Fill
from tests.fakes import CID, NO, YES, market

ROOT = Path(__file__).resolve().parent.parent


def test_example_config_loads(tmp_path):
    settings = load_settings(ROOT / "config.example.toml", env_file=None)
    assert settings.runtime.live is False
    assert settings.quoting.params().band_fraction == settings.quoting.band_fraction
    bad = tmp_path / "bad.toml"
    bad.write_text("[quoting]\nband_fractoin = 0.3\n")
    with pytest.raises(ValueError, match="band_fractoin"):
        load_settings(bad, env_file=None)


def test_sim_oscillation_earns_and_trend_loses():
    zigzag = [0.50, 0.48, 0.50, 0.52] * 200
    trend = [0.90 - 0.03 * i for i in range(25)]
    calm = sim.replay(zigzag, 0.04, 0.01, 0.5, 20, 60)
    run_over = sim.replay(trend, 0.04, 0.01, 0.5, 20, 60)
    assert calm.fills_per_day > 0 and calm.trading_pnl_per_day > 0
    assert run_over.trading_pnl_per_day < 0
    assert sim.replay(zigzag, 0.04, 0.01, 1.0, 20, 60).score_factor == 0
    assert "band" in sim.render([calm], 0.04)


def test_report_markouts_show_adverse_selection():
    j = Journal(":memory:")
    j.market(market())
    for t, mid in [(0, 0.50), (30, 0.50), (61, 0.45), (601, 0.40), (3601, 0.40), (4000, 0.40)]:
        j.snapshot(float(t), CID, mid=mid, est_daily=0.5)
    j.fill(Fill(CID, YES, "BUY", D("0.48"), D(20), D("0.50"), 30.0, "YES"))
    j.fill(Fill(CID, NO, "BUY", D("0.48"), D(20), D("0.50"), 30.0, "NO"))
    (r,) = report.build(j)
    assert r.fills == 2
    assert r.capture == pytest.approx(0.8)  # 2 cents each side on 20 shares
    # long YES from 0.48 and short YES from 0.52, both marked at 0.40
    assert r.markouts["1h"] == pytest.approx(20 * (0.40 - 0.48) + 20 * (0.52 - 0.40))
    assert "quoted" in report.render([r], j)


def test_report_flags_losing_market():
    j = Journal(":memory:")
    j.market(market())
    for t, mid in [(0, 0.5), (61, 0.3), (601, 0.3), (3601, 0.3), (4000, 0.3)]:
        j.snapshot(float(t), CID, mid=mid, est_daily=0.2)
    j.fill(Fill(CID, YES, "BUY", D("0.48"), D(20), D("0.50"), 0.0, "YES"))
    (r,) = report.build(j)
    assert r.advice().startswith("losing")


def test_trade_replay_fills_from_prints_and_marks_inventory():
    from pmm.fills import Print

    mids = sim.minute_grid([(0.0, 0.50), (600.0, 0.50)])
    common = dict(max_spread=0.04, tick=0.01, min_size=20, min_order_size=5, daily_rate=10.0, others_q=0.0)
    quiet = sim.replay_trades(mids, [], band_fraction=0.5, **common)
    assert quiet.fills == 0 and quiet.trading_pnl == 0
    assert quiet.reward == pytest.approx(10.0 * 600 / 86400 + 10.0 * 60 / 86400)  # 11 minutes, sole maker
    prints = [Print(30.0, 0.45, -1, 20), Print(90.0, 0.55, 1, 20)]  # seller through bid, buyer through ask
    both = sim.replay_trades(mids, prints, band_fraction=0.5, **common)
    assert both.fills == 2
    assert both.trading_pnl == pytest.approx(0.6)  # bought 0.48, then skewed ask sold at 0.51
    adverse = sim.replay_trades(
        sim.minute_grid([(0.0, 0.50), (60.0, 0.30), (600.0, 0.30)]),
        [Print(30.0, 0.30, -1, 20)],
        band_fraction=0.5,
        **common,
    )
    assert adverse.trading_pnl == pytest.approx(20 * (0.30 - 0.48))


def test_trade_replay_risk_rules():
    from pmm.fills import Print

    common = dict(
        max_spread=0.04,
        tick=0.01,
        min_size=20,
        min_order_size=5,
        daily_rate=10.0,
        others_q=0.0,
        band_fraction=0.5,
    )
    # a 5-cent move inside the 2-minute window starts a cooldown: no reward, no fills after it
    jumpy = sim.minute_grid([(0.0, 0.50), (60.0, 0.55), (1200.0, 0.55)])
    calm = sim.replay_trades(jumpy, [], **common)
    cooled = sim.replay_trades(jumpy, [], vol_move_limit=0.03, cooldown_seconds=600, **common)
    assert cooled.reward < calm.reward
    assert cooled.reward == pytest.approx(calm.reward * 11 / 21)  # 10 of 21 minutes cooled
    # the guard pulls quotes after the first print that far from the mid in the jump's direction
    mids = sim.minute_grid([(0.0, 0.50), (60.0, 0.40), (300.0, 0.40)])
    prints = [Print(10.0, 0.46, -1, 5), Print(20.0, 0.44, -1, 5), Print(30.0, 0.42, -1, 5)]
    unguarded = sim.replay_trades(mids, prints, **common)
    guarded = sim.replay_trades(mids, prints, guard_move=0.05, **common)
    assert unguarded.fills == 3 and guarded.fills == 2
    # after a 24h move beyond the limit the market only unwinds: no new buys, no fills
    day = [(60.0 * i, 0.50) for i in range(1440)] + [(60.0 * (1440 + i), 0.70) for i in range(120)]
    late = [Print(60.0 * 1500 + 1, 0.60, -1, 20)]
    assert sim.replay_trades(day, late, **common).fills == 1
    assert sim.replay_trades(day, late, max_one_day_change=0.10, **common).fills == 0


def test_trade_replay_reports_daily_net():
    from pmm.fills import Print

    mids = sim.minute_grid([(0.0, 0.50), (2 * 86400.0, 0.50)])
    prints = [Print(86400.0 + 30, 0.40, -1, 20)]  # filled at 0.48 on day 2, marked at 0.50
    res = sim.replay_trades(
        mids,
        prints,
        max_spread=0.04,
        tick=0.01,
        min_size=20,
        min_order_size=5,
        daily_rate=0.0,
        others_q=0.0,
        band_fraction=0.5,
    )
    assert len(res.daily_net) == 3  # two whole days plus the final minute
    assert res.daily_net[0] == pytest.approx(0.0)
    assert res.daily_net[1] == pytest.approx(20 * (0.50 - 0.48))
    assert sum(res.daily_net) == pytest.approx(res.reward + res.trading_pnl)


def test_relative_guard_in_the_replay_pulls_earlier_than_a_fixed_3c():
    from pmm.fills import print_from_trade

    mids = [(60.0 * i, 0.50) for i in range(10)] + [(60.0 * i, 0.475) for i in range(10, 20)]
    prints = [
        print_from_trade(asset_id="1", side="SELL", price=0.475, size=50, ts=60.0 * 9 + 30, yes_asset="1")
    ]
    common = dict(
        max_spread=0.045,
        tick=0.005,
        min_size=20,
        min_order_size=5,
        daily_rate=0.0,
        others_q=0.0,
        band_fraction=0.4,
    )
    fixed = sim.replay_trades(mids, prints, guard_move=0.03, **common)
    relative = sim.replay_trades(mids, prints, guard_move=0.03, guard_fraction=0.7, **common)
    assert relative.fills <= fixed.fills


def test_strip_and_overlay_own_orders_round_trip():
    from pmm.models import Order
    from pmm.rewards import overlay_orders, strip_orders
    from tests.fakes import NO, YES, book, market

    m = market()
    raw = book(bids=(("0.49", 100), ("0.45", 50)), asks=(("0.51", 100),))
    mine = [Order("1", YES, "BUY", D("0.47"), D(20)), Order("2", NO, "BUY", D("0.49"), D(20))]  # ask 0.51
    live = overlay_orders(raw, m, mine)
    assert [(l.price, l.size) for l in live.bids] == [(D("0.49"), 100), (D("0.47"), 20), (D("0.45"), 50)]
    assert [(l.price, l.size) for l in live.asks] == [(D("0.51"), 120)]
    assert strip_orders(live, m, mine) == raw
    assert strip_orders(raw, m, []) is raw


def test_report_shows_paid_vs_estimated_per_day_and_scoring():
    from datetime import UTC, datetime

    j = Journal(":memory:")
    j.market(market())
    day = datetime(2026, 11, 10, tzinfo=UTC).timestamp()
    for k in range(0, 3601, 60):  # one hour quoted at an estimated $24/day = $1.00
        j.snapshot(day + k, CID, mid=0.5, est_daily=24.0, formula_daily=48.0)
    j.reward("2026-11-10", CID, 0.25)
    j.event("scoring", CID, "2/2")
    j.event("scoring", CID, "0/2")
    estimated = report.daily_estimates(j)
    assert estimated[("2026-11-10", CID)] == pytest.approx(1.0)
    text = report.render(report.build(j), j)
    assert "2026-11-10: est. $1.00 (rule $2.00), paid $0.25 (25% of the estimate)" in text
    assert "orders scoring rewards: 2 of 4 checked (50%" in text


def test_paper_reports_have_no_payout_section():
    j = Journal(":memory:")
    j.market(market())
    j.snapshot(0.0, CID, mid=0.5, est_daily=1.0)
    j.snapshot(60.0, CID, mid=0.5, est_daily=1.0)
    assert "Rewards per UTC day" not in report.render(report.build(j), j)


def test_old_journals_get_the_new_snapshot_column(tmp_path):
    import sqlite3

    path = tmp_path / "old.sqlite"
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE snapshots (ts REAL, condition_id TEXT, mid REAL, best_bid REAL, best_ask REAL,"
        " bid REAL, ask REAL, est_share REAL, est_daily REAL, yes REAL, no REAL)"
    )
    db.execute("INSERT INTO snapshots VALUES (1, 'c', 0.5, 0.49, 0.51, 0.48, 0.52, 0.1, 1.0, 0, 0)")
    db.commit()
    db.close()
    j = Journal(path)
    j.snapshot(2.0, "c", mid=0.5, est_daily=1.0, formula_daily=2.0)
    assert j.rows("SELECT ts, formula_daily FROM snapshots ORDER BY ts") == [(1.0, None), (2.0, 2.0)]


def test_report_shows_polymarket_live_share_beside_the_estimate():
    j = Journal(":memory:")
    j.market(market())
    j.snapshot(0.0, CID, mid=0.5, est_daily=5.0)
    j.reward_share(0.0, CID, 2.0, 50.0, 100.0)
    j.reward_share(300.0, CID, 4.0, 50.0, 100.0)
    text = report.render(report.build(j), j)
    assert "Polymarket's live figure: 3.00% vs bot estimate 50.0% (published rule 100.0%)" in text
    assert "average of 2 checks" in text


def test_markouts_ignore_snapshots_long_after_the_horizon():
    j = Journal(":memory:")
    j.market(market())
    j.snapshot(0.0, CID, mid=0.50, est_daily=1.0)
    j.snapshot(30.0, CID, mid=0.50, est_daily=1.0)
    j.snapshot(90000.0, CID, mid=0.10, est_daily=1.0)  # back a day later
    j.fill(Fill(CID, YES, "BUY", D("0.48"), D(20), D("0.50"), 30.0, "YES"))
    (r,) = report.build(j)
    assert "1h" not in r.markouts  # no snapshot within 10 min of the horizon
