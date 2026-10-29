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
