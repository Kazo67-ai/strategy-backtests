"""Side scanner for a paper run: watch the markets on its own and check the bot against them.

Run next to ``pmm run``, pointing at the bot's journal:

    PYTHONPATH=. python research/watch.py --config data/i/config.toml --journal data/i/paper-journal.sqlite \
        --out data/i/watch.sqlite
    PYTHONPATH=. python research/watch.py --report --journal data/i/paper-journal.sqlite --out data/i/watch.sqlite

It records, independently of the bot:

* the real book every 15 s for the markets the bot quotes, the ones it left in the last
  hour, and the scanner's own top picks (mid, top of book, everyone else's reward score);
* the real taker prints of the same markets, once a minute;
* its own selector scan every 5 min, without the bot's head start for markets it holds.

The report answers three questions:

1. Pauses and guard pulls: did the price keep going (the pause saved money) or come back
   (the pause only cost rewards)? Which prints would have hit our last quotes meanwhile?
2. Swaps and drops: was the market the bot left really jumpy afterwards?
3. Selection: how far was the bot's set from the scanner's best set at each scan?
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path

from pmm.config import load_settings
from pmm.exchange import fetch_books
from pmm.fills import print_from_trade
from pmm.models import MarketInfo
from pmm.rewards import adjusted_mid, competitor_scores, estimated_share, order_score
from pmm.selector import RewardSmoother, market_from_reward, scan, tagged_condition_ids

log = logging.getLogger("watch")
SAMPLE_SECONDS = 15
PRINT_SECONDS = 60
SCAN_SECONDS = 300
LEFT_WATCH_SECONDS = 3600  # keep watching a market this long after the bot left it
TOP_PICKS = 6

SCHEMA = """
CREATE TABLE IF NOT EXISTS markets (cid TEXT PRIMARY KEY, question TEXT, yes_asset TEXT, no_asset TEXT,
    min_size REAL, max_spread REAL, daily_rate REAL, event_id TEXT);
CREATE TABLE IF NOT EXISTS samples (ts REAL, cid TEXT, mid REAL, best_bid REAL, best_ask REAL,
    q_one REAL, q_two REAL, role TEXT);
CREATE TABLE IF NOT EXISTS prints (ts REAL, cid TEXT, yes_price REAL, direction INTEGER, size REAL,
    key TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS scans (ts REAL, rank INTEGER, cid TEXT, expected_daily REAL, net_daily REAL,
    share REAL, chosen INTEGER, reasons TEXT);
"""


class Watcher:
    def __init__(self, settings, client, bot_journal: Path, out: Path) -> None:
        self.s = settings
        self.client = client
        self.bot = bot_journal
        self.db = sqlite3.connect(str(out), timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")  # status checks and reports read while we write
        self.db.executescript(SCHEMA)
        self.known: dict[str, MarketInfo] = {}
        self.picks: list[str] = []
        self.smoother = RewardSmoother(settings.selection.smooth_scans)
        self._tagged: tuple[float, frozenset[str]] | None = None
        self._seen_prints: set[str] = {k for (k,) in self.db.execute("SELECT key FROM prints")}

    # --- what to watch ------------------------------------------------------------

    def bot_markets(self, now: float) -> tuple[set[str], set[str]]:
        """(markets the bot quotes now, markets it left within the last hour)."""
        try:
            con = sqlite3.connect(f"file:{self.bot}?mode=ro", uri=True)
            quoting = {
                c
                for (c,) in con.execute(
                    "SELECT DISTINCT condition_id FROM snapshots WHERE ts > ?", (now - 60,)
                )
            }
            left = {
                c
                for (c,) in con.execute(
                    "SELECT DISTINCT condition_id FROM events WHERE kind IN ('dropped', 'stuck', 'exited') AND ts > ?",
                    (now - LEFT_WATCH_SECONDS,),
                )
                if c
            }
            con.close()
        except sqlite3.Error as error:
            log.warning("bot journal not readable yet: %s", error)
            return set(), set()
        return quoting, left - quoting

    async def refresh_listing(self) -> None:
        """Every market the bot could pick: the largest pools and the newest (as the selector scans)."""
        sel = self.s.selection
        listings = [("rate_per_day", sel.scan_limit)]
        if sel.snipe_enabled:
            listings += [("created_at", sel.snipe_scan), ("start_date", sel.snipe_scan)]
        for order_by, limit in listings:
            await self._collect(order_by, limit)
        self.db.commit()

    async def _collect(self, order_by: str, limit: int) -> None:
        now = datetime.now(UTC)
        seen = 0
        async for rm in self.client.list_reward_markets(
            order_by=order_by, sort_direction="DESC", page_size=min(500, limit)
        ).iter_items():
            seen += 1
            if seen > limit:
                break
            market = market_from_reward(rm, now)
            if market is not None:
                self._remember(market)

    def _remember(self, market: MarketInfo) -> None:
        if market.condition_id not in self.known:
            self.db.execute(
                "INSERT OR REPLACE INTO markets VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    market.condition_id,
                    market.question,
                    market.yes_asset,
                    market.no_asset,
                    float(market.reward_min_size),
                    float(market.reward_max_spread),
                    float(market.daily_rate),
                    market.event_id,
                ),
            )
        self.known[market.condition_id] = market

    # --- loops --------------------------------------------------------------------

    async def scan_once(self) -> None:
        await self.refresh_listing()
        now_ts = time.time()
        if self._tagged is None or now_ts - self._tagged[0] > 3600:
            self._tagged = (now_ts, await tagged_condition_ids(self.client, self.s))
        chosen, evaluated = await scan(
            self.client,
            self.s,
            self.s.capital.paper_cash,
            smoother=self.smoother,
            excluded_tagged=self._tagged[1],
        )
        picked = {c.market.condition_id for c in chosen}
        priced = sorted((c for c in evaluated if c.mid is not None), key=lambda c: c.net_daily, reverse=True)
        for rank, c in enumerate(priced, 1):  # all of them, so the bot's set can be priced too
            if c.market.condition_id not in self.known:  # e.g. a pool created since the listing
                self._remember(c.market)
            self.db.execute(
                "INSERT INTO scans VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    now_ts,
                    rank,
                    c.market.condition_id,
                    c.expected_daily,
                    c.net_daily,
                    c.share,
                    int(c.market.condition_id in picked),
                    "; ".join(c.reasons),
                ),
            )
        self.db.commit()
        eligible = [c.market.condition_id for c in priced if c.eligible]
        self.picks = list(dict.fromkeys([*picked, *eligible]))[:TOP_PICKS]
        log.info("scan: %d priced, chose %d", len(priced), len(picked))

    async def scan_loop(self) -> None:
        while True:
            try:
                await self.scan_once()
            except Exception as error:
                log.warning("scan failed: %s", error)
            await asyncio.sleep(SCAN_SECONDS)

    def watch_set(self, now: float) -> dict[str, str]:
        quoting, left = self.bot_markets(now)
        roles = {c: "pick" for c in self.picks}
        roles.update({c: "left" for c in left})
        roles.update({c: "bot" for c in quoting})
        return {c: r for c, r in roles.items() if c in self.known}

    async def sample(self, roles: dict[str, str]) -> None:
        now = time.time()
        markets = [self.known[c] for c in roles]
        books = await fetch_books(self.client, [m.yes_asset for m in markets])
        for m in markets:
            book = books.get(m.yes_asset)
            if book is None:
                continue
            mid = adjusted_mid(book, m.reward_min_size)
            q_one, q_two = competitor_scores(book, m, mid) if mid is not None else (None, None)
            self.db.execute(
                "INSERT INTO samples VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    now,
                    m.condition_id,
                    float(mid) if mid is not None else None,
                    float(book.best_bid) if book.best_bid is not None else None,
                    float(book.best_ask) if book.best_ask is not None else None,
                    q_one,
                    q_two,
                    roles[m.condition_id],
                ),
            )
        self.db.commit()

    async def poll_prints(self, roles: dict[str, str]) -> None:
        for cid in roles:
            m = self.known[cid]
            try:
                page = await self.client.list_trades(
                    condition_id=cid, taker_only=True, page_size=100
                ).first_page()
            except Exception as error:
                log.debug("prints failed for %s: %s", cid, error)
                continue
            for t in page.items:
                key = f"{t.transaction_hash}:{t.asset_id}:{t.price}:{t.size}:{t.side}"
                if key in self._seen_prints:
                    continue
                self._seen_prints.add(key)
                p = print_from_trade(
                    asset_id=str(t.asset_id),
                    side=t.side,
                    price=float(t.price),
                    size=float(t.size),
                    ts=t.timestamp.timestamp(),
                    yes_asset=m.yes_asset,
                )
                self.db.execute(
                    "INSERT OR IGNORE INTO prints VALUES (?, ?, ?, ?, ?, ?)",
                    (p.ts, cid, p.yes_price, p.direction, p.size, key),
                )
        self.db.commit()

    async def run(self) -> None:
        await self.refresh_listing()
        scanner = asyncio.create_task(self.scan_loop())
        last_prints = 0.0
        try:
            while True:
                started = time.time()
                roles = self.watch_set(started)
                try:
                    if roles:
                        await self.sample(roles)
                        if started - last_prints >= PRINT_SECONDS:
                            await self.poll_prints(roles)
                            last_prints = started
                except Exception as error:
                    log.warning("sample failed: %s", error)
                await asyncio.sleep(max(1.0, SAMPLE_SECONDS - (time.time() - started)))
        finally:
            scanner.cancel()


# --- report -------------------------------------------------------------------------


def _mid_at(db: sqlite3.Connection, cid: str, ts: float, after: bool = True) -> float | None:
    if after:
        row = db.execute(
            "SELECT mid FROM samples WHERE cid = ? AND ts >= ? AND mid IS NOT NULL ORDER BY ts LIMIT 1",
            (cid, ts),
        ).fetchone()
    else:
        row = db.execute(
            "SELECT mid FROM samples WHERE cid = ? AND ts <= ? AND mid IS NOT NULL ORDER BY ts DESC LIMIT 1",
            (cid, ts),
        ).fetchone()
    return row[0] if row else None


def _range(db: sqlite3.Connection, cid: str, start: float, end: float) -> tuple[float | None, int]:
    """(high - low of the mid, number of 15-s samples) between two times."""
    row = db.execute(
        "SELECT MAX(mid) - MIN(mid), COUNT(*) FROM samples WHERE cid = ? AND ts BETWEEN ? AND ? AND mid IS NOT NULL",
        (cid, start, end),
    ).fetchone()
    return row[0], row[1]


def _jumpy_spells(
    db: sqlite3.Connection, cid: str, start: float, end: float, limit: float, window: float
) -> int:
    """How often the mid covered ``limit`` within ``window`` seconds (the bot's pause rule)."""
    rows = db.execute(
        "SELECT ts, mid FROM samples WHERE cid = ? AND ts BETWEEN ? AND ? AND mid IS NOT NULL ORDER BY ts",
        (cid, start, end),
    ).fetchall()
    spells, cool_until = 0, 0.0
    for i, (ts, mid) in enumerate(rows):
        if ts < cool_until:
            continue
        recent = [m for t, m in rows[: i + 1] if ts - t <= window]
        if max(recent) - min(recent) >= limit - 1e-9:
            spells += 1
            cool_until = ts + 600
    return spells


def report(bot_journal: Path, out: Path, vol_limit: float = 0.03) -> None:
    db = sqlite3.connect(str(out))
    db.execute(f"ATTACH DATABASE 'file:{bot_journal}?mode=ro' AS bot")
    q = dict(db.execute("SELECT cid, question FROM markets"))
    q.update(dict(db.execute("SELECT condition_id, question FROM bot.markets")))
    name = lambda cid: (q.get(cid) or cid)[:52]  # noqa: E731
    first, last = db.execute("SELECT MIN(ts), MAX(ts) FROM samples").fetchone()
    if first is None:
        print("no samples yet")
        return
    print(
        f"watch window {datetime.fromtimestamp(first, UTC):%H:%M}-{datetime.fromtimestamp(last, UTC):%H:%M} UTC"
    )

    # 1. pauses: was the move real, and what would we have been filled at?
    print(
        "\n1. Pauses and guard pulls (mid from the side scanner; fills = prints that reached our last quotes)"
    )
    events = db.execute(
        "SELECT ts, kind, condition_id, detail FROM bot.events WHERE kind IN ('pause', 'guard') AND ts >= ? ORDER BY ts",
        (first,),
    ).fetchall()
    saved = lost = 0.0
    for ts, kind, cid, _detail in events:
        resume = db.execute(
            "SELECT MIN(ts) FROM bot.events WHERE condition_id = ? AND kind IN ('resume', 'exited', 'stuck') AND ts > ?",
            (cid, ts),
        ).fetchone()[0] or min(ts + 600, last)
        quote = db.execute(
            "SELECT bid, ask, est_daily FROM bot.snapshots WHERE condition_id = ? AND ts <= ? AND (bid IS NOT NULL OR ask IS NOT NULL) "
            "ORDER BY ts DESC LIMIT 1",
            (cid, ts),
        ).fetchone()
        before = _mid_at(db, cid, ts - 30, after=True)
        at_end = _mid_at(db, cid, resume, after=False)
        later = _mid_at(db, cid, resume + 600)
        hi_lo, _ = _range(db, cid, ts, resume)
        fills, markout = 0, 0.0
        if quote is not None:
            bid, ask, est = quote
            for _ts, price, direction, _size in db.execute(
                "SELECT ts, yes_price, direction, size FROM prints WHERE cid = ? AND ts BETWEEN ? AND ?",
                (cid, ts, resume),
            ):
                for side, level in (("bid", bid), ("ask", ask)):
                    if level is None:
                        continue
                    hit = (
                        direction < 0 and price <= level
                        if side == "bid"
                        else direction > 0 and price >= level
                    )
                    if hit:
                        fills += 1
                        ref = later if later is not None else at_end
                        if ref is not None:  # what the fill was worth 10 min after the pause
                            markout += (ref - level) * 20 if side == "bid" else (level - ref) * 20
            reward_cost = (est or 0.0) * (resume - ts) / 86400
        else:
            reward_cost = 0.0
        lost += reward_cost
        saved += -markout if markout < 0 else 0.0
        fmt = lambda v: f"{v:.3f}" if v is not None else "  -  "  # noqa: E731
        print(
            f"  {datetime.fromtimestamp(ts, UTC):%H:%M:%S} {kind:5} {name(cid):52} mid {fmt(before)} -> {fmt(at_end)}"
            f" -> {fmt(later)} (+10m) range {fmt(hi_lo)} | would-fill {fills} ({markout:+.2f}$) | lost rewards ${reward_cost:.3f}"
        )
    print(f"  total: fills avoided worth ${saved:.2f} of losses, rewards given up ${lost:.2f}")

    # 2. swaps and drops: was the market really bad after we left?
    print("\n2. Markets the bot left (next 60 min, from the side scanner)")
    for ts, kind, cid, detail in db.execute(
        "SELECT ts, kind, condition_id, detail FROM bot.events WHERE kind IN ('stuck', 'dropped') AND ts >= ? ORDER BY ts",
        (first,),
    ).fetchall():
        hi_lo, n = _range(db, cid, ts, ts + 3600)
        spells = _jumpy_spells(db, cid, ts, ts + 3600, vol_limit, 120)
        rng = f"{hi_lo:.3f}" if hi_lo is not None else "-"
        print(
            f"  {datetime.fromtimestamp(ts, UTC):%H:%M} {kind:7} {name(cid):52} range {rng} over {n} samples,"
            f" {spells} pause-worthy spells | {detail[:40]}"
        )

    # 3. selection: the scanner's best set against the bot's set
    print("\n3. Selection: scanner's best set vs the bot's set (scanner's net $/day estimates)")
    for (ts,) in db.execute("SELECT DISTINCT ts FROM scans ORDER BY ts").fetchall():
        rows = db.execute("SELECT cid, net_daily, chosen, reasons FROM scans WHERE ts = ?", (ts,)).fetchall()
        est = {cid: net for cid, net, _, _ in rows}
        best = [cid for cid, _, chosen, _ in rows if chosen]
        held = {
            c
            for (c,) in db.execute(
                "SELECT DISTINCT condition_id FROM bot.snapshots WHERE ts BETWEEN ? AND ?", (ts - 30, ts + 30)
            )
        }
        best_sum = sum(est[c] for c in best)
        held_sum = sum(est.get(c, 0.0) for c in held)
        unknown = [c for c in held if c not in est]
        overlap = len(set(best) & held)
        print(
            f"  {datetime.fromtimestamp(ts, UTC):%H:%M} scanner best ${best_sum:6.2f}/day ({len(best)} mkts)"
            f" | bot set ${held_sum:6.2f}/day ({len(held)} mkts, {len(unknown)} unpriced) | overlap {overlap}"
        )
        for c in best:
            if c not in held:
                spells = _jumpy_spells(db, c, ts, ts + 1800, vol_limit, 120)
                print(
                    f"      not held: {name(c)} ${est[c]:.2f}/day, {spells} pause-worthy spells in the next 30 min"
                )


def _paid_rate(db: sqlite3.Connection, cid: str, start: float, end: float, band_fraction: float = 0.6):
    """What a standard two-sided quote would have earned, $/day, from the competition the
    scanner actually saw between ``start`` and ``end`` (not the snapshot at pick time).

    Passes where the mid covered 3c within 2 min count as paused (zero), like the bot.
    Returns (rate, samples) or (None, 0) without samples.
    """
    m = db.execute("SELECT max_spread, min_size, daily_rate FROM markets WHERE cid = ?", (cid,)).fetchone()
    if m is None:
        return None, 0
    v, size, rate = m
    mine = order_score(v, v * band_fraction, size)
    rows = db.execute(
        "SELECT ts, mid, q_one, q_two FROM samples WHERE cid = ? AND ts BETWEEN ? AND ? AND mid IS NOT NULL "
        "ORDER BY ts",
        (cid, start, end),
    ).fetchall()
    if not rows:
        return None, 0
    total, cool_until = 0.0, 0.0
    for i, (ts, mid, q1, q2) in enumerate(rows):
        recent = [r[1] for r in rows[: i + 1] if ts - r[0] <= 120]
        if max(recent) - min(recent) >= 0.03 - 1e-9:
            cool_until = ts + 600
        if ts < cool_until:
            continue
        total += estimated_share((mine, mine), (q1 or 0.0, q2 or 0.0), mid) * rate
    return total / len(rows), len(rows)


def _bot_rate(db: sqlite3.Connection, cids: set[str], start: float, end: float) -> float:
    """The bot's own $/day estimate for ``cids`` between two times: each pass's estimate
    held until the next pass (at most 30 s), summed over markets, divided by the period."""
    total = 0.0
    for cid in cids:
        rows = db.execute(
            "SELECT ts, est_daily FROM bot.snapshots WHERE condition_id = ? AND ts BETWEEN ? AND ? ORDER BY ts",
            (cid, start, end),
        ).fetchall()
        total += sum(
            (est or 0.0) * min(nxt - ts, 30.0) for (ts, est), (nxt, _) in zip(rows, rows[1:], strict=False)
        )
    return total / (end - start) if end > start else 0.0


def paid_report(bot_journal: Path, out: Path) -> None:
    """Switching, judged afterwards: what the bot's set and the scanner's picks would have
    paid over the 30 minutes after each scan, from the competition that actually showed up."""
    db = sqlite3.connect(str(out), timeout=30)
    db.execute(f"ATTACH DATABASE 'file:{bot_journal}?mode=ro' AS bot")
    q = dict(db.execute("SELECT cid, question FROM markets"))
    last = db.execute("SELECT MAX(ts) FROM samples").fetchone()[0] or 0.0
    print("\n4. What each set actually paid in the 30 min after a scan (standard quote, real competition)")
    totals = {"picked": [0.0, 0.0], "bot": [0.0, 0.0]}
    for (ts,) in db.execute("SELECT DISTINCT ts FROM scans ORDER BY ts").fetchall():
        end = min(ts + 1800, last)
        if end - ts < 600:
            continue  # not enough time after this scan yet
        picked = {
            c: e
            for c, e, chosen in db.execute("SELECT cid, net_daily, chosen FROM scans WHERE ts = ?", (ts,))
            if chosen
        }
        held = {
            c
            for (c,) in db.execute(
                "SELECT DISTINCT condition_id FROM bot.snapshots WHERE ts BETWEEN ? AND ?", (ts - 30, ts + 30)
            )
        }
        line = []
        for label, cids in (("picked", set(picked)), ("bot", held)):
            paid = [_paid_rate(db, c, ts, end) for c in cids]
            known = [r for r, n in paid if r is not None]
            total = sum(known)
            if label == "bot":  # the bot's own in-market estimate for these markets, paused passes included
                actual = _bot_rate(db, cids, ts, end)
                extra = f" (bot's own estimate ${actual:.2f})"
            else:
                promised = sum(picked.values())
                extra = f" (promised ${promised:.2f} at the scan)"
            totals[label][0] += total * (end - ts) / 86400
            totals[label][1] += (end - ts) / 86400
            line.append(f"{label} ${total:6.2f}/day{extra}, {len(known)}/{len(cids)} sampled")
        print(f"  {datetime.fromtimestamp(ts, UTC):%H:%M} " + " | ".join(line))
    for label, (earned, days) in totals.items():
        if days:
            print(f"  {label}: average ${earned / days:.2f}/day over the scans above")
    for c in sorted({c for (c,) in db.execute("SELECT cid FROM scans WHERE chosen = 1")}):
        rate, n = _paid_rate(db, c, 0, last)
        if rate is not None:
            print(f"    {(q.get(c) or c)[:60]:60} paid ${rate:6.2f}/day over {n} samples")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, default=Path("config.toml"))
    parser.add_argument("--journal", type=Path, required=True, help="the bot's paper journal")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.report:
        report(args.journal, args.out)
        paid_report(args.journal, args.out)
        return
    settings = load_settings(args.config)

    async def go() -> None:
        from polymarket import AsyncPublicClient

        async with AsyncPublicClient() as client:
            await Watcher(settings, client, args.journal, args.out).run()

    asyncio.run(go())


if __name__ == "__main__":
    main()
