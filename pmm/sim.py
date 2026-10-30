"""Replay a market's price history to see how quote distance trades reward score
against getting run over.

The model is deliberately simple: every minute we quote mid +/- d; if the next price
trades through a quote we are filled there. No queue, no size, no real book. It is a
ranking tool for ``band_fraction`` on one market, not a profit forecast.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from pmm.rewards import order_score

MAX_WINDOW_DAYS = 15  # the price-history API serves at most 15 days per request


@dataclass
class SimResult:
    band_fraction: float
    distance: float
    fills_per_day: float
    trading_pnl_per_day: float  # spread capture minus adverse selection, in $
    score_factor: float  # reward score per share relative to quoting at the mid
    final_position: float


def replay(
    prices: list[float],
    max_spread: float,
    tick: float,
    band_fraction: float,
    size: float,
    max_position: float,
    minutes_per_point: float = 1.0,
) -> SimResult:
    distance = max(max_spread * band_fraction, tick)
    position = cash = 0.0
    fills = 0
    for now, nxt in zip(prices, prices[1:], strict=False):
        bid = math.floor((now - distance) / tick + 1e-9) * tick
        ask = math.ceil((now + distance) / tick - 1e-9) * tick
        if nxt <= bid + 1e-9 and position + size <= max_position:
            position += size
            cash -= bid * size
            fills += 1
        elif nxt >= ask - 1e-9 and position - size >= -max_position:
            position -= size
            cash += ask * size
            fills += 1
    days = max(len(prices) - 1, 1) * minutes_per_point / 1440
    pnl = cash + position * (prices[-1] if prices else 0.0)
    return SimResult(
        band_fraction=band_fraction,
        distance=distance,
        fills_per_day=fills / days,
        trading_pnl_per_day=pnl / days,
        score_factor=order_score(max_spread, distance, 1.0),
        final_position=position,
    )


async def price_series(client: Any, asset_id: str, days: float) -> list[float]:
    end = datetime.now(UTC)
    start = end - timedelta(days=min(days, MAX_WINDOW_DAYS))
    points = client.list_price_history(asset_id=asset_id, start=start, end=end, bucket_seconds=60)
    return [float(p.price) async for p in points.iter_items()]


def render(results: list[SimResult], max_spread: float) -> str:
    lines = [
        f"reward band +/-{max_spread:.3f}",
        "band  distance  fills/day  trading $/day  reward score  end position",
    ]
    for r in results:
        lines.append(
            f"{r.band_fraction:4.2f}  {r.distance:8.3f}  {r.fills_per_day:9.1f}  "
            f"{r.trading_pnl_per_day:13.2f}  {r.score_factor:12.2f}  {r.final_position:12.0f}"
        )
    lines.append(
        "Pick the band where (your expected reward x score) beats the trading loss. "
        "Score 1.0 = quoting at the mid; the reward share scales with it."
    )
    return "\n".join(lines)


@dataclass
class TradeReplayResult:
    band_fraction: float
    size_multiplier: float
    days: float
    reward: float  # estimated liquidity rewards, $
    trading_pnl: float  # cash + inventory marked at the last mid, $
    fills: int
    markout_1h: float  # $ the mid moved for/against our fills one hour later
    daily_net: list[float] = field(default_factory=list)  # reward + mark-to-market change per UTC day

    @property
    def net_per_day(self) -> float:
        return (self.reward + self.trading_pnl) / self.days if self.days else 0.0


def replay_trades(
    mids: list[tuple[float, float]],
    prints: list,
    *,
    max_spread: float,
    tick: float,
    min_size: float,
    min_order_size: float,
    daily_rate: float,
    others_q: float,
    band_fraction: float,
    size_multiplier: float = 1.0,
    skew_ticks_per_clip: float = 1.0,
    max_skew_ticks: int = 3,
    max_inventory_usd: float = 30.0,
    budget: float = 88.0,
    vol_move_limit: float = math.inf,
    vol_window_minutes: int = 2,
    cooldown_seconds: float = 600.0,
    guard_move: float = math.inf,
    guard_fraction: float | None = None,
    max_one_day_change: float = math.inf,
    fill_log: list | None = None,
) -> TradeReplayResult:
    """Minute-by-minute replay of the bot's quoting against real trade prints.

    ``mids`` is one (timestamp, mid) per minute; ``prints`` are ``pmm.fills.Print``
    sorted by time. Quotes follow ``pmm.quoting`` (band distance, inventory skew,
    exposure cap, budget) and are re-placed every minute; fills follow ``pmm.fills``.
    Rewards accrue each minute from our score share against a fixed competitor score
    ``others_q`` (estimated from a live book), so they are an estimate, not history.

    Risk rules mirror the bot at one-minute resolution: a mid range of at least
    ``vol_move_limit`` within ``vol_window_minutes`` pulls all quotes for
    ``cooldown_seconds``; when the mid jumps by ``guard_move`` within a minute, quotes
    are pulled from the first print that far from the mid in the jump's direction until
    the next minute (the guard requotes on the next pass); a market whose mid moved more
    than ``max_one_day_change`` over the last 24 hours only unwinds inventory.
    """
    from bisect import bisect_left

    from pmm.fills import reaches
    from pmm.rewards import q_min

    size = math.ceil(max(min_size * size_multiplier, min_order_size))
    distance = max(max_spread * band_fraction, tick)
    yes = no = cash = reward = markout = 0.0
    fills = 0
    times = [t for t, _ in mids]
    j = 0
    window: list[float] = []
    cooldown_until = -math.inf
    unwind_only = False
    daily: list[float] = []
    day = None
    day_start_value = 0.0
    for k, (ts, mid) in enumerate(mids):
        end = mids[k + 1][0] if k + 1 < len(mids) else ts + 60
        if day != int(ts // 86400):
            value = cash + yes * mid + no * (1 - mid) + reward
            if day is not None:
                daily.append(value - day_start_value)
            day, day_start_value = int(ts // 86400), value
        window = [*window[-vol_window_minutes:], mid]
        if max(window) - min(window) >= vol_move_limit:
            cooldown_until = ts + cooldown_seconds
            window = []
        if k % 60 == 0 and k >= 1440:
            unwind_only = abs(mid - mids[k - 1440][1]) > max_one_day_change
        net = yes - no
        skew = max(-max_skew_ticks, min(max_skew_ticks, round(net / size * skew_ticks_per_clip)))
        center = mid - tick * skew
        bid = max(tick, math.floor(round((center - distance) / tick, 9)) * tick)
        ask = min(1 - tick, math.ceil(round((center + distance) / tick, 9)) * tick)
        exposure = net * mid if net >= 0 else -net * (1 - mid)
        bid_orders: list[list] = []  # [kind, size] at YES price ``bid``
        ask_orders: list[list] = []
        if no >= min_order_size:
            bid_orders.append(["sell_no", min(no, size)])
        if (
            (not bid_orders or bid_orders[0][1] < size)
            and not (net > 0 and exposure >= max_inventory_usd)
            and not unwind_only
        ):
            bid_orders.append(["buy_yes", size])
        if yes >= min_order_size:
            ask_orders.append(["sell_yes", min(yes, size)])
        if (
            (not ask_orders or ask_orders[0][1] < size)
            and not (net < 0 and exposure >= max_inventory_usd)
            and not unwind_only
        ):
            ask_orders.append(["buy_no", size])
        buys = [o for o in bid_orders if o[0] == "buy_yes"] + [o for o in ask_orders if o[0] == "buy_no"]
        cost = sum(o[1] * (bid if o[0] == "buy_yes" else 1 - ask) for o in buys)
        if bid >= ask or cost > budget:
            bid_orders = [o for o in bid_orders if o[0] != "buy_yes"] if bid < ask else []
            ask_orders = [o for o in ask_orders if o[0] != "buy_no"] if bid < ask else []
        if ts < cooldown_until:
            bid_orders, ask_orders = [], []
        q1 = sum(order_score(max_spread, mid - bid, s) for _, s in bid_orders if s >= min_size)
        q2 = sum(order_score(max_spread, ask - mid, s) for _, s in ask_orders if s >= min_size)
        mine = q_min(q1, q2, mid)
        jump = mids[k + 1][1] - mid if k + 1 < len(mids) else 0.0
        # Like the bot: the guard fires at guard_fraction of the way to our nearest quote,
        # never later than guard_move (None keeps the old fixed threshold).
        threshold = guard_move
        if guard_fraction is not None and bid < ask:
            nearest = (
                min(d for d in (mid - bid, ask - mid) if d > 0) if max(mid - bid, ask - mid) > 0 else tick
            )
            threshold = min(guard_move, max(tick, guard_fraction * nearest))
        guard_armed = abs(jump) >= threshold
        alive_until = end
        while j < len(prints) and prints[j].ts < ts:
            j += 1
        while j < len(prints) and prints[j].ts < end:
            p = prints[j]
            j += 1
            if alive_until < end:
                continue
            for side, orders, price in (("bid", bid_orders, bid), ("ask", ask_orders, ask)):
                if not reaches(p, side, price):
                    continue
                left = p.size
                for order in orders:
                    take = min(left, order[1])
                    if take <= 0:
                        continue
                    order[1] -= take
                    left -= take
                    fills += 1
                    kind = order[0]
                    if kind == "buy_yes":
                        cash -= bid * take
                        yes += take
                    elif kind == "sell_no":
                        cash += (1 - bid) * take
                        no -= take
                    elif kind == "sell_yes":
                        cash += ask * take
                        yes -= take
                    else:
                        cash -= (1 - ask) * take
                        no += take
                    later = mids[min(bisect_left(times, p.ts + 3600), len(mids) - 1)][1]
                    mark = (later - price) * take if side == "bid" else (price - later) * take
                    markout += mark
                    if fill_log is not None:
                        fill_log.append((p.ts, side, price, take, mark))
            if guard_armed and (p.yes_price - mid) * math.copysign(1, jump) >= threshold:
                alive_until = p.ts
        if mine > 0:
            reward += mine / (mine + others_q) * daily_rate * (alive_until - ts) / 86400
        pairs = min(yes, no)
        if pairs > 0:  # the bot merges YES+NO pairs back into cash
            yes -= pairs
            no -= pairs
            cash += pairs
    last = mids[-1][1] if mids else 0.5
    days = (mids[-1][0] - mids[0][0]) / 86400 if len(mids) > 1 else 0.0
    if day is not None:
        daily.append(cash + yes * last + no * (1 - last) + reward - day_start_value)
    return TradeReplayResult(
        band_fraction=band_fraction,
        size_multiplier=size_multiplier,
        days=days,
        reward=reward,
        trading_pnl=cash + yes * last + no * (1 - last),
        fills=fills,
        markout_1h=markout,
        daily_net=daily,
    )


def minute_grid(history: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Forward-fill sparse price history onto a one-minute grid."""
    if not history:
        return []
    grid = []
    t, i, price = history[0][0], 0, history[0][1]
    end = history[-1][0]
    while t <= end:
        while i < len(history) and history[i][0] <= t:
            price = history[i][1]
            i += 1
        grid.append((t, price))
        t += 60
    return grid


async def price_points(client: Any, asset_id: str, days: float) -> list[tuple[float, float]]:
    end = datetime.now(UTC)
    start = end - timedelta(days=min(days, MAX_WINDOW_DAYS))
    points = client.list_price_history(asset_id=asset_id, start=start, end=end, bucket_seconds=60)
    return [(p.timestamp.timestamp(), float(p.price)) async for p in points.iter_items()]


async def trade_prints(
    client: Any, condition_id: str, yes_asset: str, days: float, limit: int = 20_000
) -> list:
    """Real taker trades of a market over the last ``days``, as YES-terms prints, oldest first."""
    from pmm.fills import print_from_trade

    since = datetime.now(UTC) - timedelta(days=days)
    prints = []
    async for t in client.list_trades(
        condition_id=condition_id, taker_only=True, page_size=1000
    ).iter_items():
        if t.timestamp < since or len(prints) >= limit:
            break
        prints.append(
            print_from_trade(
                asset_id=str(t.asset_id),
                side=t.side,
                price=float(t.price),
                size=float(t.size),
                ts=t.timestamp.timestamp(),
                yes_asset=yes_asset,
            )
        )
    return sorted(prints, key=lambda p: p.ts)


def render_trades(results: list[TradeReplayResult], max_spread: float) -> str:
    lines = [
        f"reward band +/-{max_spread:.3f}; $ per day",
        "band  size  fills/day  trading  est.reward     net  1h markout",
    ]
    for r in results:
        d = r.days or 1e-9
        lines.append(
            f"{r.band_fraction:4.2f}  {r.size_multiplier:4.1f}  {r.fills / d:9.1f}  "
            f"{r.trading_pnl / d:7.2f}  {r.reward / d:10.2f}  {r.net_per_day:6.2f}  {r.markout_1h / d:10.2f}"
        )
    lines.append(
        "Fills come from real trade prints at or through our price (queue assumed first). "
        "The reward column assumes today's competition all period: treat it as an upper bound."
    )
    return "\n".join(lines)
