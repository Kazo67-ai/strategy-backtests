"""What market making costs, per market and per bankroll.

Per market (measured from Polymarket's real trade tape):

* trading P&L of a resting maker at our distance and size: every real taker trade
  that printed at or through our quote counts as a fill, marked to the mid one hour
  later. Spread captured minus adverse selection; usually negative.
* maker rebate: the market's fee schedule (``rate x (p(1-p))^exponent`` per share,
  paid by takers only) times its rebate share, on the shares we would have filled.
* capital: the cash our quotes lock, at an opportunity rate.

Per bankroll (cannot be queried, so they are labelled assumptions): deposit,
withdrawal, currency conversion and hosting, spread over a holding horizon.

Makers pay no trading fee: every order the bot sends is post-only.
"""

from __future__ import annotations

import logging
import math
from bisect import bisect_left
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

log = logging.getLogger(__name__)
MARKOUT_SECONDS = 3600
REFILL_SECONDS = 60  # after a fill, assume our quote is back a minute later


@dataclass(frozen=True)
class FixedCosts:
    """Bankroll-level costs. Defaults are assumptions for ~100 EUR, not measurements."""

    deposit_usd: float = 1.0  # bank -> exchange -> USDC on Polygon (exchange fee + network)
    withdraw_usd: float = 1.0  # the same way back
    fx_spread: float = 0.005  # EUR<->USD, both directions together
    infra_usd_month: float = 0.0  # own always-on hardware; a small server is ~5
    horizon_days: float = 90.0  # how long the deposit stays in

    def per_day(self, bankroll_usd: float) -> float:
        one_off = self.deposit_usd + self.withdraw_usd + self.fx_spread * bankroll_usd
        return one_off / self.horizon_days + self.infra_usd_month * 12 / 365


@dataclass(frozen=True)
class TakerTrade:
    ts: float
    yes_price: float  # trade price in YES terms
    size: float
    taker_buys_yes: bool


@dataclass(frozen=True)
class Markouts:
    shares_per_day: float  # shares a resting maker at this distance would have sold/bought
    pnl_per_day: float  # spread captured minus adverse selection after MARKOUT_SECONDS
    trades: int
    days: float

    @property
    def pnl_per_share(self) -> float:
        return self.pnl_per_day / self.shares_per_day if self.shares_per_day else 0.0


@dataclass(frozen=True)
class MarketCosts:
    trading_pnl_per_day: float
    rebate_per_day: float
    capital_per_day: float
    measured: bool  # False when there was no trade tape to measure

    @property
    def total(self) -> float:
        """Expected cost per day (negative = the market pays us besides rewards)."""
        return self.capital_per_day - self.rebate_per_day - self.trading_pnl_per_day


def taker_fee_per_share(price: float, rate: float, exponent: float = 1.0) -> float:
    return rate * (price * (1 - price)) ** exponent


def rebate_per_day(shares_per_day: float, price: float, fee: Any | None) -> float:
    if fee is None or not shares_per_day:
        return 0.0
    per_share = taker_fee_per_share(price, float(fee.rate), float(fee.exponent))
    return shares_per_day * per_share * float(fee.rebate_rate)


def capital_per_day(capital: float, annual_rate: float) -> float:
    return capital * annual_rate / 365


def measure_markouts(
    trades: list[TakerTrade],
    mids: list[tuple[float, float]],
    distance: float,
    tick: float,
    size: float,
) -> Markouts:
    """Replay the real tape against quotes at mid +/- distance (mids sorted by time).

    A taker sell printing at or below our bid fills it (half weight when exactly at our
    price: we would be in a queue). Fills are capped at our size and one per side per
    minute. Pessimistic on purpose: the live bot pulls quotes when prices jump.
    """
    if not trades or not mids:
        return Markouts(0.0, 0.0, len(trades), 0.0)
    times = [t for t, _ in mids]

    def mid_before(ts: float) -> float | None:
        i = bisect_left(times, ts)
        return mids[i - 1][1] if i > 0 else None

    def mid_after(ts: float) -> float:
        i = bisect_left(times, ts)
        return mids[min(i, len(mids) - 1)][1]

    ordered = sorted(trades, key=lambda t: t.ts)
    days = max((ordered[-1].ts - ordered[0].ts) / 86400, 1 / 24)
    shares = pnl = 0.0
    last_fill: dict[str, float] = {}
    for trade in ordered:
        mid = mid_before(trade.ts)
        if mid is None:
            continue
        bid = math.floor((mid - distance) / tick + 1e-9) * tick
        ask = math.ceil((mid + distance) / tick - 1e-9) * tick
        if not trade.taker_buys_yes and trade.yes_price <= bid + 1e-9:
            side, price = "bid", bid
        elif trade.taker_buys_yes and trade.yes_price >= ask - 1e-9:
            side, price = "ask", ask
        else:
            continue
        if trade.ts - last_fill.get(side, -math.inf) < REFILL_SECONDS:
            continue
        last_fill[side] = trade.ts
        weight = 0.5 if abs(trade.yes_price - price) < 1e-9 else 1.0
        filled = min(trade.size, size) * weight
        later = mid_after(trade.ts + MARKOUT_SECONDS)
        shares += filled
        pnl += filled * ((later - price) if side == "bid" else (price - later))
    return Markouts(shares / days, pnl / days, len(trades), days)


def trades_from_sdk(rows: list[Any], yes_asset: str) -> list[TakerTrade]:
    out = []
    for row in rows:
        is_yes = str(row.asset_id) == yes_asset
        price = float(row.price)
        out.append(
            TakerTrade(
                ts=row.timestamp.timestamp(),
                yes_price=price if is_yes else 1 - price,
                size=float(row.size),
                taker_buys_yes=(row.side == "BUY") == is_yes,
            )
        )
    return out


async def measure_market(client: Any, market: Any, distance: float, size: float) -> Markouts:
    """Markouts for one market from its latest taker trades (one page) and 1-minute mids."""
    page = await client.list_trades(
        condition_id=market.condition_id, taker_only=True, page_size=500
    ).first_page()
    trades = trades_from_sdk(list(page.items), market.yes_asset)
    if not trades:
        return Markouts(0.0, 0.0, 0, 0.0)
    start = datetime.fromtimestamp(min(t.ts for t in trades), UTC) - timedelta(hours=1)
    end = min(
        datetime.fromtimestamp(max(t.ts for t in trades), UTC) + timedelta(hours=2),
        start + timedelta(days=14),
    )
    mids = [
        (p.timestamp.timestamp(), float(p.price))
        async for p in client.list_price_history(
            asset_id=market.yes_asset, start=start, end=end, bucket_seconds=60
        ).iter_items()
    ]
    return measure_markouts(trades, mids, distance, float(market.tick), size)


async def market_costs(
    client: Any, candidate: Any, distance: float, size: float, annual_rate: float
) -> MarketCosts:
    market = candidate.market
    capital = capital_per_day(float(candidate.capital), annual_rate)
    try:
        marks = await measure_market(client, market, distance, size)
    except Exception as error:  # no tape is not a reason to fail the scan
        log.debug("markouts unavailable for %s: %s", market.condition_id, error)
        return MarketCosts(0.0, 0.0, capital, measured=False)
    fee = None
    if market.market_id is not None:
        try:
            fee = (await client.get_market(id=market.market_id)).trading.fee_schedule
        except Exception as error:
            log.debug("fee schedule unavailable for %s: %s", market.market_id, error)
    price = float(candidate.mid) if candidate.mid is not None else 0.5
    return MarketCosts(
        trading_pnl_per_day=marks.pnl_per_day,
        rebate_per_day=rebate_per_day(marks.shares_per_day, price, fee),
        capital_per_day=capital,
        measured=marks.trades > 0,
    )
