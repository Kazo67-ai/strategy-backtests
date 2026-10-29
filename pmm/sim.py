"""Replay a market's price history to see how quote distance trades reward score
against getting run over.

The model is deliberately simple: every minute we quote mid +/- d; if the next price
trades through a quote we are filled there. No queue, no size, no real book. It is a
ranking tool for ``band_fraction`` on one market, not a profit forecast.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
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
