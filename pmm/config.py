"""Settings: tunables from config.toml, secrets from the environment (or a local .env)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, get_type_hints

from pmm.quoting import QuoteParams

# Fast markets where latency decides who wins: short-term crypto, live sports.
DEFAULT_EXCLUDES = [
    "up or down",
    "bitcoin",
    "ethereum",
    "solana",
    "xrp",
    " vs. ",
    " vs ",
    "o/u",
    "spread:",
    # Weather: real prints lose -0.28 $/market-day over 28 markets, fills cluster in the
    # local daytime when temperatures are observed (research/weather.py).
    "temperature",
    # Release-date and leaderboard-debut markets (mostly AI models): insiders trade them,
    # real prints lost $37-280/day, and they fill the new $200/day pools (BEST_MARKETS.md).
    " released by ",
    " released on ",
    " released between ",
    " release by ",
    # Weekly TV eliminations (e.g. Dancing With The Stars) jump at every broadcast.
    " eliminated ",
    " debut ",
    # Tournament rounds (tennis, pickleball, ...): matches play live and prices jump to 0/1 in
    # minutes (run F: 0.80 -> 0.42 in one jump). Backup for the sports tag filter below.
    " advance to the ",
    "round of 16",
    "round of 32",
    "quarterfinal",
    "semifinal",
    " singles ",
    " doubles ",
    "win the match",
    # Announcement markets: one announcement settles the price, and the takers who know
    # first trade against us (2026-10-30/11-01: token launches, halftime appearances and
    # approval ratings were 4 of the 5 worst fills; "launch a token" cost the plain run -$5.70).
    "launch a token",
    "appear at",
    "halftime",
    "approval rating",
    # Charts, AI/company rankings and war news: insiders and news traders hit us there. Over all
    # paper runs to 2026-11-03 (research/keyword_whatif.py) excluding them would have saved
    # +$4.57, +$4.47 and +$10.73: fills lost $14.54 / $16.27 / $16.00 against $10 / $12 / $5 of rewards.
    "#1 ",
    "#2 ",
    " song",
    "billboard",
    "spotify",
    "steam ",
    "app store",
    "netflix",
    "top seller",
    "box office",
    "monthly listeners",
    "ai lab",
    "best ai",
    "ai model",
    "largest company",
    "chinese ai",
    "-to-video",
    "-to-image",
    "text-to-",
    "ceasefire",
    "houthi",
    "putin",
    "israel x iran",
    "ben gurion",
    "airlines suspend",
    # Israel-Lebanon/Hezbollah dates (2026-11-05): alone in 0.09 / 0.71 books, one buyer at 19:13
    # moved "military action against Lebanon on November 24" 0.40 -> 0.65 and filled the three
    # older small runs at once, each hitting its daily loss limit. Over all paper runs these
    # markets earned $10.41 of rewards and lost $10.12 on fills: no edge, all of the variance.
    "hezbollah",
    "military action",
    "lebanon",
    "target israel",
    "hamas",
    "airstrike",
    "invade",
    "invasion",
    # Company results jump when they are released, around the US open (2026-11-03: La-Z-Boy
    # 0.50 -> 0.365, Williams-Sonoma 0.535 -> 0.68, Tyson 0.535 -> 0.775; three runs held the
    # wrong side and one hit the daily loss limit). Walmart comp sales cost -$4.00 on 2026-11-01.
    "quarterly earnings",
    "comp sales",
    "comparable sales",
    # Markets on someone's "odds" (they settle on PredictionMarketOdds.com hourly values), mindshare
    # scores and Polymarket itself: 32 odds markets jumped 5c+ 129 times in 3 days, only 5% with
    # their underlying market; three $200/day ones won r9/r10's ranking and gave r10's only loss.
    " odds",
    "mindshare",
    "polymarket",
]


@dataclass
class CapitalSettings:
    paper_cash: Decimal = Decimal(110)  # starting cash for paper trading
    # Most the bot puts to work (cash + held shares), whatever the wallet holds; 0 = all of it
    max_cash_usd: Decimal = Decimal(0)
    reserve_fraction: float = 0.2  # cash never locked in orders
    max_markets: int = 4  # four min-size quotes fit ~$88 of deployable cash
    max_total_inventory_usd: Decimal = Decimal(60)


@dataclass
class QuotingSettings:
    band_fraction: float = 0.6
    min_ticks_from_mid: int = 1
    size_multiplier: Decimal = Decimal(1)
    skew_ticks_per_clip: float = 1.0
    max_skew_ticks: int = 3
    max_inventory_usd: Decimal = Decimal(30)
    requote_ticks: int = 1
    # Distances tried per market on its real trade tape; the best net wins. Closer than
    # band_fraction is only allowed with enough history (selection.tight_band_min_*).
    band_choices: list[float] = field(default_factory=lambda: [0.4, 0.6])
    # Alone in the band, our share is the same at any distance: quote this far out instead
    # (fraction of the band), so small moves don't reach us. 0 (or None) keeps the normal distance.
    alone_band_fraction: float | None = 0.85

    def params(self) -> QuoteParams:
        return QuoteParams(
            band_fraction=self.band_fraction,
            min_ticks_from_mid=self.min_ticks_from_mid,
            size_multiplier=self.size_multiplier,
            skew_ticks_per_clip=self.skew_ticks_per_clip,
            max_skew_ticks=self.max_skew_ticks,
            max_inventory_usd=self.max_inventory_usd,
        )


@dataclass
class SelectionSettings:
    min_expected_daily_reward: float = 0.25  # per market, on the book estimate before discounts
    min_total_daily_reward: float = 1.0  # Polymarket pays a day only if its total reaches $1
    min_hours_to_end: float = 72
    min_mid: float = 0.10
    max_mid: float = 0.90
    max_one_day_change: float = 0.10
    scan_limit: int = 3000  # the best $ per $ locked sat in $10-50/day pools, below the top 500
    book_limit: int = 150
    exclude_keywords: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDES))
    # Polymarket tags whose reward markets are skipped (live sports move faster than any guard)
    exclude_tag_slugs: list[str] = field(default_factory=lambda: ["sports", "esports"])
    include_keywords: list[str] = field(default_factory=list)  # set to specialise
    pinned_condition_ids: list[str] = field(default_factory=list)  # always trade these
    reselect_minutes: float = 60
    max_book_width: float = 3.0  # skip books whose spread exceeds this many reward bands
    # Skip books whose others' spread is wider than this, in price (0 = off). Off by default:
    # wide books netted +$0.51-1.43/market-hour over all paper runs to 2026-11-05.
    max_others_spread: float = 0.0
    # New-pool sniping: a pool's first hours are the least contested (71% of pools under
    # 6 h old offered a >= 30% share vs 11% at 6-24 h), but nobody has measured their
    # trading losses yet, so these slots are small and capped.
    skip_dates_within_hours: float = 72  # skip questions whose latest date is past or this close
    max_paused_fraction: float = 0.5  # drop a market paused more than this share of the window...
    paused_window_minutes: float = 30  # ...measured over this many minutes, at the next rescan
    stuck_exclude_minutes: float = 60  # keep a stuck market (and its event's siblings) out this long
    stuck_exclude_max_minutes: float = 720  # repeats double the exclusion, up to this
    max_markets_per_event: int = 1  # markets of one event move on the same news
    # Market kind. Liquid: others quote too, our share is small and grows with our size.
    # Thin: we are (nearly) alone and earn most of the pool, but every taker trades with us.
    max_share: float = 1.0  # skip markets where we'd take more than this share (liquid only)
    min_share: float = 0.0  # skip markets where we'd take less than this share (thin only)
    min_volume_24h: float = 0.0  # USD traded in the last 24 h
    # Expected reward x the share of time a market actually quotes. Markets we have history for use
    # it; uncontested ones without history use this prior (run E: they were paused 63-78% of the
    # time, contested ones 0-2%).
    uncontested_quote_share: float = 0.4
    smooth_scans: int = 3  # rank on the median reward estimate of the last N scans (1 = off)
    rate_stable_scans: int = 3  # value a pool at its lowest rate of the last N scans (1 = off)
    # cap a market's estimate at what it paid while we quoted it in the last N hours (0 = off)
    realized_hours: float = 3.0
    switch_margin: float = 0.3  # a new market must beat a quoted one by this fraction
    # Markets not quoted yet paid 0.29-0.62 of their pick estimate in the next 30 min (r6-r8): scale
    # them by this until the bot has measured 3 picks of its own, then by its own median (1 = off)
    newcomer_factor: float = 0.5
    tight_band_min_prints: int = 25  # trades needed before quoting closer than band_fraction
    tight_band_min_days: float = 5
    snipe_enabled: bool = True
    snipe_max_age_hours: float = 6.0
    snipe_max_markets: int = 1
    snipe_scan: int = 200  # newest pools checked per scan, on top of the largest ones
    snipe_reselect_minutes: float = 10
    snipe_max_inventory_usd: Decimal = Decimal(10)
    measure_limit: int = 10  # best candidates whose last 7 days of trades are replayed
    # Skip a market we don't quote yet if its price moved vol_move_limit within this many minutes:
    # jumps cluster (32% are followed by another within 30 min vs 2.8% at random), and a just-picked
    # market has no volatility history of ours (r10 picked Newsom 66 s after a 15c move). 0 = off.
    calm_minutes: float = 30
    max_daily_rate: float = 0.0  # skip pools paying more than this $/day (0 = off; big new pools jump)
    max_volume_24h: float = 0.0  # skip markets trading more than this $ in 24 h (0 = off; busy = jumpy)
    unmeasured_cost_per_day: float = 0.25  # charged when a market has no trade history


@dataclass
class Blackout:
    match: str  # condition id, or a case-insensitive substring of the question
    start: datetime
    end: datetime


@dataclass
class RiskSettings:
    max_daily_loss_usd: Decimal = Decimal(10)
    loss_check_passes: int = 6  # the loss limit looks at the median of this many readings (~1 min)
    quiet_hours_utc: list[list[int]] = field(default_factory=list)  # e.g. [[15, 18]]: quote nothing then
    vol_window_seconds: float = 120
    vol_move_limit: float = 0.03
    vol_confirm: bool = True  # a move must still be there on the next pass to start a cooldown
    # Paused markets keep a sell up for shares we hold, at the cheapest other seller's price
    exit_during_pause: bool = True
    cooldown_seconds: float = 600
    guard_move: float = 0.03  # websocket guard pulls quotes when the mid moves this far...
    guard_fraction: float = 0.7  # ...or this fraction of the way to our nearest order, if less
    max_touch_spread: float = 0.2  # others' bid/ask further apart than this: no price to quote around
    # After a fill, leave the market and its event this long (0 = off). Off by default: in the
    # runs that stayed, the market was worth staying in at every window measured (+$5.77 over
    # 15 min, +$15.36 over 6 h after 38-58 first fills), the rewards beating the later fills.
    burn_after_fill_hours: float = 0.0
    # After the daily loss limit: wait for 00:00 UTC and carry on (false = end the process)
    resume_next_day: bool = True
    stop_file: str = "STOP"
    blackouts: list[Blackout] = field(default_factory=list)


@dataclass
class RuntimeSettings:
    live: bool = False  # must be true in the file *and* --live on the command line
    refresh_seconds: float = 10
    heartbeat: bool = True
    websocket_guard: bool = True
    merge_minutes: float = 10
    journal_path: str = "data/journal.sqlite"
    log_level: str = "INFO"
    restart_after_crash: bool = True  # an unexpected error restarts the bot (30 s, 60 s, ... 5 min later)
    keep_awake: bool = True  # live: keep the computer from sleeping (Windows, macOS)


@dataclass
class CostSettings:
    measure_markets: int = 12  # top candidates whose real trade tape is replayed per scan
    capital_rate: float = 0.04  # opportunity cost of locked cash, per year
    deposit_usd: float = 1.0  # assumption: bank -> exchange -> USDC on Polygon
    withdraw_usd: float = 1.0  # assumption
    fx_spread: float = 0.005  # assumption: EUR<->USD round trip
    infra_usd_month: float = 0.0  # own hardware; ~5 for a small server
    horizon_days: float = 90.0

    def fixed(self):
        from pmm.costs import FixedCosts

        return FixedCosts(
            self.deposit_usd, self.withdraw_usd, self.fx_spread, self.infra_usd_month, self.horizon_days
        )


@dataclass
class Secrets:
    private_key: str | None = None
    wallet: str | None = None
    relayer_api_key: str | None = None
    relayer_api_key_address: str | None = None

    @classmethod
    def from_env(cls) -> Secrets:
        return cls(
            private_key=os.environ.get("PM_PRIVATE_KEY") or None,
            wallet=os.environ.get("PM_WALLET") or None,
            relayer_api_key=os.environ.get("PM_RELAYER_API_KEY") or None,
            relayer_api_key_address=os.environ.get("PM_RELAYER_API_KEY_ADDRESS") or None,
        )


@dataclass
class Settings:
    capital: CapitalSettings = field(default_factory=CapitalSettings)
    quoting: QuotingSettings = field(default_factory=QuotingSettings)
    selection: SelectionSettings = field(default_factory=SelectionSettings)
    risk: RiskSettings = field(default_factory=RiskSettings)
    runtime: RuntimeSettings = field(default_factory=RuntimeSettings)
    costs: CostSettings = field(default_factory=CostSettings)
    secrets: Secrets = field(default_factory=Secrets)


def _convert(value: Any, hint: Any) -> Any:
    if hint is Decimal:
        return Decimal(str(value))
    if hint is float:
        return float(value)
    if hint is int:
        return int(value)
    if hint is datetime:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return value


def _build(cls: type, data: dict[str, Any], section: str) -> Any:
    hints = get_type_hints(cls)
    names = {f.name for f in fields(cls)}
    unknown = set(data) - names
    if unknown:
        raise ValueError(f"[{section}] unknown setting(s): {', '.join(sorted(unknown))}")
    kwargs = {}
    for name, value in data.items():
        if section == "risk" and name == "blackouts":
            kwargs[name] = [_build(Blackout, item, "risk.blackouts") for item in value]
        else:
            kwargs[name] = _convert(value, hints[name])
    return cls(**kwargs)


def load_dotenv(path: Path) -> None:
    """Minimal KEY=VALUE loader. Existing environment variables win."""
    if not path.is_file():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_settings(path: Path | None = None, env_file: Path | None = Path(".env")) -> Settings:
    if env_file is not None:
        load_dotenv(env_file)
    data: dict[str, Any] = {}
    if path is not None:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    sections = {
        "capital": CapitalSettings,
        "quoting": QuotingSettings,
        "selection": SelectionSettings,
        "risk": RiskSettings,
        "runtime": RuntimeSettings,
        "costs": CostSettings,
    }
    unknown = set(data) - set(sections)
    if unknown:
        raise ValueError(f"unknown config section(s): {', '.join(sorted(unknown))}")
    built = {name: _build(cls, data.get(name, {}), name) for name, cls in sections.items()}
    return Settings(**built, secrets=Secrets.from_env())
