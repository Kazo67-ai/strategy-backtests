"""Find the reward markets where a small account earns the most per dollar locked.

The pool size alone says little: a $200/day market crowded with professional size pays
a $50 quote cents, while a $10/day market nobody bothers with can pay dollars. The
selector prices both: expected $/day = our estimated score share x the daily pool,
divided by the cash our two quotes lock up.
"""

from __future__ import annotations

import dataclasses
import logging
import re
import statistics
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from pmm.config import Settings
from pmm.exchange import fetch_books
from pmm.models import Book, Inventory, MarketInfo, Order
from pmm.quoting import build_quotes, quote_size
from pmm.rewards import (
    MAX_PLANNING_SHARE,
    adjusted_mid,
    competitor_scores,
    estimated_share,
    max_spread_to_price,
    scoring_mid,
    side_scores,
    strip_orders,
)

log = logging.getLogger(__name__)
SNIPE_BOOK_LIMIT = 30  # new pools priced per scan, on top of book_limit
BAND_VETO_MARGIN = 0.25  # $/day a wider band must net above the closest one to replace it


@dataclass
class Candidate:
    market: MarketInfo
    mid: Decimal | None = None
    bid: Decimal | None = None
    ask: Decimal | None = None
    capital: Decimal = Decimal(0)
    share: float = 0.0
    expected_daily: float = 0.0
    competition: float = 0.0
    expected_costs: float = 0.0  # other $/day costs on top of trading P&L (e.g. locked capital)
    reasons: list[str] = field(default_factory=list)
    trading_daily: float | None = None  # replayed trading P&L $/day (negative = cost)
    measured: bool = False  # False: no trade history, trading_daily is the prior
    book: Any = field(default=None, repr=False)  # the book it was priced on
    raw_daily: float = 0.0  # expected_daily before the newcomer factor (what the pick promised)

    @property
    def eligible(self) -> bool:
        return not self.reasons

    @property
    def net_daily(self) -> float:
        return self.expected_daily + (self.trading_daily or 0.0) - self.expected_costs

    @property
    def daily_return(self) -> float:
        return self.net_daily / float(self.capital) if self.capital else 0.0


def _active_rate(configs: Any, now: datetime) -> Decimal:
    total = Decimal(0)
    for config in configs:
        if config.start_date <= now and (config.end_date is None or now <= config.end_date):
            total += Decimal(config.rate_per_day)
    return total


def market_from_reward(reward_market: Any, now: datetime) -> MarketInfo | None:
    """Build a MarketInfo from an SDK ``RewardMarket``; None if it pays nothing now."""
    tokens = list(reward_market.tokens)
    if len(tokens) != 2:
        return None
    if tokens[0].outcome.strip().lower() == "no":
        tokens.reverse()
    rate = _active_rate(reward_market.rewards_config, now)
    if rate <= 0:
        return None
    # Pool age from the market's creation, not its reward period: Polymarket renews most
    # periods at 00:00 UTC (2026-11-11: 1,940 of the top 3,000 "started" that day, Bank of
    # Russia included though it paid the day before), so every renewed pool looked new until
    # 06:00 and skipped the wide-book check (r12 quoted a book 6x the band). A long-listed
    # market given its first pool today is then not sniped: the safe side.
    created = getattr(reward_market, "created_at", None)
    pool_age = None if created is None else (now - created).total_seconds() / 3600
    return MarketInfo(
        condition_id=str(reward_market.condition_id),
        question=reward_market.question,
        yes_asset=str(tokens[0].asset_id),
        no_asset=str(tokens[1].asset_id),
        reward_min_size=Decimal(reward_market.rewards_min_size),
        reward_max_spread=max_spread_to_price(reward_market.rewards_max_spread),
        daily_rate=rate,
        end_date=reward_market.end_date,
        market_id=str(reward_market.market_id),
        slug=reward_market.market_slug,
        one_day_change=Decimal(reward_market.one_day_price_change),
        volume_24h=Decimal(reward_market.volume_24hr),
        pool_age_hours=pool_age,
        event_id=str(getattr(reward_market, "event_id", "") or "") or None,
    )


async def reward_terms(
    client: Any, market: MarketInfo, now: datetime
) -> tuple[Decimal, Decimal, Decimal] | None:
    """One market's reward terms right now: ($/day, minimum size, band). None: not listed."""
    if market.market_id is None:
        return None
    listing = client.list_reward_markets(market_id=int(market.market_id), page_size=100)
    async for reward_market in listing.iter_items():
        if str(reward_market.condition_id) == market.condition_id:
            return (
                _active_rate(reward_market.rewards_config, now),
                Decimal(reward_market.rewards_min_size),
                max_spread_to_price(reward_market.rewards_max_spread),
            )
    return None


def market_from_gamma(market: Any) -> MarketInfo | None:
    """Build a MarketInfo from an SDK gamma ``Market`` (used for positions we hold)."""
    yes, no = market.outcomes.yes, market.outcomes.no
    yes_asset = yes.token_id or yes.position_id
    no_asset = no.token_id or no.position_id
    if market.condition_id is None or yes_asset is None or no_asset is None:
        return None
    rewards = market.rewards
    max_spread = max_spread_to_price(rewards.rewards_max_spread) or Decimal("0.03")
    return MarketInfo(
        condition_id=str(market.condition_id),
        question=market.question or str(market.condition_id),
        yes_asset=str(yes_asset),
        no_asset=str(no_asset),
        reward_min_size=Decimal(rewards.rewards_min_size or 0),
        reward_max_spread=max_spread,
        daily_rate=Decimal(0),
        end_date=market.state.end_date,
        tick=Decimal(market.trading.minimum_tick_size or Decimal("0.01")),
        min_order_size=Decimal(market.trading.minimum_order_size or 5),
        v2=str(market.version or "").lower() == "v2",
        market_id=str(market.id),
        slug=market.slug,
    )


_MONTHS = {
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
    "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}  # fmt: skip
_DATE = re.compile(
    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?"
    r"(?:,?\s+(\d{4}))?\b"
)


def latest_question_date(question: str, now: datetime) -> datetime | None:
    """The latest calendar date named in a question ("on October 26", "Nov 3, 2026").

    Without a year, the year that puts the date closest to ``now`` is assumed.
    """
    latest = None
    for month, day, year in _DATE.findall(question):
        try:
            if year:
                found = datetime(int(year), _MONTHS[month], int(day), tzinfo=UTC)
            else:
                options = [datetime(now.year + k, _MONTHS[month], int(day), tzinfo=UTC) for k in (-1, 0, 1)]
                found = min(options, key=lambda d: abs(d - now))
        except ValueError:  # e.g. "Feb 30"
            continue
        latest = found if latest is None or found > latest else latest
    return latest


def prefilter(market: MarketInfo, yes_price: Decimal | None, settings: Settings, now: datetime) -> list[str]:
    sel = settings.selection
    reasons = []
    question = market.question.lower()
    if market.condition_id in sel.pinned_condition_ids:
        return reasons
    if market.end_date and market.end_date - now < timedelta(hours=sel.min_hours_to_end):
        reasons.append("ends too soon")
    if sel.skip_dates_within_hours > 0:
        named = latest_question_date(market.question, now)
        # The day named is over at its end, so compare against the end of that day.
        if named is not None and named + timedelta(days=1) - now < timedelta(
            hours=sel.skip_dates_within_hours
        ):
            reasons.append(f"question is about {named:%b %d}, already decided or too close")
    if any(word.lower() in question for word in sel.exclude_keywords):
        reasons.append("excluded keyword (fast market)")
    if sel.include_keywords and not any(w.lower() in question for w in sel.include_keywords):
        reasons.append("outside include_keywords")
    if abs(market.one_day_change) > Decimal(str(sel.max_one_day_change)):
        reasons.append(f"moved {market.one_day_change:+.2f} in 24h")
    if yes_price is not None and not sel.min_mid <= float(yes_price) <= sel.max_mid:
        reasons.append(f"price {yes_price} outside {sel.min_mid}-{sel.max_mid}")
    return reasons


def no_price(book: Book, max_spread: float) -> bool:
    """Never traded, and the others' book too wide to say where the price is.

    Wide books in markets that have traded (no makers yet, often at night) still have a
    price; a brand-new market at 0.01 / 0.99 does not, and any quote there is a guess.
    """
    if book.best_bid is None or book.best_ask is None:
        return book.last_trade is None
    return book.last_trade is None and book.best_ask - book.best_bid > Decimal(str(max_spread))


def evaluate(market: MarketInfo, book: Book, settings: Settings, deployable: Decimal) -> Candidate:
    """Price one market for our quote size at the configured band position."""
    market = dataclasses.replace(market, tick=book.tick, min_order_size=book.min_order_size)
    candidate = Candidate(market, book=book)
    if market.reward_max_spread < book.tick:
        candidate.reasons.append("reward band narrower than one tick")
        return candidate
    params = settings.quoting.params()
    desired = build_quotes(market, book, Inventory(), params, buy_budget=Decimal(10**9))
    buys = [o for o in desired if o.side == "BUY"]
    if len(buys) < 2:
        candidate.reasons.append("cannot quote both sides (empty or crossed book)")
        return candidate
    yes_buy = next(o for o in buys if o.asset_id == market.yes_asset)
    no_buy = next(o for o in buys if o.asset_id == market.no_asset)
    mid = adjusted_mid(book, market.reward_min_size)
    assert mid is not None
    candidate.mid = mid
    candidate.bid = yes_buy.price
    candidate.ask = 1 - no_buy.price
    candidate.capital = sum((o.price * o.size for o in buys), Decimal(0))
    at = scoring_mid(book, market, buys, mid)  # Polymarket's midpoint once our quotes rest
    mine = side_scores(((o.asset_id, o.side, o.price, o.size) for o in buys), market, at)
    others = competitor_scores(book, market, at)
    candidate.competition = (others[0] + others[1]) / 2
    candidate.share = estimated_share(mine, others, float(at))
    candidate.expected_daily = candidate.share * float(market.daily_rate)

    width = (book.best_ask - book.best_bid) / market.reward_max_spread
    # A new pool's book is wide because nobody has arrived yet; that is the opportunity.
    if not market.snipe and width > Decimal(str(settings.selection.max_book_width)):
        candidate.reasons.append(f"book {width:.1f}x wider than the reward band")
    # ...but a market with no price at all (never traded, book at 0.01 / 0.99) is a guess, not
    # an opportunity: run M bid 0.47 there and was filled when traders arrived at 0.21 / 0.27.
    wide = settings.selection.max_others_spread
    if wide > 0 and (
        book.best_bid is None or book.best_ask is None or book.best_ask - book.best_bid > Decimal(str(wide))
    ):
        candidate.reasons.append(f"others' book too wide to price ({book.best_bid} / {book.best_ask})")
    if no_price(book, settings.risk.max_touch_spread):
        candidate.reasons.append(f"no price to quote around ({book.best_bid} / {book.best_ask})")
    if candidate.capital > deployable:
        candidate.reasons.append(
            f"needs ${candidate.capital:.0f} for {quote_size(market, params)}-share quotes"
        )
    sel = settings.selection
    if candidate.share > sel.max_share:
        candidate.reasons.append(f"uncontested (our share {candidate.share:.0%})")
    if candidate.share < sel.min_share:
        candidate.reasons.append(f"contested (our share {candidate.share:.0%})")
    if float(market.volume_24h) < sel.min_volume_24h:
        candidate.reasons.append(f"thin trading (${float(market.volume_24h):,.0f} in 24 h)")
    if sel.max_volume_24h and float(market.volume_24h) > sel.max_volume_24h:
        candidate.reasons.append(f"busy (${float(market.volume_24h):,.0f} traded in 24 h)")
    if sel.max_daily_rate and float(market.daily_rate) > sel.max_daily_rate:
        candidate.reasons.append(f"pool ${float(market.daily_rate):.0f}/day above max_daily_rate")
    if candidate.expected_daily < settings.selection.min_expected_daily_reward:
        candidate.reasons.append(
            f"~${candidate.expected_daily:.2f}/day < ${settings.selection.min_expected_daily_reward:.2f}"
        )
    return candidate


def choose(
    candidates: list[Candidate],
    settings: Settings,
    deployable: Decimal,
    incumbents: frozenset[str] = frozenset(),
) -> list[Candidate]:
    """Greedy by return on locked cash, pinned markets first, within the cash we may lock.

    Markets we already quote (``incumbents``) get a ``switch_margin`` head start, so a new
    market has to be clearly better to replace one. Returns nothing when the chosen set's
    rewards cannot reach the daily payout minimum.
    """
    pinned = set(settings.selection.pinned_condition_ids)
    bonus = 1 + settings.selection.switch_margin

    def score(c: Candidate) -> float:
        held = c.market.condition_id in incumbents and c.daily_return > 0
        return c.daily_return * (bonus if held else 1)

    # New pools get a reserved slot only when there are slots to spare: with one market (the
    # 40 EUR config) the reserve took the only slot for a $0.33/day pool, the set fell below
    # the $1 payout minimum and nothing was quoted, while a $23.60/day market passed (2026-11-05).
    reserve = settings.capital.max_markets > settings.selection.snipe_max_markets
    ranked = sorted(
        (c for c in candidates if c.eligible or c.market.condition_id in pinned),
        key=lambda c: (c.market.condition_id not in pinned, not (reserve and c.market.snipe), -score(c)),
    )
    chosen: list[Candidate] = []
    remaining = deployable
    snipes = 0
    per_event: dict[str, int] = {}
    for candidate in ranked:
        if len(chosen) >= settings.capital.max_markets:
            break
        # One news item moves every market of an event: run N/O held MetaMask "by March"
        # and "by June" and one announcement hit both (-$6.80 in each run).
        event = candidate.market.event_id
        if event is not None and per_event.get(event, 0) >= settings.selection.max_markets_per_event:
            continue
        if candidate.market.snipe:
            if snipes >= settings.selection.snipe_max_markets:
                continue
            snipes += 1
        if candidate.capital <= remaining:
            chosen.append(candidate)
            remaining -= candidate.capital
            if event is not None:
                per_event[event] = per_event.get(event, 0) + 1
    # The $1 minimum payout applies to the day's total across markets: a set that earns
    # less is paid nothing, so quoting it would only carry risk.
    total = sum(c.expected_daily for c in chosen)
    if chosen and total < settings.selection.min_total_daily_reward:
        log.info("chosen markets earn ~$%.2f/day in total, below the $1 payout minimum", total)
        return []
    return chosen


async def tagged_condition_ids(client: Any, settings: Settings) -> frozenset[str]:
    """Condition ids of reward markets carrying an excluded tag (e.g. sports).

    Mirrors the main scan: the largest pools by rate plus the newest ones.
    """
    sel = settings.selection
    if not sel.exclude_tag_slugs:
        return frozenset()
    ids: set[str] = set()
    listings = [
        ("rate_per_day", sel.scan_limit),
        ("created_at", sel.snipe_scan),
        ("start_date", sel.snipe_scan),
    ]
    for order_by, limit in listings:
        seen = 0
        listing = client.list_reward_markets(
            tag_slugs=list(sel.exclude_tag_slugs), order_by=order_by, sort_direction="DESC", page_size=500
        )
        async for reward_market in listing.iter_items():
            ids.add(str(reward_market.condition_id))
            seen += 1
            if seen >= limit:
                break
    return frozenset(ids)


def apply_quote_share(candidates: list[Candidate], settings: Settings, quote_share: dict[str, float]) -> None:
    """Scale expected reward by the share of time the market actually quotes.

    A market paused most of the time earns little whatever its pool. Use the bot's own
    history where it has some; otherwise apply the prior to uncontested markets, which on
    real night books spent most of their time paused (thin, jumpy books).
    """
    prior = settings.selection.uncontested_quote_share
    for c in candidates:
        if c.mid is None:
            continue
        share = quote_share.get(c.market.condition_id)
        if share is None and c.share >= MAX_PLANNING_SHARE - 1e-9:
            share = prior
        if share is not None:
            c.expected_daily *= share


class RewardSmoother:
    """Median of each market's last few share estimates: one-scan spikes (up to x7 on
    real books) should not make the bot switch markets.

    The share of the pool is smoothed, not the dollars: Polymarket changes a pool's rate
    within minutes (r13: $27 to $2/day between two scans), and a cut must count at once
    instead of being outvoted by two estimates made at the old rate.
    """

    def __init__(self, scans: int) -> None:
        self.scans = max(1, scans)
        self._history: dict[str, deque[float]] = {}

    def apply(self, candidates: list[Candidate]) -> None:
        for c in candidates:
            if c.mid is None:
                continue
            rate = float(c.market.daily_rate)
            past = self._history.setdefault(c.market.condition_id, deque(maxlen=self.scans))
            past.append(c.expected_daily / rate if rate > 0 else 0.0)
            c.expected_daily = statistics.median(past) * rate


class RateHistory:
    """Every listed pool's rate at the last few scans: a rate counts once it has lasted.

    Polymarket raises a pool for minutes at a time and cuts it again (2026-11-12: about 630
    listed rates changed every 4 minutes). r13 followed such raises through three markets in
    40 minutes: each was picked at $20-27/day and cut to $2 within 3 to 20 minutes, twice
    with the minimum size raised past our quote. A market is therefore valued at its lowest
    rate of the last ``scans`` scans, and one missing from one of them paid nothing then.
    """

    def __init__(self, scans: int) -> None:
        self._past: deque[dict[str, Decimal]] = deque(maxlen=max(1, scans) - 1)

    def floor(self, condition_id: str, rate: Decimal) -> Decimal:
        return min([rate, *(seen.get(condition_id, Decimal(0)) for seen in self._past)])

    def note(self, rates: dict[str, Decimal]) -> None:
        self._past.append(rates)


async def scan(
    client: Any,
    settings: Settings,
    cash: Decimal,
    now: datetime | None = None,
    smoother: RewardSmoother | None = None,
    rates: RateHistory | None = None,
    incumbents: frozenset[str] = frozenset(),
    exclude: frozenset[str] = frozenset(),
    exclude_events: frozenset[str] = frozenset(),
    quote_share: dict[str, float] | None = None,
    excluded_tagged: frozenset[str] | None = None,
    own_orders: list[Order] | Callable[[], Awaitable[list[Order]]] | None = None,
    realized: dict[str, float] | None = None,
    newcomer_factor: float = 1.0,
) -> tuple[list[Candidate], list[Candidate]]:
    """Return (chosen, every evaluated candidate) using live public data."""
    now = now or datetime.now(UTC)
    deployable = cash * Decimal(str(1 - settings.capital.reserve_fraction))
    sel = settings.selection
    pre: list[tuple[MarketInfo, list[str]]] = []
    paginator = client.list_reward_markets(
        order_by="rate_per_day", sort_direction="DESC", page_size=min(500, sel.scan_limit)
    )
    known: set[str] = set()
    listed: dict[str, Decimal] = {}  # every listed pool's rate right now

    async def collect(listing: Any, limit: int) -> None:
        seen = 0
        async for reward_market in listing.iter_items():
            seen += 1
            if seen > limit:
                break
            # Cheap guard against the same market showing up on two pages or listings.
            if str(reward_market.condition_id) in known:
                continue
            known.add(str(reward_market.condition_id))
            market = market_from_reward(reward_market, now)
            if market is None:
                continue
            listed[market.condition_id] = market.daily_rate
            if rates is not None:  # valued at the rate that has lasted; put back before returning
                lasting = rates.floor(market.condition_id, market.daily_rate)
                market = dataclasses.replace(market, daily_rate=lasting)
            age = market.pool_age_hours
            if sel.snipe_enabled and age is not None and age <= sel.snipe_max_age_hours:
                market = dataclasses.replace(market, snipe=True)
            yes_price = next(
                (t.price for t in reward_market.tokens if str(t.asset_id) == market.yes_asset), None
            )
            reasons = prefilter(market, yes_price, settings, now)
            if market.condition_id in tagged:
                reasons.append(f"tagged {'/'.join(sel.exclude_tag_slugs)}")
            pre.append((market, reasons))

    tagged = excluded_tagged
    if tagged is None:
        tagged = await tagged_condition_ids(client, settings)
    await collect(paginator, sel.scan_limit)
    if sel.snipe_enabled:
        # Small new pools sort far below the largest ones; look at the newest directly.
        for order_by in ("created_at", "start_date"):
            newest = client.list_reward_markets(
                order_by=order_by, sort_direction="DESC", page_size=min(500, sel.snipe_scan)
            )
            await collect(newest, sel.snipe_scan)
    if rates is not None:
        rates.note(listed)

    # A two-sided quote locks about $1 per share, so cheap-to-quote, well-paid pools first.
    passing = [m for m, reasons in pre if not reasons]
    pinned = set(sel.pinned_condition_ids)
    passing.sort(
        key=lambda m: (
            m.condition_id in pinned,
            m.snipe,
            m.daily_rate / max(m.reward_min_size, Decimal(1)),
        ),
        reverse=True,
    )
    # New pools get their own small share of the priced books, so they can't crowd out
    # the established markets.
    snipes = [m for m in passing if m.snipe][:SNIPE_BOOK_LIMIT]
    # Markets we quote are always priced: run J dropped one unpriced because it ranked
    # just past the book limit, so the switch margin never got to protect it.
    held = [m for m in passing if m.condition_id in incumbents and m not in snipes]
    others = [m for m in passing if not m.snipe and m.condition_id not in incumbents]
    shortlist = snipes + held + others[: sel.book_limit]
    books = await fetch_books(client, [m.yes_asset for m in shortlist]) if shortlist else {}
    if callable(own_orders):  # read right after the books: the scan before them takes ~45 s
        own_orders = await own_orders()
    if own_orders:  # live books show our orders; don't count ourselves as competition
        for m in shortlist:
            if m.yes_asset in books:
                books[m.yes_asset] = strip_orders(books[m.yes_asset], m, own_orders)

    evaluated: list[Candidate] = [Candidate(m, reasons=r) for m, r in pre if r]
    for market in shortlist:
        book = books.get(market.yes_asset)
        if book is None:
            evaluated.append(Candidate(market, reasons=["no order book"]))
            continue
        evaluated.append(evaluate(market, book, settings, deployable))
    # Exclusions first, so excluded markets don't use up the trade-replay budget.
    for c in evaluated:
        if c.market.condition_id in exclude:
            c.reasons.append("paused most of the recent window (stuck)")
        elif (
            c.market.event_id is not None
            and c.market.event_id in exclude_events
            and c.market.condition_id not in incumbents  # a calm sibling we quote stays
        ):
            c.reasons.append("same event as a stuck market")
    try:
        # Measured separately so the few-trade new pools don't use up the replay budget.
        eligible = [c for c in evaluated if c.eligible]
        await measure_costs(
            client, [c for c in eligible if not c.market.snipe], settings, incumbents=incumbents
        )
        await measure_costs(client, [c for c in eligible if c.market.snipe], settings, incumbents=incumbents)
    except Exception as error:  # selection still works on reward estimates alone
        log.warning("trade-tape cost measurement failed: %s", error)
    # Candidates the replay didn't reach are unmeasured, not free: charge them the prior so
    # they can't outrank measured markets by simply having no cost on record.
    for c in evaluated:
        if c.eligible and c.mid is not None and c.trading_daily is None:
            c.trading_daily, c.measured = -settings.selection.unmeasured_cost_per_day, False
    if smoother is not None:
        smoother.apply(evaluated)
    # What a market paid while we quoted it beats what one scan of its book suggests.
    for c in evaluated:
        seen = (realized or {}).get(c.market.condition_id)
        if seen is not None and c.mid is not None and seen < c.expected_daily:
            c.expected_daily = seen
    apply_quote_share(evaluated, settings, quote_share or {})
    # Markets without a live record of their own are scaled by what new picks really paid,
    # so they compete fairly with quoted markets, whose estimates the live record caps.
    for c in evaluated:
        c.raw_daily = c.expected_daily
        cid = c.market.condition_id
        if c.mid is not None and cid not in (realized or {}) and cid not in sel.pinned_condition_ids:
            c.expected_daily *= newcomer_factor
    chosen = choose([c for c in evaluated if c.mid is not None], settings, deployable, incumbents)
    for c in evaluated:  # the bot counts what a pool pays now, whatever it was valued at
        if listed[c.market.condition_id] != c.market.daily_rate:
            c.market = dataclasses.replace(c.market, daily_rate=listed[c.market.condition_id])
    return [await enrich(client, c) for c in chosen], evaluated


async def measure_costs(
    client: Any,
    candidates: list[Candidate],
    settings: Settings,
    days: float = 7,
    incumbents: frozenset[str] = frozenset(),
) -> None:
    """Replay the last ``days`` of real trades against our quotes for the best candidates.

    Sets ``trading_daily`` (spread capture minus adverse selection, $/day) so ranking
    uses net instead of gross reward. A market without trade history is unmeasured, not
    free: it is charged ``unmeasured_cost_per_day``. A market whose measured cost eats
    its reward is rejected.
    """
    from pmm.sim import minute_grid, price_points, replay_trades, trade_prints

    sel, q, r = settings.selection, settings.quoting, settings.risk
    ranked = sorted(candidates, key=lambda c: c.daily_return, reverse=True)[: sel.measure_limit]
    for c in ranked:
        m = c.market
        # One market's slow download used to abandon the replay for every candidate after it
        # (7 of 8 rescans on 2026-11-10 picked markets with no cost check): retry it once,
        # then charge just that market the prior.
        for attempt in range(2):
            try:
                mids = minute_grid(await price_points(client, m.yes_asset, days))
                prints = await trade_prints(client, m.condition_id, m.yes_asset, days, limit=4000)
                break
            except Exception as error:
                if attempt == 1:
                    log.info("trade tape of %s unavailable (%s): charged the prior", m.question[:50], error)
                    mids, prints = [], []
        if sel.calm_minutes > 0 and m.condition_id not in incumbents:
            since = time.time() - sel.calm_minutes * 60
            recent = [p for t, p in mids if t >= since]
            if len(recent) >= 2 and max(recent) - min(recent) >= r.vol_move_limit - 1e-9:
                moved = max(recent) - min(recent)
                c.reasons.append(f"moved {moved:.2f} in the last {sel.calm_minutes:g} min (just jumped)")
        if len(mids) < 120 or not prints:
            c.trading_daily, c.measured = -sel.unmeasured_cost_per_day, False
            if c.net_daily <= 0:
                c.reasons.append(f"trading cost ${-(c.trading_daily or 0):.2f}/day eats the reward")
            continue
        span_days = (prints[-1].ts - prints[0].ts) / 86400 if len(prints) > 1 else 0.0
        enough = len(prints) >= sel.tight_band_min_prints and span_days >= sel.tight_band_min_days
        bands = sorted({q.band_fraction, *(b for b in q.band_choices if enough or b >= q.band_fraction)})
        results: list[tuple[float, float, float, float]] = []  # band, reward, trading, net
        for band in bands:
            res = replay_trades(
                mids,
                prints,
                max_spread=float(m.reward_max_spread),
                tick=float(m.tick),
                min_size=float(m.reward_min_size),
                min_order_size=float(m.min_order_size),
                daily_rate=0.0,
                others_q=c.competition,
                band_fraction=band,
                size_multiplier=float(q.size_multiplier),
                skew_ticks_per_clip=q.skew_ticks_per_clip,
                max_skew_ticks=q.max_skew_ticks,
                max_inventory_usd=float(q.max_inventory_usd),
                vol_move_limit=r.vol_move_limit,
                cooldown_seconds=r.cooldown_seconds,
                guard_move=r.guard_move,
                guard_fraction=r.guard_fraction,
                max_one_day_change=sel.max_one_day_change,
            )
            trading = res.trading_pnl / res.days if res.days > 0 else 0.0
            reward = share_at(c, settings, band) * float(m.daily_rate)
            results.append((band, reward, trading, reward + trading))
        # Out of sample, the closest allowed band won (research/OPTIMIZATIONS.md section 5),
        # so the tape replay only vetoes it when a wider band clearly nets more.
        band, reward, trading, net = results[0]
        for wider in results[1:]:
            if wider[3] > net + BAND_VETO_MARGIN:
                band, reward, trading, net = wider
        if band != q.band_fraction:
            c.market = dataclasses.replace(m, band_fraction=band)
            c.share, c.expected_daily = reward / float(m.daily_rate) if m.daily_rate else 0.0, reward
        c.trading_daily, c.measured = trading, True
        if c.net_daily <= 0:
            c.reasons.append(f"trading cost ${-(c.trading_daily or 0):.2f}/day eats the reward")


def share_at(c: Candidate, settings: Settings, band: float) -> float:
    """Our pool share quoting at ``band``, scored on the book the candidate was priced on."""
    if c.book is None:
        return rescale_share(c.share, settings.quoting.band_fraction, band)
    params = dataclasses.replace(settings.quoting.params(), band_fraction=band)
    buys = [
        o
        for o in build_quotes(c.market, c.book, Inventory(), params, buy_budget=Decimal(10**9))
        if o.side == "BUY"
    ]
    mid = adjusted_mid(c.book, c.market.reward_min_size)
    if mid is None or len(buys) < 2:
        return 0.0
    at = scoring_mid(c.book, c.market, buys, mid)
    mine = side_scores(((o.asset_id, o.side, o.price, o.size) for o in buys), c.market, at)
    return estimated_share(mine, competitor_scores(c.book, c.market, at), float(at))


def rescale_share(share: float, from_band: float, to_band: float) -> float:
    """Our pool share if we quoted at ``to_band`` instead of ``from_band``.

    Our score scales with (1 - band)^2; everyone else's stays put. An uncontested share
    (at the planning cap) stays at the cap.
    """
    if share <= 0 or share >= MAX_PLANNING_SHARE:
        return share
    ratio = ((1 - to_band) / (1 - from_band)) ** 2
    others = 1 / share - 1  # in units of our score at from_band
    return min(MAX_PLANNING_SHARE, ratio / (ratio + others))


async def enrich(client: Any, candidate: Candidate) -> Candidate:
    """Add protocol version, fee schedule and holding-reward flag from the market API."""
    market = candidate.market
    if market.market_id is None:
        return candidate
    try:
        full = await client.get_market(id=market.market_id)
    except Exception as error:  # informational only; quoting works without it
        log.debug("market lookup failed for %s: %s", market.market_id, error)
        return candidate
    fee = full.trading.fee_schedule
    candidate.market = dataclasses.replace(
        market,
        v2=str(getattr(full.version, "value", full.version) or "").lower() == "v2",
        fee_rate=Decimal(fee.rate) if fee else Decimal(0),
        rebate_rate=Decimal(fee.rebate_rate) if fee else Decimal(0),
        holding_rewards=bool(full.rewards.holding_rewards_enabled),
    )
    return candidate
