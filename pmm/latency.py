"""End-to-end speed and plumbing test against the real servers, without risking money.

``pmm latency --throwaway`` creates a random, empty wallet and times every call the bot
makes: market data, login, balance, open orders, cancel, heartbeat, the live price feed,
local order signing and, where Polymarket allows trading from your IP, posting a real
post-only order that must be rejected for lack of funds.

Safety:
- Orders are only posted from an IP that is not geoblocked, and only from a wallet with
  (almost) no cash. Otherwise that step is skipped.
- Orders go through ``post_order`` (sign, then post). ``place_limit_order`` is not used
  here because it sends an approval *transaction* when an order is rejected for allowance.
- The test order is a minimum-size post-only BUY at one tick (1c), far below any market,
  and everything is cancelled right after.
- The heartbeat arms Polymarket's dead-man switch for the API key in use. Run this with
  ``--throwaway``, or never while the bot is running with the same key.
"""

from __future__ import annotations

import asyncio
import statistics
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

EMPTY_WALLET_USD = Decimal("0.01")


@dataclass
class Timing:
    name: str
    ms: list[float] = field(default_factory=list)
    note: str = ""

    def row(self) -> str:
        if not self.ms:
            return f"{self.name:34s} {'-':>8} {'-':>8} {'-':>8}  {self.note}"
        return (
            f"{self.name:34s} {min(self.ms):8.0f} {statistics.median(self.ms):8.0f} {max(self.ms):8.0f}"
            f"  {self.note}"
        )


async def timed(
    timing: Timing,
    call: Callable[[], Awaitable[Any]],
    tries: int = 1,
    describe: Callable[[Any], str] | None = None,
) -> Any:
    result = None
    for _ in range(tries):
        start = time.perf_counter()
        try:
            result = await call()
        except Exception as error:  # the error *is* the result for some steps
            timing.ms.append((time.perf_counter() - start) * 1000)
            timing.note = f"{type(error).__name__}: {str(error)[:70]}"
            return error
        timing.ms.append((time.perf_counter() - start) * 1000)
    if describe is not None:
        timing.note = describe(result)
    return result


async def run_latency(
    public: Any, secure: Any | None, blocked: bool, tries: int = 5, heartbeat: bool = False
) -> list[Timing]:
    """Time each step. ``secure`` may be None (public calls only)."""
    timings: list[Timing] = []

    def add(name: str) -> Timing:
        timings.append(Timing(name))
        return timings[-1]

    page = await timed(
        add("reward markets (first page)"),
        lambda: public.list_reward_markets(
            order_by="rate_per_day", sort_direction="DESC", page_size=20
        ).first_page(),
    )
    markets = [m for m in getattr(page, "items", ()) if len(m.tokens) == 2]
    if not markets:
        timings[-1].note = "no reward markets returned"
        return timings
    asset = str(markets[0].tokens[0].asset_id)
    assets = [str(m.tokens[0].asset_id) for m in markets[:10]]
    book = await timed(add("one order book"), lambda: public.get_order_book(asset_id=asset), tries)
    await timed(add("10 order books (one request)"), lambda: public.get_order_books(asset_ids=assets), tries)
    await timed(add("live feed: first event"), lambda: _first_event(public, asset))

    if secure is None:
        return timings
    await timed(
        add("pUSD balance"),
        lambda: secure.get_balance_allowance(asset_type="COLLATERAL"),
        tries,
        describe=lambda r: f"balance {Decimal(r.balance) / 10**6:.2f}",
    )
    await timed(add("list open orders"), lambda: _drain(secure.list_open_orders()), tries)
    await timed(add("cancel all"), secure.cancel_all, tries)
    if heartbeat:
        beat = add("heartbeat (dead-man switch)")
        state = {"id": ""}

        async def send() -> Any:
            result = await secure.send_order_heartbeat(heartbeat_id=state["id"])
            state["id"] = result.heartbeat_id
            return result

        await timed(beat, send, tries)

    tick = Decimal(book.tick_size) if hasattr(book, "tick_size") else Decimal("0.01")
    size = Decimal(book.min_order_size) if hasattr(book, "min_order_size") else Decimal(5)
    signed = await timed(
        add("sign order locally"),
        lambda: secure.create_limit_order(
            asset_id=asset, price=str(tick), size=str(size), side="BUY", post_only=True
        ),
        tries,
    )
    post = add("post order (must be rejected)")
    cash = await secure.get_balance_allowance(asset_type="COLLATERAL")
    if blocked:
        post.note = "skipped: Polymarket blocks trading from this IP"
    elif Decimal(cash.balance) / 10**6 > EMPTY_WALLET_USD:
        post.note = "skipped: wallet has funds (use --throwaway or an empty wallet)"
    elif isinstance(signed, Exception):
        post.note = "skipped: signing failed"
    else:
        await timed(post, lambda: secure.post_order(signed), tries, describe=_describe_post)
        await timed(add("cancel all (cleanup)"), secure.cancel_all)
    return timings


async def _drain(paginator: Any) -> int:
    return sum([1 async for _ in paginator.iter_items()])


async def _first_event(public: Any, asset: str) -> Any:
    from polymarket.streams import MarketSpec

    handle = await public.subscribe(MarketSpec(asset_ids=[asset]))
    try:
        return await asyncio.wait_for(handle.__anext__(), timeout=15)
    finally:
        await handle.close()


def _describe_post(response: Any) -> str:
    if getattr(response, "ok", False):
        return f"ACCEPTED (unexpected) id {response.order_id}"
    return f"rejected: {getattr(response, 'code', '?')} {getattr(response, 'message', '')[:60]}"


def render(timings: list[Timing]) -> str:
    lines = [f"{'step':34s} {'min ms':>8} {'median':>8} {'max ms':>8}  result"]
    lines += [t.row() for t in timings]
    return "\n".join(lines)
