from pmm import cli
from pmm.journal import Journal
from tests.fakes import YES, FakeClient, book, reward_market


def test_paper_run_command_end_to_end(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = FakeClient({YES: book(bids=(("0.49", 30),), asks=(("0.51", 30),))}, [reward_market()])
    monkeypatch.setattr(cli, "_public_client", lambda: client)
    (tmp_path / "config.toml").write_text(
        '[quoting]\nband_fraction = 0.5\n[runtime]\nrefresh_seconds = 0\njournal_path = "data/j.sqlite"\n'
    )

    assert cli.main(["run", "--steps", "3"]) == 0

    journal = Journal(tmp_path / "data" / "paper-j.sqlite")
    assert journal.rows("SELECT COUNT(*) FROM snapshots")[0][0] == 3
    assert journal.rows("SELECT question FROM markets") == [("Will the test pass?",)]
    assert client.closed


def test_live_run_needs_the_config_switch_too(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["run", "--live"]) == 2
    assert "live = true" in capsys.readouterr().out


def test_sim_command_replays_real_style_data(monkeypatch, capsys):
    from datetime import UTC, datetime, timedelta
    from decimal import Decimal as D
    from types import SimpleNamespace as NS

    from tests.fakes import AsyncItems, sdk_book

    now = datetime.now(UTC)
    market = NS(
        question="Will the test pass?",
        condition_id="0x" + "ab" * 32,
        outcomes=NS(yes=NS(token_id="111", position_id=None), no=NS(token_id="222", position_id=None)),
        rewards=NS(
            rewards_max_spread=4.0, rewards_min_size=D(20), clob_rewards=(NS(rewards_daily_rate=D(10)),)
        ),
    )
    points = [NS(timestamp=now - timedelta(minutes=120 - i), price=D("0.50")) for i in range(120)]
    trades = [
        NS(asset_id="111", side="SELL", price=D("0.45"), size=D(20), timestamp=now - timedelta(minutes=30))
    ]

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get_market(self, *, slug):
            return market

        async def get_order_book(self, *, asset_id):
            return sdk_book(asset_id, book())

        def list_price_history(self, **_):
            return AsyncItems(points)

        def list_trades(self, **_):
            return AsyncItems(trades)

    monkeypatch.setattr(cli, "_public_client", Client)
    assert cli.main(["sim", "test-market", "--days", "1", "--bands", "0.4,0.8"]) == 0
    out = capsys.readouterr().out
    assert "1 real trades" in out and "0.40" in out and "0.80" in out


def test_check_runs_every_account_read_the_bot_uses(capsys):
    import asyncio

    class Exchange:
        async def open_orders(self):
            return []

        async def held_markets(self):
            return []

        async def settled(self):
            return {}

        async def drain_fills(self):
            raise KeyError("maker_orders")

        async def earnings(self, day):
            return {}

        async def reward_percentages(self):
            return {"0xc1": 12.5}

    assert asyncio.run(cli._check_account_reads(Exchange())) is False
    out = capsys.readouterr().out
    assert "open orders: 0 open" in out
    assert "settled positions: 0 markets to redeem" in out
    assert "account trades (fill feed): FAILED (KeyError" in out
    assert "rewards paid" in out
    assert "live reward share: readable (1 markets earning now)" in out


def test_a_crashed_run_restarts_by_itself(tmp_path, monkeypatch):
    from pmm.bot import Bot

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "RESTART_SECONDS", 0)
    client = FakeClient({YES: book(bids=(("0.49", 30),), asks=(("0.51", 30),))}, [reward_market()])
    monkeypatch.setattr(cli, "_public_client", lambda: client)
    original, runs = Bot.run, []

    async def flaky(self, max_steps=None):
        runs.append(1)
        if len(runs) == 1:
            raise RuntimeError("unexpected")
        return await original(self, max_steps=max_steps)

    monkeypatch.setattr(Bot, "run", flaky)
    (tmp_path / "config.toml").write_text('[runtime]\nrefresh_seconds = 0\njournal_path = "data/j.sqlite"\n')
    assert cli.main(["run", "--steps", "2"]) == 0
    assert len(runs) == 2


def test_status_shows_today_at_a_glance(tmp_path, capsys):
    import time

    from tests.fakes import CID, market

    path = tmp_path / "j.sqlite"
    j = Journal(path)
    j.market(market())
    now = time.time()
    j.equity(now - 60, 43.0, 0.0)
    j.equity(now - 5, 33.6, 9.0)
    j.snapshot(now - 5, CID, mid=0.5, bid=0.48, ask=0.52, est_daily=4.2, yes=20.0, no=0.0)
    j.reward_share(now - 5, CID, 3.0, 50.0, 100.0)
    j.close()
    (tmp_path / "config.toml").write_text("[risk]\nmax_daily_loss_usd = 5\n")
    assert cli.main(["--config", str(tmp_path / "config.toml"), "status", "--journal", str(path)]) == 0
    out = capsys.readouterr().out
    assert "running" in out and "$43.00 -> $42.60" in out and "stops it at $38.00" in out
    assert "quotes 0.48 / 0.52" in out and "Polymarket's live reward share 3.00%" in out


def test_keep_awake_is_harmless_where_it_does_nothing(monkeypatch):
    from pmm import awake

    monkeypatch.setattr(awake.sys, "platform", "linux")
    with awake.keep_awake() as how:
        assert how == "off"
    started = []

    class Proc:
        def __init__(self, args):
            started.append(args[0])

        def terminate(self):
            started.append("stopped")

    monkeypatch.setattr(awake.sys, "platform", "darwin")
    monkeypatch.setattr(awake.subprocess, "Popen", Proc)
    with awake.keep_awake() as how:
        assert how == "caffeinate"
    assert started == ["caffeinate", "stopped"]


def test_a_second_bot_on_the_same_journal_is_refused(tmp_path, monkeypatch, capsys):
    from pmm.runlock import run_lock

    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.toml").write_text('[runtime]\nrefresh_seconds = 0\njournal_path = "data/j.sqlite"\n')
    first = run_lock("data/paper-j.sqlite")  # a bot already running with this journal
    try:
        assert cli.main(["run", "--steps", "1"]) == 2
        assert "already running" in capsys.readouterr().out
    finally:
        first.close()
    client = FakeClient({YES: book(bids=(("0.49", 30),), asks=(("0.51", 30),))}, [reward_market()])
    monkeypatch.setattr(cli, "_public_client", lambda: client)
    assert cli.main(["run", "--steps", "1"]) == 0  # free again once the first one stopped


def test_clock_skew_compares_with_polymarket_time(monkeypatch):
    import time
    from types import SimpleNamespace

    import httpx

    monkeypatch.setattr(httpx, "get", lambda url, timeout: SimpleNamespace(text=str(int(time.time()) - 60)))
    assert 59 < cli.clock_skew() < 62


def test_a_leftover_stop_file_is_named_instead_of_a_silent_exit(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "STOP").write_text("")
    assert cli.main(["run", "--steps", "1"]) == 2
    assert "delete it to run" in capsys.readouterr().out
