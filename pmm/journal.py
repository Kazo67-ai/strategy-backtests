"""SQLite journal of everything the bot sees and does.

The data is the long-term edge: it tells you which markets actually pay after
adverse selection, and feeds ``pmm report`` and your own tuning.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from pmm.models import Fill, MarketInfo

SCHEMA = """
CREATE TABLE IF NOT EXISTS markets (
    condition_id TEXT PRIMARY KEY, question TEXT, slug TEXT, daily_rate REAL,
    min_size REAL, max_spread REAL, first_seen REAL
);
CREATE TABLE IF NOT EXISTS snapshots (
    ts REAL, condition_id TEXT, mid REAL, best_bid REAL, best_ask REAL,
    bid REAL, ask REAL, est_share REAL, est_daily REAL, yes REAL, no REAL, formula_daily REAL
);
CREATE INDEX IF NOT EXISTS snapshots_market_ts ON snapshots (condition_id, ts);
CREATE TABLE IF NOT EXISTS fills (
    ts REAL, condition_id TEXT, asset_id TEXT, outcome TEXT, side TEXT,
    price REAL, size REAL, mid REAL
);
CREATE TABLE IF NOT EXISTS equity (ts REAL, cash REAL, inventory REAL, equity REAL);
CREATE TABLE IF NOT EXISTS rewards (
    date TEXT, condition_id TEXT, earnings REAL, PRIMARY KEY (date, condition_id)
);
CREATE TABLE IF NOT EXISTS events (ts REAL, kind TEXT, condition_id TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS reward_shares (
    ts REAL, condition_id TEXT, polymarket_pct REAL, est_pct REAL, rule_pct REAL
);
CREATE TABLE IF NOT EXISTS stuck (kind TEXT, key TEXT, until REAL, PRIMARY KEY (kind, key));
CREATE TABLE IF NOT EXISTS strikes (kind TEXT, key TEXT, count INTEGER, last REAL, PRIMARY KEY (kind, key));
"""


class Journal:
    def __init__(self, path: str | Path) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.executescript(SCHEMA)
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(snapshots)")}
        if "formula_daily" not in columns:  # journals written before 2026-11-09
            self.db.execute("ALTER TABLE snapshots ADD COLUMN formula_daily REAL")

    def close(self) -> None:
        self.db.commit()
        self.db.close()

    def market(self, m: MarketInfo) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO markets VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                m.condition_id,
                m.question,
                m.slug,
                float(m.daily_rate),
                float(m.reward_min_size),
                float(m.reward_max_spread),
                time.time(),
            ),
        )

    SNAPSHOT_COLUMNS = (
        "mid", "best_bid", "best_ask", "bid", "ask", "est_share", "est_daily", "yes", "no", "formula_daily"
    )  # fmt: skip

    def snapshot(self, ts: float, condition_id: str, **values: float | None) -> None:
        cols = self.SNAPSHOT_COLUMNS
        marks = ", ".join("?" * (len(cols) + 2))
        self.db.execute(
            f"INSERT INTO snapshots (ts, condition_id, {', '.join(cols)}) VALUES ({marks})",
            (ts, condition_id, *(values.get(c) for c in cols)),
        )

    def fill(self, f: Fill) -> None:
        self.db.execute(
            "INSERT INTO fills VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f.ts,
                f.condition_id,
                f.asset_id,
                f.outcome,
                f.side,
                float(f.price),
                float(f.size),
                None if f.mid is None else float(f.mid),
            ),
        )

    def equity(self, ts: float, cash: float, inventory: float) -> None:
        self.db.execute("INSERT INTO equity VALUES (?, ?, ?, ?)", (ts, cash, inventory, cash + inventory))

    def reward(self, date: str, condition_id: str, earnings: float) -> None:
        self.db.execute("INSERT OR REPLACE INTO rewards VALUES (?, ?, ?)", (date, condition_id, earnings))

    def reward_share(self, ts: float, condition_id: str, polymarket: float, est: float, rule: float) -> None:
        """Polymarket's live share of a market's pool for us, beside the bot's own (in %)."""
        self.db.execute(
            "INSERT INTO reward_shares VALUES (?, ?, ?, ?, ?)", (ts, condition_id, polymarket, est, rule)
        )

    def event(
        self, kind: str, condition_id: str | None = None, detail: str = "", ts: float | None = None
    ) -> None:
        stamp = time.time() if ts is None else ts
        self.db.execute("INSERT INTO events VALUES (?, ?, ?, ?)", (stamp, kind, condition_id, detail))

    def knows_market(self, condition_id: str) -> bool:
        """Has the bot ever quoted this market (with this journal)?"""
        row = self.db.execute("SELECT 1 FROM markets WHERE condition_id = ?", (condition_id,)).fetchone()
        return row is not None

    def flows_since(self, ts: float) -> float:
        """Deposits, withdrawals and payouts recorded since ``ts`` ($, + in, - out)."""
        row = self.db.execute(
            "SELECT SUM(CAST(detail AS REAL)) FROM events WHERE kind = 'external_flow' AND ts >= ?", (ts,)
        ).fetchone()
        return row[0] or 0.0

    def save_stuck(self, kind: str, key: str, until: float) -> None:
        self.db.execute("INSERT OR REPLACE INTO stuck VALUES (?, ?, ?)", (kind, key, until))

    def load_stuck(self, kind: str, now: float) -> dict[str, float]:
        """Exclusions still running, so a restart doesn't forget stuck markets."""
        return dict(self.db.execute("SELECT key, until FROM stuck WHERE kind = ? AND until > ?", (kind, now)))

    def add_strike(self, kind: str, key: str, ts: float, memory: float) -> int:
        """Count one more time this market or event got stuck; strikes older than ``memory`` lapse."""
        row = self.db.execute(
            "SELECT count, last FROM strikes WHERE kind = ? AND key = ?", (kind, key)
        ).fetchone()
        count = row[0] + 1 if row is not None and ts - row[1] < memory else 1
        self.db.execute("INSERT OR REPLACE INTO strikes VALUES (?, ?, ?, ?)", (kind, key, count, ts))
        return count

    def commit(self) -> None:
        self.db.commit()

    # --- readers for reports -------------------------------------------------------

    def rows(self, sql: str, params: tuple = ()) -> list[tuple]:
        return list(self.db.execute(sql, params))

    def mid_before(self, condition_id: str, ts: float) -> float | None:
        """Last recorded mid at or before ``ts`` (the mid while an order that filled then rested)."""
        row = self.db.execute(
            "SELECT mid FROM snapshots WHERE condition_id = ? AND ts <= ? AND mid IS NOT NULL "
            "ORDER BY ts DESC LIMIT 1",
            (condition_id, ts),
        ).fetchone()
        return None if row is None else row[0]

    def first_equity_since(self, ts: float) -> float | None:
        """The first equity reading at or after ``ts`` (today's start, for the loss limit)."""
        row = self.db.execute("SELECT equity FROM equity WHERE ts >= ? ORDER BY ts LIMIT 1", (ts,)).fetchone()
        return None if row is None else row[0]

    def mid_at(self, condition_id: str, ts: float, within: float | None = None) -> float | None:
        """First recorded mid at or after ``ts`` (and no later than ``ts + within``)."""
        end = float("inf") if within is None else ts + within
        row = self.db.execute(
            "SELECT mid FROM snapshots WHERE condition_id = ? AND ts >= ? AND ts <= ? AND mid IS NOT NULL "
            "ORDER BY ts LIMIT 1",
            (condition_id, ts, end),
        ).fetchone()
        return None if row is None else row[0]
