"""The market-making loop.

Three tasks run side by side:

* the quote loop (every ``refresh_seconds``): read books and balances, record fills,
  apply risk rules, then cancel/place the difference between resting and wanted orders;
* the heartbeat (live only, every 4 s): Polymarket's dead-man switch. If the bot dies,
  sleeps or loses internet, Polymarket cancels all its orders within ~10 s;
* the WebSocket guard: watches top-of-book in real time and pulls a market's quotes
  the moment the price jumps, instead of waiting for the next loop.

Slow, cheap infrastructure is fine for this strategy because the bot never races
anyone: it sits inside the reward band, away from the touch, and leaves when the
market starts moving.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import logging
import statistics
import time
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, NamedTuple

from pmm.config import Settings
from pmm.exchange import Exchange
from pmm.journal import Journal
from pmm.models import ONE, ZERO, Fill, Inventory, MarketInfo, Order
from pmm.quoting import build_quotes, pause_exits, reconcile
from pmm.rewards import (
    adjusted_mid,
    competitor_scores,
    estimated_share,
    order_score,
    scoring_mid,
    side_scores,
    strip_orders,
    touch_mid,
)
from pmm.risk import RiskManager
from pmm.selector import (
    RateHistory,
    RewardSmoother,
    no_price,
    reward_terms,
    scan,
    tagged_condition_ids,
)

log = logging.getLogger(__name__)
HEARTBEAT_SECONDS = 4.0
SCORING_CHECK_SECONDS = 300.0
REWARDS_CHECK_SECONDS = 3600.0
EXTERNAL_FLOW_MIN = Decimal(1)  # $: smaller unexplained cash moves are rounding
PICK_WINDOW_SECONDS = 1800.0  # a pick's estimate is compared with the next 30 min quoted
REWARDS_DAYS_BACK = 2  # today (so far) plus this many earlier UTC days, refreshed every hour
MAX_CONSECUTIVE_ERRORS = 5
REDEEM_RETRY_SECONDS = 3600.0  # after a failed (or just sent) redemption, wait this long
TAG_CACHE_SECONDS = 3600.0
TERMS_CHECK_SECONDS = 60.0  # how often the reward terms of quoted markets are re-read
TERMS_CUT_RESCAN = 0.2  # a pool cut by this fraction or more: choose markets again at once
STRIKE_MEMORY_SECONDS = 86400.0  # a stuck strike older than this is forgiven


class GuardRef(NamedTuple):
    """What the guard compares the live feed against for one quoted market."""

    condition_id: str
    mid: Decimal  # everyone else's top-of-book mid when we quoted
    threshold: Decimal  # move that pulls the quotes
    bid: Decimal | None  # everyone else's best bid / ask when we quoted
    ask: Decimal | None
    our_bid: Decimal | None  # our best bid / ask in YES terms
    our_ask: Decimal | None

    def others_mid(self, best_bid: Decimal, best_ask: Decimal) -> Decimal | None:
        """Mid of everyone else's top of book, from a feed that may also show our orders.

        Where our order is the best price the feed can't show what others quote behind
        it, so that side keeps its price from our last pass. This also ignores the
        moment between cancelling and replacing our own quotes.
        """
        bid = best_bid if self.our_bid is None or best_bid > self.our_bid else self.bid
        ask = best_ask if self.our_ask is None or best_ask < self.our_ask else self.ask
        if bid is None or ask is None:
            return None
        return (bid + ask) / 2


class Bot:
    def __init__(
        self,
        settings: Settings,
        exchange: Exchange,
        data_client: Any,
        journal: Journal,
        clock: Callable[[], float] = time.time,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.s = settings
        self.ex = exchange
        self.data = data_client
        self.journal = journal
        self.clock = clock
        self.now = now
        self.risk = RiskManager(settings.risk, settings.selection)
        self.params = settings.quoting.params()
        self.markets: dict[str, MarketInfo] = {}
        self.exiting: dict[str, MarketInfo] = {}
        self.last_inventory: dict[str, Inventory] = {}
        self.last_mid: dict[str, Decimal] = {}  # mid of the previous pass, to price fill edge
        self.last_mark: dict[str, Decimal] = {}  # last value of held shares, for passes without a book
        self._tight: dict[str, tuple[float, Decimal]] = {}  # last tight-book (<= 10c) midpoint per market
        self._settled: dict[str, Decimal] = {}  # what a YES share pays (0 or 1) in settled markets we hold
        self._redeem_after: dict[str, float] = {}  # condition id -> earliest next redemption try
        self._redeemed: set[str] = set()
        self.resting: dict[str, list[Order]] = {}
        # last price we quoted per (asset, side): prices fills that settle after the
        # order already left the book
        self.last_quote: dict[tuple[str, str], Decimal] = {}
        self.quoted_mid: dict[str, GuardRef] = {}  # yes asset -> what the guard watches
        self.guard_fired: dict[str, float] = {}  # condition id -> when the guard last pulled
        self.halted = False
        self.stopping = False
        self._last_select = float("-inf")
        self._last_merge = clock()
        self._last_scoring = clock()
        self._last_rewards = float("-inf")
        self._last_terms = clock()
        self._held_value = ZERO  # value of held shares at the last pass, for the cash cap
        self._errors = 0
        self._scan_task: asyncio.Task | None = None  # a rescan running beside the quote loop
        self._fill_feed_failing = False
        self._fallback_until = float("-inf")  # last pass whose fills were inferred from balances
        self._halt_day: Any = None  # UTC date of the loss-limit halt
        # Whether the balance endpoint leaves out cash locked in our own BUY orders (None until
        # seen): live, it could; equity would then drop by the quotes' cost and halt the bot.
        self._cash_is_net: bool | None = None
        self._cash_sample: tuple[Decimal, Decimal, dict] | None = None
        self._guard_failing = False
        # external cash flows: cash at the last quiet pass and what fills and merges explain since
        self._flow_base: Decimal | None = None
        self._flow_explained = ZERO
        self._last_pass_quiet = False
        # the bot's latest pool-share estimate per market: (capped planning share, uncapped rule)
        self._shares: dict[str, tuple[float, float]] = {}
        self.smoother = RewardSmoother(settings.selection.smooth_scans)
        self.rate_history = RateHistory(settings.selection.rate_stable_scans)
        self._pause_log: dict[str, deque[tuple[float, bool]]] = {}  # per pass: (ts, paused)
        # per pass while quoting both sides: (ts, live reward estimate $/day), for rescans
        self._live_est: dict[str, deque[tuple[float, float]]] = {}
        self._pause_reason: dict[str, str | None] = {}
        # markets we left holding shares too few to sell (under the min order size): not
        # quoted, but still valued, so equity and the daily loss limit stay honest
        self.dust: dict[str, MarketInfo] = {}
        # stuck exclusions survive restarts through the journal
        self._stuck_until: dict[str, float] = journal.load_stuck("market", clock())
        self._stuck_events: dict[str, float] = journal.load_stuck("event", clock())
        self.planned_capital: dict[str, Decimal] = {}  # condition id -> cash chosen for it
        self._asset_info: dict[str, tuple[str, str]] = {}  # asset id -> (condition id, outcome)
        self._known: dict[str, MarketInfo] = {}  # every market we quoted, for fills that come late
        self._tagged: tuple[float, frozenset[str]] | None = None  # (fetched at, excluded-tag ids)
        self._resume_loss_limit()

    def _resume_loss_limit(self) -> None:
        """A restart on the same UTC day keeps that day's starting equity.

        A halt exits the process; a fresh start used to take the current (lower) equity
        as the new day start, so restarting the same day quietly lifted the limit.
        """
        today = self.now().astimezone(UTC).date()
        start = datetime(today.year, today.month, today.day, tzinfo=UTC).timestamp()
        first = self.journal.first_equity_since(start)
        if first is not None:
            first += self.journal.flows_since(start)  # money moved in or out since then
            self.risk.resume_day(today.isoformat(), Decimal(str(first)))
            log.warning("daily loss limit carries on from today's starting equity: $%.2f", first)

    def _check_cash_basis(
        self,
        cash: Decimal,
        locked: Decimal,
        exact: list | None,
        inventories: dict[str, Inventory],
    ) -> None:
        """Decide once whether ``cash()`` leaves out what our resting BUY orders lock.

        Polymarket's docs don't say. Between two passes with no fill and no balance change,
        placing or cancelling orders that lock $L moves the cash by -$L if it is net of
        them, and not at all if it is the full balance.
        """
        held = {c: (inv.yes, inv.no) for c, inv in inventories.items()}
        previous, self._cash_sample = self._cash_sample, (cash, locked, held) if exact == [] else None
        if self._cash_is_net is not None or previous is None or exact != [] or previous[2] != held:
            return
        moved_lock, moved_cash = locked - previous[1], cash - previous[0]
        if abs(moved_lock) < 5:
            return
        if abs(moved_cash + moved_lock) < Decimal("0.5"):
            self._cash_is_net = True
            log.warning(
                "the balance leaves out cash locked in our orders: adding it back for equity and budgets"
            )
        elif abs(moved_cash) < Decimal("0.5"):
            self._cash_is_net = False
            log.info("the balance includes cash locked in our orders")

    def _note_external_flow(self, cash: Decimal, exact: list | None, ts: float) -> None:
        """Let the daily loss limit follow money moved in or out: deposits, withdrawals, payouts.

        Fills and merges explain every other cash change. Judged only between quiet passes
        (no fill this pass or the last) because a live fill's cash can settle a pass after
        it is reported. Without this a withdrawal read as a loss (halt) and a deposit hid one.
        """
        quiet = exact == [] and self._last_pass_quiet
        self._last_pass_quiet = exact == []
        if exact is None:  # fills inferred from balances: their cash is unknown, start over
            self._flow_base, self._flow_explained = None, ZERO
            return
        self._flow_explained += sum((p * q if side == "SELL" else -p * q for _, side, p, q, _ in exact), ZERO)
        if self._flow_base is None:
            self._flow_base, self._flow_explained = cash, ZERO
            return
        if not quiet:
            return
        flow = cash - self._flow_base - self._flow_explained
        self._flow_base, self._flow_explained = cash, ZERO
        if abs(flow) < EXTERNAL_FLOW_MIN:
            return
        self.risk.shift_day_start(flow)
        self.journal.event("external_flow", None, f"{flow:.2f}", ts=ts)
        log.warning(
            "cash moved by $%.2f that no fill or merge explains (deposit, withdrawal or reward payout): "
            "the daily loss limit moves with it",
            flow,
        )

    def _locked_in_orders(self) -> Decimal:
        return sum((o.price * o.size for os in self.resting.values() for o in os if o.side == "BUY"), ZERO)

    def _usable_cash(self, cash: Decimal) -> Decimal:
        """Cash the bot may put to work: all of it, or up to ``capital.max_cash_usd`` of equity.

        Live, the bot sees the whole wallet; with the cap a larger deposit still trades like
        the small account the settings were tested on.
        """
        cap = self.s.capital.max_cash_usd
        if cap <= 0:
            return cash
        return max(ZERO, min(cash, cap - self._held_value))

    # --- market set ----------------------------------------------------------------

    def set_markets(self, markets: list[MarketInfo]) -> None:
        wanted = {m.condition_id: m for m in markets}
        for condition_id, market in self.markets.items():
            if condition_id not in wanted:
                self.exiting[condition_id] = market
        for condition_id, market in wanted.items():
            self._remember_assets(market)
            self.exiting.pop(condition_id, None)
            self.journal.market(market)
            register = getattr(self.ex, "register", None)
            if register is not None:
                register(market)
        self.markets = wanted

    async def select_markets(self) -> None:
        self._last_select = self.clock()
        sel = self.s.selection
        now_ts = self.clock()
        window = sel.paused_window_minutes * 60
        for cid, market in self.markets.items():
            # Paused time over the whole window, not a share of the passes seen so far:
            # one 10-minute cooldown just after joining is not "stuck" (run H swapped out
            # its best earner that way).
            paused = self.paused_seconds(cid)
            if paused > sel.max_paused_fraction * window:
                self._stuck_until[cid] = self._exclude("market", cid, now_ts)
                if market.event_id is not None:
                    until = self._exclude("event", market.event_id, now_ts)
                    previous = self._stuck_events.get(market.event_id, 0.0)
                    self._stuck_events[market.event_id] = max(until, previous)
                minutes = (self._stuck_until[cid] - now_ts) / 60
                self.journal.event(
                    "stuck", cid, f"paused {paused / 60:.0f} of the last {window / 60:.0f} min"
                )
                log.warning(
                    "swapping out %s: paused most of the time (out for %.0f min)",
                    market.question[:60],
                    minutes,
                )
        # Stuck markets stay out for a while, not just one rescan (they were re-picked otherwise).
        self._stuck_until = {c: t for c, t in self._stuck_until.items() if t > now_ts}
        self._stuck_events = {e: t for e, t in self._stuck_events.items() if t > now_ts}
        stuck = frozenset(self._stuck_until)
        # Over the whole window, like the stuck rule: one cooldown just after joining
        # read as a 2% quote share and pushed Yashar to $0.21/day in run J.
        quote_share = {
            cid: 1 - min(1.0, self.paused_seconds(cid) / window)
            for cid, samples in self._pause_log.items()
            if len(samples) >= 30
        }
        incumbents = frozenset(self.markets)
        realized = self.realized_daily(now_ts)
        try:
            # Tags rarely change: refresh the excluded-tag market list once an hour.
            if self._tagged is None or now_ts - self._tagged[0] > TAG_CACHE_SECONDS:
                self._tagged = (now_ts, await tagged_condition_ids(self.data, self.s))
            chosen, evaluated = await scan(
                self.data,
                self.s,
                self._usable_cash(
                    await self.ex.cash() + (self._locked_in_orders() if self._cash_is_net else ZERO)
                ),
                self.now(),
                smoother=self.smoother,
                rates=self.rate_history,
                incumbents=incumbents - stuck,
                exclude=stuck,
                exclude_events=frozenset(self._stuck_events),
                quote_share=quote_share,
                realized=realized,
                newcomer_factor=self._newcomer_factor(now_ts),
                excluded_tagged=self._tagged[1],
                own_orders=self.ex.open_orders if self.ex.live else None,
            )
        except Exception as error:
            log.warning("market scan failed, keeping current markets: %s", error)
            return
        if not chosen:
            log.warning("no market passes the filters right now; nothing to quote")
        # Say why each market we were quoting is being dropped (debugs market flipping).
        kept = {c.market.condition_id for c in chosen}
        for c in evaluated:
            cid = c.market.condition_id
            if cid in incumbents and cid not in kept:
                why = "; ".join(c.reasons) or f"outranked (${c.expected_daily:.2f}/day)"
                self.journal.event("dropped", cid, why)
                log.info("dropping %s: %s", c.market.question[:60], why)
        for cid in incumbents - kept - {c.market.condition_id for c in evaluated}:
            why = "not in the reward listing (rewards ended or past the scan limit)"
            self.journal.event("dropped", cid, why)
        for c in chosen:
            log.info(
                "quoting %s | pool $%.0f/day | est. $%.2f/day on $%.0f locked",
                c.market.question[:70],
                c.market.daily_rate,
                c.expected_daily,
                c.capital,
            )
        for c in chosen:  # remember what new picks promised, to learn the newcomer factor
            if c.market.condition_id not in incumbents and c.raw_daily > 0:
                self.journal.event("pick", c.market.condition_id, f"{c.raw_daily:.4f}", ts=now_ts)
        self.planned_capital = {c.market.condition_id: c.capital for c in chosen}
        self.set_markets([c.market for c in chosen])

    def _newcomer_factor(self, now_ts: float) -> float:
        """What markets the bot hasn't quoted yet really pay, as a share of their pick estimate.

        A market wins the ranking when its book looks emptiest, and others turn up after we
        do: over the next 30 min quoted, picks paid 0.29-0.62 of their estimate (r6-r8).
        Learned from the bot's own last 20 picks (median, kept within 0.2-1); until 3 are
        measured, ``selection.newcomer_factor``. 1 turns it off.
        """
        prior = self.s.selection.newcomer_factor
        if prior >= 1:
            return 1.0
        ratios = []
        for ts, cid, detail in self.journal.rows(
            "SELECT ts, condition_id, detail FROM events WHERE kind = 'pick' AND ts <= ? "
            "ORDER BY ts DESC LIMIT 20",
            (now_ts - PICK_WINDOW_SECONDS,),
        ):
            live, n = self.journal.rows(
                "SELECT AVG(est_daily), COUNT(*) FROM snapshots "
                "WHERE condition_id = ? AND ts BETWEEN ? AND ?",
                (cid, ts, ts + PICK_WINDOW_SECONDS),
            )[0]
            promised = float(detail or 0)
            if promised > 0 and n >= 30:
                ratios.append(live / promised)
        if len(ratios) < 3:
            return prior
        return min(1.0, max(0.2, statistics.median(ratios)))

    # --- one quoting pass ----------------------------------------------------------

    async def step(self) -> None:
        ts = self.clock()
        now = self.now()
        # Fills reported since the last pass may belong to a market we already left.
        early = await self._exact_fills()
        for cid in self._late_markets(early, {**self.exiting, **self.markets}):
            self._track_again(cid)
        markets = {**self.exiting, **self.markets}
        dust = {cid: m for cid, m in self.dust.items() if cid not in markets}
        if not markets and not dust:
            if early:  # e.g. fills on assets we never quoted: still on record
                self._journal_exact_fills(early, dict(self.last_mid))
                self.journal.commit()
            return
        books = await self.ex.books([m.yes_asset for m in (*markets.values(), *dust.values())])
        open_orders = await self.ex.open_orders()
        # Live books include our own orders: price everything off what the others quote.
        for market in (*markets.values(), *dust.values()):
            if market.yes_asset in books:
                books[market.yes_asset] = strip_orders(books[market.yes_asset], market, open_orders)
        cash = await self.ex.cash()
        locked = sum((o.price * o.size for o in open_orders if o.side == "BUY"), ZERO)
        inventories: dict[str, Inventory] = {}
        # Markets whose balance read failed this pass: not quoted, but still valued from the last
        # good read. Dropping them counted their shares as $0, and a few failed reads in a row
        # halted the bot on a phantom loss (pre-live audit, 2026-11-10).
        stale: dict[str, Inventory] = {}
        for cid, market in list(markets.items()):
            try:
                inventories[cid] = await self.ex.inventory(market)
            except Exception as error:  # one broken market must not stop the others
                log.warning("skipping %s this pass, balance lookup failed: %s", cid, error)
                del markets[cid]
                if cid in self.last_inventory:
                    stale[cid] = self.last_inventory[cid]

        exact = await self._exact_fills()  # paper fills happen while the books are read
        if early is not None:
            exact = [*early, *(exact or [])]
        if exact is None:
            self._fallback_until = ts
        else:  # the feed reaches back 15 min: skip what the balances already recorded
            exact = [f for f in exact if f[4] > self._fallback_until]
        await self._revive_late_fills(exact, markets, dust, books, inventories, open_orders)
        self._check_cash_basis(cash, locked, exact, inventories)
        if self._cash_is_net:
            cash += locked
        self._note_external_flow(cash, exact, ts)
        resting_mid = dict(self.last_mid)  # the mid while the filled orders were resting
        mids: dict[str, Decimal] = {}
        marks: dict[str, Decimal] = {}  # what held shares are worth (equity, exposure)
        for cid, market in markets.items():
            book = books.get(market.yes_asset)
            mid = adjusted_mid(book, market.reward_min_size) if book else None
            mark = self._mark(cid, book, mid if mid is not None else self.last_mark.get(cid), ts)
            if mark is not None:
                marks[cid] = mark
                self.last_mark[cid] = mark
            if exact is None:  # no exact fill feed: infer fills from balance changes
                self._record_fills(market, inventories[cid], self.last_mid.get(cid, mid), ts)
            else:
                self.last_inventory[cid] = inventories[cid]
            if mid is not None:
                mids[cid] = mid
                self.last_mid[cid] = mid
        if exact:
            self._journal_exact_fills(exact, resting_mid)

        stale_marks = {cid: self.last_mark[cid] for cid in stale if cid in self.last_mark}
        exposure = sum(
            (inv.exposure(marks.get(cid, Decimal("0.5"))) for cid, inv in inventories.items()), ZERO
        ) + sum((stale[cid].exposure(m) for cid, m in stale_marks.items()), ZERO)
        inventory_full = exposure >= self.s.capital.max_total_inventory_usd
        self._held_value = sum(
            (inventories[cid].value(marks[cid]) for cid in markets if cid in marks), ZERO
        ) + sum((stale[cid].value(m) for cid, m in stale_marks.items()), ZERO)
        buy_budget = self._usable_cash(cash) * Decimal(str(1 - self.s.capital.reserve_fraction))
        budgets = self._budgets(buy_budget)

        for cid, market in markets.items():
            book = books.get(market.yes_asset)
            mine = [o for o in open_orders if o.asset_id in (market.yes_asset, market.no_asset)]
            mid = mids.get(cid)
            reason = None
            quiet = self.risk.quiet(now)
            if self.halted:  # the daily loss limit: no buys until 00:00 UTC, held shares still offered
                reason = "daily loss limit reached: only selling held shares until 00:00 UTC"
            elif quiet is not None:
                reason = quiet
            elif book is None or mid is None:
                reason = "no usable order book"
            elif self._no_price(book):
                # Run M: an empty new market (0.01 / 0.99) gave a "mid" of 0.50; we bid 0.47
                # and were filled when traders arrived at 0.21 / 0.27.
                reason = f"no price to quote around (others {book.best_bid} / {book.best_ask})"
            else:
                self.risk.record_mid(cid, float(mid), ts)
                if self.risk.cooling_down(cid, ts):
                    reason = "price moving, cooling down"
                elif self.risk.unconfirmed(cid):
                    reason = "price jumped, checking it holds"
                else:
                    reason = self.risk.blackout(market, now)
            if quiet is None and not self.halted:
                # a planned quiet spell or a halt says nothing about the market: keep it out of the stuck rule
                self._note_pause(cid, ts, reason, market)
            if reason is not None:
                exits = []
                if self.s.risk.exit_during_pause and book is not None:
                    exits = pause_exits(_with_book(market, book), book, inventories[cid])
                if any(o.side == "BUY" for o in mine) or (mine and not exits):
                    self.journal.event("pull", cid, reason)
                    log.info("pulled quotes on %s: %s", market.question[:60], reason)
                if not exits:
                    if mine:
                        await self.ex.cancel_market(market)
                    self.resting[cid] = []
                else:  # held shares keep a sell up, priced so a jump can't make it cheap
                    cancel_ids, to_place = reconcile(exits, mine, book.tick, self.s.quoting.requote_ticks)
                    await self.ex.cancel(cancel_ids)
                    kept = [o for o in mine if o.id not in cancel_ids]
                    for want in to_place:
                        order_id = await self.ex.place(want)
                        if order_id is not None:
                            kept.append(Order(order_id, want.asset_id, want.side, want.price, want.size))
                            log.info(
                                "paused %s, still offering %s held shares at %s",
                                market.question[:50],
                                want.size,
                                want.price,
                            )
                    self.resting[cid] = kept
                self.quoted_mid.pop(market.yes_asset, None)
                self._shares[cid] = (0.0, 0.0)
                await self._finish_exit_if_flat(cid, market, inventories[cid])
                if book is not None and mid is not None:  # keep paused markets visible
                    self.journal.snapshot(
                        ts,
                        cid,
                        mid=float(mid),
                        best_bid=float(book.best_bid) if book.best_bid is not None else None,
                        best_ask=float(book.best_ask) if book.best_ask is not None else None,
                        est_share=0.0,
                        est_daily=0.0,
                        yes=float(inventories[cid].yes),
                        no=float(inventories[cid].no),
                        formula_daily=0.0,
                    )
                continue
            assert book is not None and mid is not None

            market = _with_book(market, book)
            exit_only = cid in self.exiting or inventory_full
            desired = build_quotes(
                market,
                book,
                inventories[cid],
                self._alone_params(market, book, mid, self._params_for(market)),
                budgets.get(cid, ZERO),
                exit_only=exit_only,
            )
            cancel_ids, to_place = reconcile(
                desired, mine, book.tick, self.s.quoting.requote_ticks, min_size=market.reward_min_size
            )
            await self.ex.cancel(cancel_ids)
            kept = [o for o in mine if o.id not in cancel_ids]
            if self.guard_fired.get(cid, float("-inf")) >= ts:  # the guard fired during this pass
                to_place = []
            for want in to_place:
                order_id = await self.ex.place(want)
                if order_id is not None:
                    kept.append(Order(order_id, want.asset_id, want.side, want.price, want.size))
            self.resting[cid] = kept
            for order in kept:
                self.last_quote[(order.asset_id, order.side)] = order.price
            self.quoted_mid[market.yes_asset] = self._guard_ref(market, book, mid, kept)
            self._snapshot(ts, market, book, mid, kept, inventories[cid])

            await self._finish_exit_if_flat(cid, market, inventories[cid])

        inventory_value = self._held_value + await self._dust_value(dust, books)
        self.journal.equity(ts, float(cash), float(inventory_value))
        if self.risk.update_equity(cash + inventory_value, now) and not self.halted:
            log.error("halting: %s; only selling held shares until 00:00 UTC", self.risk.halted_reason)
            self.journal.event("halt", None, self.risk.halted_reason or "")
            self.halted = True
            self._halt_day = now.astimezone(UTC).date()
            await self.ex.cancel_all()  # the next passes put sells for held shares back
        self.journal.commit()

    async def _revive_late_fills(
        self,
        fills: list[tuple[str, str, Decimal, Decimal, float]] | None,
        markets: dict[str, MarketInfo],
        dust: dict[str, MarketInfo],
        books: dict[str, Any],
        inventories: dict[str, Inventory],
        open_orders: list[Order],
    ) -> None:
        """Track a market again when a fill lands after we left it, so it is valued and sold.

        Run N left MetaMask at 15:56:45; at 15:57:30 the trade feed reported a fill on an
        order from before. Nothing tracked the market any more, so the 20 shares counted as
        $0, equity fell $9.80 and the daily loss limit halted the bot; live, the shares
        would also never have been sold.
        """
        for cid in self._late_markets(fills, markets):
            market = self._track_again(cid)
            markets[cid] = market
            dust.pop(cid, None)
            inventories[cid] = await self.ex.inventory(market)
            fresh = await self.ex.books([market.yes_asset])
            if market.yes_asset in fresh:
                books[market.yes_asset] = strip_orders(fresh[market.yes_asset], market, open_orders)

    def _late_markets(
        self, fills: list[tuple[str, str, Decimal, Decimal, float]] | None, tracked: dict[str, MarketInfo]
    ) -> set[str]:
        """Markets we quoted before that got a fill but are no longer tracked."""
        cids = {self._asset_info.get(asset, ("", ""))[0] for asset, *_ in fills or ()}
        return {cid for cid in cids if cid in self._known and cid not in tracked}

    def _track_again(self, cid: str) -> MarketInfo:
        market = self._known[cid]
        self.exiting[cid] = market
        self.dust.pop(cid, None)
        self.journal.event("revived", cid, "late fill after leaving the market")
        log.warning("late fill on %s after leaving it: unwinding it again", market.question[:60])
        return market

    async def _finish_exit_if_flat(self, cid: str, market: MarketInfo, inv: Inventory) -> None:
        """Stop tracking a market we're leaving once nothing sellable is left (paused or not)."""
        if cid not in self.exiting or inv.yes >= market.min_order_size or inv.no >= market.min_order_size:
            return
        await self.ex.cancel_market(market)
        self.exiting.pop(cid, None)
        self.quoted_mid.pop(market.yes_asset, None)
        self.journal.event("exited", cid)
        if inv.yes > 0 or inv.no > 0:
            self.dust[cid] = market

    def _budgets(self, buy_budget: Decimal) -> dict[str, Decimal]:
        """Cash each quoted market may lock in BUY orders.

        Each market gets the capital it was chosen with (+10% for requotes), scaled down if
        the total no longer fits. An equal split starved markets with a large min size into
        one-sided quotes (run G: 57% of passes).
        """
        wanted = {cid: self.planned_capital.get(cid) for cid in self.markets}
        planned = {cid: v * Decimal("1.1") for cid, v in wanted.items() if v}
        total = sum(planned.values(), ZERO)
        scale = min(ONE, buy_budget / total) if total > 0 else ONE
        budgets = {cid: v * scale for cid, v in planned.items()}
        others = [cid for cid in self.markets if cid not in planned]
        if others:
            leftover = max(ZERO, buy_budget - sum(budgets.values(), ZERO))
            budgets.update({cid: leftover / len(others) for cid in others})
        return budgets

    def _remember_assets(self, market: MarketInfo) -> None:
        self._asset_info[market.yes_asset] = (market.condition_id, "YES")
        self._asset_info[market.no_asset] = (market.condition_id, "NO")
        self._known[market.condition_id] = market

    async def _exact_fills(self) -> list[tuple[str, str, Decimal, Decimal, float]] | None:
        """Exact fills from the exchange, or None to fall back to balance inference."""
        drain = getattr(self.ex, "drain_fills", None)
        if drain is None:
            return None
        try:
            fills = await drain()
        except Exception as error:
            # once per failure streak: fills are then inferred from balance changes
            level = logging.DEBUG if self._fill_feed_failing else logging.WARNING
            log.log(level, "fill feed failed, inferring fills from balances: %s", error)
            self._fill_feed_failing = True
            return None
        self._fill_feed_failing = False
        return fills

    def _journal_exact_fills(
        self, fills: list[tuple[str, str, Decimal, Decimal, float]], mids: dict[str, Decimal]
    ) -> None:
        for asset, side, price, size, ts in fills:
            cid, outcome = self._asset_info.get(asset, ("", ""))
            if not cid:
                self.journal.event("unexplained_balance_change", None, f"fill on unknown asset {asset}")
                continue
            # The mid when the trade happened: the trade feed can report it minutes late
            # (run K: a sell at 0.32 was stamped with the 0.45 mid of 5 min later).
            before = self.journal.mid_before(cid, ts)
            mid = Decimal(str(before)) if before is not None else mids.get(cid, self.last_mid.get(cid))
            self.journal.fill(Fill(cid, asset, side, price, size, mid, ts, outcome))
            log.info("fill: %s %s %s @ %s (mid %s)", side, size, outcome, price, mid)
            self._burn(cid, self.clock())

    def _mark(self, cid: str, book: Any, fallback: Decimal | None, ts: float) -> Decimal | None:
        """What held YES shares are worth: the touch midpoint while the book is tight.

        A wider book keeps the last tight midpoint, moved inside the others' bid and ask
        if the market has left it: one order leaving a thin book is not a price move
        (2026-11-08 18:21 read 20 NO bought at 0.81 as -$7.80 through the size-adjusted
        mid), but a bid above the old price is. Never tight while we watched: the mid.
        """
        settled = self._settled.get(cid)
        if settled is not None:  # settled: the shares are worth their payout, not the last price
            return settled
        tight = touch_mid(book)
        if tight is not None:
            self._tight[cid] = (ts, tight)
            return tight
        seen = self._tight.get(cid)
        if seen is None:
            return fallback
        price = seen[1]
        if book is not None and book.best_bid is not None and price < book.best_bid:
            price = book.best_bid
        if book is not None and book.best_ask is not None and price > book.best_ask:
            price = book.best_ask
        return price

    async def _dust_value(self, dust: dict[str, MarketInfo], books: dict[str, Any]) -> Decimal:
        """Mark leftover dust at the current mid; forget it once it's gone (merged, redeemed)."""
        total = ZERO
        for cid, market in dust.items():
            try:
                inv = await self.ex.inventory(market)
            except Exception as error:
                log.debug("dust balance lookup failed for %s: %s", cid, error)
                continue
            if inv.yes <= 0 and inv.no <= 0:
                self.dust.pop(cid, None)
                continue
            book = books.get(market.yes_asset)
            mid = adjusted_mid(book, market.reward_min_size) if book else None
            mark = self._mark(cid, book, mid if mid is not None else self.last_mid.get(cid), self.clock())
            if mark is not None:
                total += inv.value(mark)
        return total

    def _note_pause(self, cid: str, ts: float, reason: str | None, market: MarketInfo) -> None:
        """Record every pass as paused or quoting, and log each pause and resume once."""
        window = self.s.selection.paused_window_minutes * 60
        samples = self._pause_log.setdefault(cid, deque())
        samples.append((ts, reason is not None))
        while samples and ts - samples[0][0] > window:
            samples.popleft()
        before = self._pause_reason.get(cid)
        if reason is not None and before is None:
            self.journal.event("pause", cid, reason)
            log.info("paused %s: %s", market.question[:60], reason)
        elif reason is not None and reason != before:  # e.g. a jump confirmed into a cooldown
            self.journal.event("pause_change", cid, reason)
            log.info("still paused %s: %s", market.question[:60], reason)
        elif reason is None and before is not None:
            self.journal.event("resume", cid, "")
            log.info("resumed %s", market.question[:60])
        self._pause_reason[cid] = reason

    def _exclude(self, kind: str, key: str, now_ts: float) -> float:
        """Record a stuck strike; return when the exclusion ends. Repeats within a day
        double it (run H: a Ben Gurion date market came back after 60 min and stalled again)."""
        sel = self.s.selection
        strikes = self.journal.add_strike(kind, key, now_ts, STRIKE_MEMORY_SECONDS)
        minutes = min(sel.stuck_exclude_minutes * 2 ** (strikes - 1), sel.stuck_exclude_max_minutes)
        until = now_ts + minutes * 60
        self.journal.save_stuck(kind, key, until)
        return until

    def realized_daily(self, now_ts: float) -> dict[str, float]:
        """Average live reward estimate of each market we quoted within ``realized_hours``.

        Scans read thin books in their empty moments: on 2026-11-08 thirteen picks were
        made on $400/day of estimates that read $114/day once quoted (Miami home value
        picked at $60/day, live $4.40), and the bot kept coming back to the same ones.
        """
        hours = self.s.selection.realized_hours
        if hours <= 0:
            return {}
        since = now_ts - hours * 3600
        out = {}
        for cid, samples in self._live_est.items():
            recent = [est for ts, est in samples if ts >= since]
            if len(recent) >= 30:  # five minutes of two-sided quoting
                out[cid] = sum(recent) / len(recent)
        return out

    def paused_seconds(self, cid: str) -> float:
        """Seconds of the recent window this market spent paused (a pass counts until the next)."""
        samples = list(self._pause_log.get(cid, ()))
        return sum(
            min(nxt - ts, 60.0)
            for (ts, paused), (nxt, _) in zip(samples, samples[1:], strict=False)
            if paused
        )

    def paused_fraction(self, cid: str, min_samples: int = 30) -> float:
        """Share of recent passes this market spent paused (0 until there is enough history)."""
        samples = self._pause_log.get(cid)
        if not samples or len(samples) < min_samples:
            return 0.0
        return sum(paused for _, paused in samples) / len(samples)

    def _alone_params(self, market: MarketInfo, book: Any, mid: Decimal, params: Any) -> Any:
        """Quote at ``alone_band_fraction`` when nobody else scores in the band.

        Our share then stays the same at any distance inside the band, so the far edge pays
        about as much and keeps small moves from reaching us. "Alone" means the others'
        score is under a tenth of ours at the far edge (we keep over 90% of the pool).
        """
        alone = self.s.quoting.alone_band_fraction
        if not alone:  # None or 0: off
            return params
        v = float(market.reward_max_spread)
        size = float(max(market.reward_min_size * params.size_multiplier, market.min_order_size))
        ours = order_score(v, v * alone, size)
        q_one, q_two = competitor_scores(book, market, mid)
        if (q_one + q_two) / 2 > 0.1 * ours:
            return params
        return dataclasses.replace(params, band_fraction=alone)

    def _burn(self, cid: str, ts: float) -> None:
        """After a fill, leave the market and its event for ``burn_after_fill_hours``.

        In thin markets the takers who hit us were informed (runs M-Q: 5 of 5 fills lost
        $0.60-4.60 within minutes); staying invites the next one.
        """
        hours = self.s.risk.burn_after_fill_hours
        market = self.markets.get(cid)
        if hours <= 0 or market is None:
            return
        until = ts + hours * 3600
        self._stuck_until[cid] = until
        self.journal.save_stuck("market", cid, until)
        if market.event_id is not None:
            self._stuck_events[market.event_id] = until
            self.journal.save_stuck("event", market.event_id, until)
        self.exiting[cid] = self.markets.pop(cid)
        self.journal.event("burned", cid, f"filled: out for {hours:g} h")
        log.warning("filled in %s: leaving it for %g h", market.question[:60], hours)

    def _params_for(self, market: MarketInfo) -> Any:
        """Per-market distance from the trade tape; less inventory in unmeasured new pools."""
        params = self.params
        if market.band_fraction is not None:
            params = dataclasses.replace(params, band_fraction=market.band_fraction)
        if market.snipe:
            cap = min(params.max_inventory_usd, self.s.selection.snipe_max_inventory_usd)
            params = dataclasses.replace(params, max_inventory_usd=cap)
        return params

    def _record_fills(self, market: MarketInfo, inv: Inventory, mid: Decimal | None, ts: float) -> None:
        """Infer fills from balance changes, priced at the order that must have filled.

        ``mid`` is the midpoint while the order was resting, so the journal's capture is
        the edge we quoted and the markouts show what happened after.
        """
        previous = self.last_inventory.get(market.condition_id)
        self.last_inventory[market.condition_id] = inv
        if previous is None:
            return
        resting = self.resting.get(market.condition_id, [])
        for outcome, asset, delta in (
            ("YES", market.yes_asset, inv.yes - previous.yes),
            ("NO", market.no_asset, inv.no - previous.no),
        ):
            if abs(delta) < Decimal("0.01"):
                continue
            side = "BUY" if delta > 0 else "SELL"
            order = next((o for o in resting if o.asset_id == asset and o.side == side), None)
            price = order.price if order else self.last_quote.get((asset, side))
            if price is None:
                self.journal.event("unexplained_balance_change", market.condition_id, f"{outcome} {delta}")
                continue
            fill = Fill(market.condition_id, asset, side, price, abs(delta), mid, ts, outcome)
            self.journal.fill(fill)
            log.info("fill: %s %s %s @ %s (mid %s)", side, abs(delta), outcome, price, mid)

    def _snapshot(
        self, ts: float, market: MarketInfo, book: Any, mid: Decimal, resting: list[Order], inv: Inventory
    ) -> None:
        at = scoring_mid(book, market, resting, mid)  # Polymarket's midpoint, our orders included
        mine = side_scores(((o.asset_id, o.side, o.price, o.size) for o in resting), market, at)
        others = competitor_scores(book, market, at)  # the book is already without our orders
        share = estimated_share(mine, others, float(at))
        # The published rule without the planning cap (alone = the whole pool): with the
        # capped figure, the live payout tells apart "the cap is too careful" from "the rule
        # as we read it is wrong" (research/minute_report.py found pools empty for hours).
        formula = estimated_share(mine, others, float(at), max_share=1.0)
        self._shares[market.condition_id] = (share, formula)
        bids = [
            o.price if o.asset_id == market.yes_asset else ONE - o.price
            for o in resting
            if (o.side == "BUY") == (o.asset_id == market.yes_asset)
        ]
        asks = [
            o.price if o.asset_id == market.yes_asset else ONE - o.price
            for o in resting
            if (o.side == "BUY") != (o.asset_id == market.yes_asset)
        ]
        if bids and asks:  # two-sided: what quoting this market really earns right now
            live = self._live_est.setdefault(market.condition_id, deque(maxlen=LIVE_EST_SAMPLES))
            live.append((ts, share * float(market.daily_rate)))
        self.journal.snapshot(
            ts,
            market.condition_id,
            mid=float(mid),
            best_bid=float(book.best_bid) if book.best_bid is not None else None,
            best_ask=float(book.best_ask) if book.best_ask is not None else None,
            bid=float(max(bids)) if bids else None,
            ask=float(min(asks)) if asks else None,
            est_share=share,
            est_daily=share * float(market.daily_rate),
            yes=float(inv.yes),
            no=float(inv.no),
            formula_daily=formula * float(market.daily_rate),
        )

    # --- housekeeping --------------------------------------------------------------

    async def adopt_positions(self) -> None:
        """After a restart, unwind shares held in markets the bot is not quoting."""
        held = getattr(self.ex, "held_markets", None)
        if held is None:
            return
        try:
            markets = await held()
        except Exception as error:
            log.warning("could not list held positions: %s", error)
            return
        for market in markets:
            if not self.journal.knows_market(market.condition_id):
                # Not from this bot: the user's own bet, or shares from a run with another
                # journal. Selling it would be a trade nobody asked for.
                log.warning(
                    "leaving the position in %s alone: this bot (journal) never quoted that market",
                    market.question[:70],
                )
                continue
            self._remember_assets(market)
            if market.condition_id not in self.markets:
                self.exiting[market.condition_id] = market
                log.info("unwinding leftover position in %s", market.question[:70])

    async def redeem_settled(self) -> None:
        """Collect the payout of settled markets the bot still holds shares in.

        Settled shares can't be sold any more. They used to stay valued at the last price (a
        lost market's loss never reached the daily loss limit) and winnings waited for a claim
        on the website. Now they are valued at their payout and redeemed. Only markets in
        this journal are touched: other positions on the account are not the bot's.
        """
        settled = getattr(self.ex, "settled", None)
        if settled is None:
            return
        try:
            held = await settled()
        except Exception as error:
            log.warning("could not list settled positions: %s", error)
            return
        now_ts = self.clock()
        for cid, legs in held.items():
            if cid in self._redeemed or not self.journal.knows_market(cid):
                continue
            market = self.markets.get(cid) or self.exiting.get(cid) or self.dust.get(cid)
            if market is not None:
                asset, _, price = legs[0]
                self._settled[cid] = price if asset == market.yes_asset else ONE - price
            if now_ts < self._redeem_after.get(cid, 0.0):
                continue
            first_try = cid not in self._redeem_after
            self._redeem_after[cid] = now_ts + REDEEM_RETRY_SECONDS
            payout = sum((size * price for _, size, price in legs), ZERO)
            name = market.question[:60] if market is not None else cid
            try:
                done = await self.ex.redeem(cid, market)
            except Exception as error:
                log.warning("redeem failed for %s, retrying later: %s", name, error)
                continue
            if not done:
                if first_try:  # retried every hour without repeating this
                    log.warning(
                        "settled but not redeemed: %s pays $%.2f (valued at that). "
                        "If it stays, claim it on polymarket.com",
                        name,
                        payout,
                    )
                continue
            self._redeemed.add(cid)
            self._flow_explained += payout  # the payout lands in cash: not a deposit
            self.journal.event("redeem", cid, f"{payout:.4f}")
            log.info("settled market redeemed: %s paid $%.2f", name, payout)

    async def merge_pairs(self) -> None:
        self._last_merge = self.clock()
        for cid, market in {**self.exiting, **self.markets}.items():
            try:
                merged = await self.ex.merge(market)
            except Exception as error:  # a network blip here used to end the whole run (live only)
                log.warning("merge check failed for %s, retrying next time: %s", market.question[:50], error)
                continue
            if merged <= 0:
                continue
            self.journal.event("merge", cid, str(merged))
            self._flow_explained += merged  # pairs back into cash: not a deposit
            log.info("merged %s YES+NO pairs back into cash", merged)
            previous = self.last_inventory.get(cid)
            if previous is not None:  # a merge is not a fill
                self.last_inventory[cid] = Inventory(previous.yes - merged, previous.no - merged)

    async def check_scoring(self) -> None:
        """Ask Polymarket whether our orders really score; flags model mismatches.

        Every check is journaled per market ("scoring", "<scoring>/<orders>"), so the report
        can show how often our quotes really count, the first thing the live run must answer.
        """
        self._last_scoring = self.clock()
        by_market = {cid: [o.id for o in orders] for cid, orders in self.resting.items() if orders}
        ids = [order_id for order_ids in by_market.values() for order_id in order_ids]
        try:
            scoring = await self.ex.scoring(ids)
        except Exception as error:
            log.warning("scoring check failed: %s", error)
            return
        for cid, order_ids in by_market.items():
            checked = [order_id for order_id in order_ids if order_id in scoring]
            if checked:
                ok = sum(1 for order_id in checked if scoring[order_id])
                self.journal.event("scoring", cid, f"{ok}/{len(checked)}")
        missing = [order_id for order_id, ok in scoring.items() if not ok]
        if missing:
            log.warning("%d of %d resting orders are not scoring rewards", len(missing), len(scoring))
            self.journal.event("not_scoring", None, ",".join(missing))

    async def check_reward_share(self) -> None:
        """Ask Polymarket what share of each market's pool we earn right now (live only).

        The daily payout takes a day to say whether the reward estimate is right; this
        answers within minutes. Each market we have orders in is journaled with
        Polymarket's figure next to the bot's estimate and the uncapped published rule.
        Polymarket's figure is stored as returned (read as a percentage); a market missing
        from its answer counts as 0.
        """
        ask = getattr(self.ex, "reward_percentages", None)
        if ask is None:
            return
        try:
            polymarket = await ask()
        except Exception as error:
            log.warning("live reward share lookup failed: %s", error)
            return
        ts = self.clock()
        for cid, orders in self.resting.items():
            if not orders:
                continue
            real = float(polymarket.get(cid, 0.0))
            est, rule = self._shares.get(cid, (0.0, 0.0))
            self.journal.reward_share(ts, cid, real, est * 100, rule * 100)
            market = self.markets.get(cid) or self.exiting.get(cid) or self._known.get(cid)
            log.info(
                "reward share %s: Polymarket %.2f%% | bot estimate %.1f%% (published rule %.1f%%)",
                market.question[:50] if market else cid[:12],
                real,
                est * 100,
                rule * 100,
            )
        self.journal.commit()

    async def record_rewards(self) -> None:
        """Every hour, store the rewards paid per market for today and the last few UTC days.

        Live only. A day's payout can show up hours after midnight: a single look right at
        00:00 would miss it for good, and the paid-vs-estimated check is the point of the
        first live run.
        """
        earnings = getattr(self.ex, "earnings", None)
        if earnings is None or self.clock() - self._last_rewards < REWARDS_CHECK_SECONDS:
            return
        self._last_rewards = self.clock()
        today = self.now().astimezone(UTC).date()
        for back in range(REWARDS_DAYS_BACK + 1):
            day = (today - timedelta(days=back)).isoformat()
            try:
                paid = await earnings(day)
            except Exception as error:
                log.warning("reward lookup for %s failed, retrying in an hour: %s", day, error)
                return
            for condition_id, amount in paid.items():
                self.journal.reward(day, condition_id, float(amount))
        self.journal.commit()

    async def heartbeat_loop(self) -> None:
        while not self.stopping:
            try:
                await self.ex.heartbeat()
            except Exception as error:
                log.warning("heartbeat failed (orders auto-cancel after ~10 s): %s", error)
            await asyncio.sleep(HEARTBEAT_SECONDS)

    async def guard_loop(self) -> None:
        from polymarket.streams import MarketSpec

        while not self.stopping:
            assets = sorted(self.quoted_mid)
            if not assets:
                await asyncio.sleep(2)
                continue
            handle = None
            try:
                handle = await self.data.subscribe(MarketSpec(asset_ids=assets, custom_feature_enabled=True))
                self._guard_failing = False
                while not self.stopping and sorted(self.quoted_mid) == assets:
                    try:
                        # short: a newly quoted market waits at most this long for its guard
                        event = await asyncio.wait_for(handle.__anext__(), timeout=2)
                    except TimeoutError:
                        continue
                    for asset, best_bid, best_ask in _event_tops(event):
                        await self.on_tick(asset, best_bid, best_ask)
            except StopAsyncIteration:
                pass
            except Exception as error:
                # once per failure streak: a guard that never connects must be visible
                level = logging.DEBUG if self._guard_failing else logging.WARNING
                log.log(level, "websocket guard reconnecting: %s", error)
                self._guard_failing = True
                await asyncio.sleep(5)
            finally:
                if handle is not None:
                    with contextlib.suppress(Exception):
                        await handle.close()

    def _guard_threshold(self, market: MarketInfo, resting: list[Order], mid: Decimal) -> Decimal:
        """How far the mid may move before the guard pulls our quotes.

        A fixed 3c is wider than our quotes once they sit ~2c from the mid, so a fast 2.5c
        move would fill us before the guard reacted. The guard therefore fires when the
        mid has covered ``guard_fraction`` of the way to our nearest order (never less
        than a tick, never more than ``guard_move``).
        """
        cap = Decimal(str(self.s.risk.guard_move))
        distances = []
        for o in resting:
            is_yes = o.asset_id == market.yes_asset
            yes_price = o.price if is_yes else ONE - o.price
            is_bid = (o.side == "BUY") == is_yes
            distance = mid - yes_price if is_bid else yes_price - mid
            if distance > 0:
                distances.append(distance)
        if not distances:
            return cap
        relative = min(distances) * Decimal(str(self.s.risk.guard_fraction))
        return max(market.tick, min(cap, relative))

    def _no_price(self, book: Any) -> bool:
        """A market that never traded and whose book is too wide to say where the price is."""
        return no_price(book, self.s.risk.max_touch_spread)

    def _guard_ref(self, market: MarketInfo, book: Any, mid: Decimal, resting: list[Order]) -> GuardRef:
        """Snapshot of the others' top of book and our quotes, for the guard to compare against."""
        bids, asks = [], []
        for o in resting:
            is_yes = o.asset_id == market.yes_asset
            yes_price = o.price if is_yes else ONE - o.price
            (bids if (o.side == "BUY") == is_yes else asks).append(yes_price)
        raw_mid = book.mid or mid
        return GuardRef(
            market.condition_id,
            raw_mid,
            self._guard_threshold(market, resting, raw_mid),
            book.best_bid,
            book.best_ask,
            max(bids) if bids else None,
            min(asks) if asks else None,
        )

    async def on_tick(self, asset: str, best_bid: Decimal, best_ask: Decimal) -> None:
        ref = self.quoted_mid.get(asset)
        if ref is None:
            return
        mid = ref.others_mid(best_bid, best_ask)
        if mid is None or abs(mid - ref.mid) < ref.threshold:
            return
        condition_id, quoted = ref.condition_id, ref.mid
        market = self.markets.get(condition_id) or self.exiting.get(condition_id)
        self.quoted_mid.pop(asset, None)
        # Pull now, but leave the cooldown to the next pass's size-filtered mid: in thin
        # books a few dust shares flash through the top of book and must not cost 10 min.
        self.guard_fired[condition_id] = self.clock()
        if market is not None:
            cross = getattr(self.ex, "cross_top", None)  # paper: what live would already have filled
            if cross is not None:
                cross(market, best_bid, best_ask)
            try:
                await self.ex.cancel_market(market)
            except Exception as error:  # the price is running: don't leave the quotes up
                log.warning("guard cancel failed (%s), cancelling everything", error)
                await self.ex.cancel_all()
            self.resting[condition_id] = []
        self.journal.event("guard", condition_id, f"mid {quoted} -> {mid}")
        log.warning("guard: price jumped %s -> %s, quotes pulled", quoted, mid)

    # --- main ----------------------------------------------------------------------

    async def refresh_reward_terms(self) -> None:
        """Re-read the pool, minimum size and band of the markets we quote, once a minute.

        Polymarket changes them within minutes and the market scan reads them every 10: on
        2026-11-12 some 630 listed rates changed every 4 minutes, and r13 counted a pool at
        $20/day for the 8 minutes after it was cut to $2 with its minimum size raised from 20
        to 50 shares (our quotes no longer scored at all). Worse terms: choose again now.
        """
        now_ts = self.clock()
        if now_ts - self._last_terms < TERMS_CHECK_SECONDS:
            return
        self._last_terms = now_ts
        for cid, market in list(self.markets.items()):
            try:
                terms = await reward_terms(self.data, market, self.now())
            except Exception as error:
                log.debug("reward terms of %s unavailable: %s", market.question[:50], error)
                continue
            before = (market.daily_rate, market.reward_min_size, market.reward_max_spread)
            if terms is None or terms == before or self.markets.get(cid) is not market:
                continue
            rate, min_size, band = terms
            changed = dataclasses.replace(
                market, daily_rate=rate, reward_min_size=min_size, reward_max_spread=band
            )
            self.markets[cid] = changed
            register = getattr(self.ex, "register", None)
            if register is not None:
                register(changed)
            detail = (
                f"${before[0]:.0f}/day, min {before[1]:.0f}, band {before[2]} -> "
                f"${rate:.0f}/day, min {min_size:.0f}, band {band}"
            )
            self.journal.event("terms", cid, detail)
            log.info("reward terms of %s changed: %s", market.question[:60], detail)
            cut = rate < before[0] * Decimal(str(1 - TERMS_CUT_RESCAN))
            if cut or min_size > before[1] or band < before[2]:
                self._last_select = float("-inf")  # the next loop pass starts a rescan

    async def _rescan(self) -> None:
        """A rescan beside the quote loop: it takes ~45 s (mostly the trade replay), during
        which the loop used to stop requoting and selling."""
        try:
            await self.select_markets()
        except Exception:
            log.exception("market rescan failed, keeping current markets")

    def _resume_after_halt(self) -> None:
        """A new UTC day after a loss-limit halt: quote again.

        Until then the passes keep running in halt mode: no buys, held shares offered at the
        cheapest other seller (a halt used to cancel those too, leaving up to ~$30 of shares
        unmanaged until midnight).
        """
        self.halted = False
        self.risk.clear_halt()
        self.journal.event("resume_after_halt", None, "")
        log.warning("new UTC day: quoting again after yesterday's loss-limit halt")

    async def run(self, max_steps: int | None = None) -> None:
        tasks = []
        if self.ex.live:
            await self.ex.cancel_all()  # start from a clean slate
            await self.adopt_positions()
            await self.redeem_settled()
            if self.s.runtime.heartbeat:
                tasks.append(asyncio.create_task(self.heartbeat_loop()))
        if self.s.runtime.websocket_guard and hasattr(self.data, "subscribe"):
            tasks.append(asyncio.create_task(self.guard_loop()))
        steps = 0
        try:
            while True:
                if self.halted:
                    if not self.s.risk.resume_next_day:
                        break
                    if self.now().astimezone(UTC).date() != self._halt_day:
                        self._resume_after_halt()
                if self.risk.stop_requested():
                    log.info("STOP file found, shutting down")
                    break
                await self.refresh_reward_terms()
                sel = self.s.selection
                every = (
                    min(sel.reselect_minutes, sel.snipe_reselect_minutes)
                    if sel.snipe_enabled
                    else sel.reselect_minutes
                )
                scanning = self._scan_task is not None and not self._scan_task.done()
                if self.clock() - self._last_select >= every * 60 and not scanning and not self.halted:
                    if self.markets or self.exiting:
                        self._scan_task = asyncio.create_task(self._rescan())
                    else:  # nothing to quote yet: wait for the scan
                        await self.select_markets()
                try:
                    await self.step()
                    self._errors = 0
                except Exception as error:
                    self._errors += 1
                    log.exception("step failed (%d in a row)", self._errors)
                    self.journal.event("error", None, repr(error))
                    # A dropped connection (e.g. a proxy recycling it) usually works on the next
                    # try: retry once straight away instead of losing a whole pass.
                    if self._errors == 1 and type(error).__name__ == "TransportError":
                        continue
                    if self._errors >= MAX_CONSECUTIVE_ERRORS:
                        with contextlib.suppress(Exception):
                            await self.ex.cancel_all()
                        await asyncio.sleep(60)
                if self.clock() - self._last_merge >= self.s.runtime.merge_minutes * 60:
                    await self.merge_pairs()
                    if self.ex.live:
                        await self.redeem_settled()
                if self.ex.live and self.clock() - self._last_scoring >= SCORING_CHECK_SECONDS:
                    await self.check_scoring()
                    await self.check_reward_share()
                await self.record_rewards()
                steps += 1
                if max_steps is not None and steps >= max_steps:
                    break
                await asyncio.sleep(self.s.runtime.refresh_seconds)
        finally:
            self.stopping = True
            if self._scan_task is not None:
                tasks.append(self._scan_task)
            for task in tasks:
                task.cancel()
            with contextlib.suppress(Exception):
                await self.ex.cancel_all()
            self.journal.commit()


LIVE_EST_SAMPLES = 2000  # ~5.5 h of 10 s passes


def _with_book(market: MarketInfo, book: Any) -> MarketInfo:
    if market.tick == book.tick and market.min_order_size == book.min_order_size:
        return market
    return dataclasses.replace(market, tick=book.tick, min_order_size=book.min_order_size)


def _event_tops(event: Any) -> list[tuple[str, Decimal, Decimal]]:
    """(asset, best bid, best ask) from a market stream event that carries top of book."""
    payload = getattr(event, "payload", None)
    kind = getattr(event, "type", None)
    if kind == "best_bid_ask" and payload.best_bid is not None and payload.best_ask is not None:
        return [(str(payload.asset_id), payload.best_bid, payload.best_ask)]
    if kind == "price_change":
        return [
            (str(change.asset_id), change.best_bid, change.best_ask)
            for change in payload.price_changes
            if change.best_bid is not None and change.best_ask is not None
        ]
    return []
