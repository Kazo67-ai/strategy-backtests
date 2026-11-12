"""Where orders go: Polymarket itself (LiveExchange) or a local simulation (PaperExchange).

Both read real books through the official SDK (``pip install polymarket-client``).
The paper exchange fills a resting order when a real taker trade prints at or through
its price (see ``pmm.fills`` for the exact rule and its queue assumption), or when the
real book moves through it.
"""

from __future__ import annotations

import itertools
import logging
import time
from collections.abc import Callable
from decimal import Decimal
from typing import Any, Protocol

from pmm.config import Secrets
from pmm.fills import Print, print_from_trade, reaches, yes_terms
from pmm.models import ONE, ZERO, Book, DesiredOrder, Inventory, Level, MarketInfo, Order
from pmm.rewards import overlay_orders

log = logging.getLogger(__name__)
BASE_UNITS = Decimal(10) ** 6  # pUSD and outcome tokens have 6 decimals
BOOK_BATCH = 100  # POST /books accepted 500 ids per request in real-server tests (Oct 2026)
TRADE_OVERLAP_SECONDS = 900.0  # each fill-feed read reaches this far behind the newest trade seen
MAX_TRADES_PER_READ = 1000


def is_v2_asset(asset_id: str, fallback: bool = False) -> bool:
    """Whether an asset is a Polymarket V2 position id (it has its own balance endpoint).

    Read from the id itself, as the SDK does: the scan's market listing doesn't say.
    """
    try:
        from polymarket._internal.protocol import is_v2_position_id
    except ImportError:  # pragma: no cover - pinned SDK has it (tests/test_sdk_contract.py)
        return fallback
    return is_v2_position_id(asset_id)


def book_from_sdk(ob: Any) -> Book:
    bids = sorted((Level(l.price, l.size) for l in ob.bids), key=lambda l: l.price, reverse=True)
    asks = sorted((Level(l.price, l.size) for l in ob.asks), key=lambda l: l.price)
    return Book(
        bids=tuple(bids),
        asks=tuple(asks),
        tick=Decimal(ob.tick_size),
        min_order_size=Decimal(ob.min_order_size),
        last_trade=ob.last_trade_price,
    )


async def fetch_books(client: Any, asset_ids: list[str]) -> dict[str, Book]:
    books: dict[str, Book] = {}
    for start in range(0, len(asset_ids), BOOK_BATCH):
        chunk = asset_ids[start : start + BOOK_BATCH]
        for ob in await client.get_order_books(asset_ids=chunk):
            books[str(ob.asset_id)] = book_from_sdk(ob)
    return books


class Exchange(Protocol):
    live: bool

    async def books(self, asset_ids: list[str]) -> dict[str, Book]: ...
    async def open_orders(self) -> list[Order]: ...
    async def place(self, order: DesiredOrder) -> str | None: ...
    async def cancel(self, order_ids: list[str]) -> None: ...
    async def cancel_market(self, market: MarketInfo) -> None: ...
    async def cancel_all(self) -> None: ...
    async def cash(self) -> Decimal: ...
    async def inventory(self, market: MarketInfo) -> Inventory: ...
    async def merge(self, market: MarketInfo) -> Decimal: ...
    async def heartbeat(self) -> None: ...
    async def scoring(self, order_ids: list[str]) -> dict[str, bool]: ...
    async def close(self) -> None: ...


class LiveExchange:
    """Real orders through ``polymarket.AsyncSecureClient``. Every order is post-only,
    so it can only ever rest as a maker and never pays the taker fee."""

    live = True

    def __init__(self, client: Any) -> None:
        self.client = client
        self._heartbeat_id = ""
        self._merges_disabled = False
        self._since = time.time()
        self._newest_trade = self._since
        self._seen_trades: set[str] = set()

    @classmethod
    async def connect(cls, secrets: Secrets) -> LiveExchange:
        from polymarket import AsyncSecureClient, RelayerApiKey

        if not secrets.private_key:
            raise SystemExit("PM_PRIVATE_KEY is not set (see .env.example)")
        api_key = None
        if secrets.relayer_api_key and secrets.relayer_api_key_address:
            api_key = RelayerApiKey(key=secrets.relayer_api_key, address=secrets.relayer_api_key_address)
        client = await AsyncSecureClient.create(
            private_key=secrets.private_key, wallet=secrets.wallet, api_key=api_key
        )
        return cls(client)

    async def books(self, asset_ids: list[str]) -> dict[str, Book]:
        return await fetch_books(self.client, asset_ids)

    async def open_orders(self) -> list[Order]:
        orders = []
        async for o in self.client.list_open_orders().iter_items():
            orders.append(
                Order(
                    id=o.id,
                    asset_id=str(o.asset_id),
                    side=o.side,
                    price=Decimal(o.price),
                    size=Decimal(o.original_size) - Decimal(o.size_matched),
                )
            )
        return orders

    async def place(self, order: DesiredOrder) -> str | None:
        from polymarket.errors import InsufficientAllowanceError, PolymarketError

        try:
            response = await self.client.place_limit_order(
                asset_id=order.asset_id,
                price=str(order.price),
                size=str(order.size),
                side=order.side,
                post_only=True,
            )
        except InsufficientAllowanceError:
            log.error("Trading approvals are missing. Run: pmm setup-approvals")
            return None
        except PolymarketError as error:
            log.warning("order rejected (%s): %s", type(error).__name__, error)
            return None
        if response.ok:
            return response.order_id
        log.info("order not accepted: %s %s", response.code, response.message)
        return None

    async def cancel(self, order_ids: list[str]) -> None:
        if order_ids:
            await self.client.cancel_orders(order_ids=order_ids)

    async def cancel_market(self, market: MarketInfo) -> None:
        # The API takes a market *and* a token (clob-openapi OrderMarketCancelParams), so one call
        # per token; market-only calls are accepted too but the docs don't say they reach both.
        for asset_id in (market.yes_asset, market.no_asset):
            await self.client.cancel_market_orders(market=market.condition_id, asset_id=asset_id)

    async def cancel_all(self) -> None:
        await self.client.cancel_all()

    async def cash(self) -> Decimal:
        result = await self.client.get_balance_allowance(asset_type="COLLATERAL")
        return Decimal(result.balance) / BASE_UNITS

    async def inventory(self, market: MarketInfo) -> Inventory:
        asset_type = "CONDITIONAL-V2" if is_v2_asset(market.yes_asset, market.v2) else "CONDITIONAL"
        yes = await self.client.get_balance_allowance(asset_type=asset_type, asset_id=market.yes_asset)
        no = await self.client.get_balance_allowance(asset_type=asset_type, asset_id=market.no_asset)
        return Inventory(Decimal(yes.balance) / BASE_UNITS, Decimal(no.balance) / BASE_UNITS)

    async def merge(self, market: MarketInfo) -> Decimal:
        """Turn YES+NO pairs back into pUSD. Gasless wallets need the Relayer API key."""
        from polymarket.errors import PolymarketError, UserInputError

        if self._merges_disabled:
            return ZERO
        pairs = (await self.inventory(market)).pairs
        if pairs < ONE:
            return ZERO
        try:
            handle = await self.client.merge_positions(condition_id=market.condition_id, amount="max")
            await handle.wait()
        except UserInputError as error:
            log.warning("merges disabled: %s", error)
            self._merges_disabled = True
            return ZERO
        except PolymarketError as error:
            log.warning("merge failed for %s: %s", market.condition_id, error)
            return ZERO
        await self._refresh_balances(market)
        return pairs

    async def settled(self) -> dict[str, list[tuple[str, Decimal, Decimal]]]:
        """Shares still held in settled markets: {condition id: [(asset id, shares, payout per share)]}.

        Winning shares pay 1, losing ones 0; neither can be sold any more, only redeemed.
        """
        held: dict[str, list[tuple[str, Decimal, Decimal]]] = {}
        async for position in self.client.list_positions(status="REDEEMABLE").iter_items():
            size = Decimal(position.current_size)
            if size > 0:
                held.setdefault(str(position.condition_id), []).append(
                    (str(position.asset_id), size, Decimal(position.current_price))
                )
        return held

    async def redeem(self, condition_id: str, market: MarketInfo | None = None) -> bool:
        """Collect a settled market's payout as pUSD. Gasless wallets need the Relayer API key."""
        from polymarket.errors import PolymarketError, UserInputError

        if self._merges_disabled:
            return False
        try:
            handle = await self.client.redeem_positions(condition_id=condition_id)
            await handle.wait()
        except UserInputError as error:
            log.warning("cannot redeem %s (claim it on polymarket.com): %s", condition_id, error)
            return False
        except PolymarketError as error:
            log.warning("redeem failed for %s, retrying later: %s", condition_id, error)
            return False
        await self._refresh_balances(market)
        return True

    async def _refresh_balances(self, market: MarketInfo | None) -> None:
        """Ask Polymarket to re-read our balances from the chain after a merge or a redemption.

        The order server keeps its own copy of each balance; after an on-chain merge it
        could still show the merged shares, and sells of them would be refused. The SDK
        does the same refresh after approvals, through the same internal request.
        """
        try:
            from polymarket._internal.actions.account import build_update_balance_allowance_request
            from polymarket._internal.wallet import signature_type_for

            ctx = self.client._ctx
            signature_type = signature_type_for(ctx.wallet_type)
            targets: list[tuple[str, str | None]] = [("COLLATERAL", None)]
            if market is not None:
                conditional = "CONDITIONAL-V2" if is_v2_asset(market.yes_asset, market.v2) else "CONDITIONAL"
                targets += [(conditional, market.yes_asset), (conditional, market.no_asset)]
            for asset_type, asset_id in targets:
                path, params = build_update_balance_allowance_request(
                    asset_type=asset_type, asset_id=asset_id, signature_type=signature_type
                )
                await ctx.secure_clob.get_bytes(path, params=params)
        except Exception as error:
            log.warning("balance refresh after a merge failed (balances may lag a few minutes): %s", error)

    async def heartbeat(self) -> None:
        """Dead-man switch: if no heartbeat reaches Polymarket for ~10 s, it cancels
        every open order of this API key. Covers crashes, sleep and lost internet."""
        from polymarket.errors import OrderHeartbeatMismatchError

        try:
            beat = await self.client.send_order_heartbeat(heartbeat_id=self._heartbeat_id)
        except OrderHeartbeatMismatchError as error:
            beat = await self.client.send_order_heartbeat(heartbeat_id=error.heartbeat_id)
        self._heartbeat_id = beat.heartbeat_id

    async def scoring(self, order_ids: list[str]) -> dict[str, bool]:
        if not order_ids:
            return {}
        return await self.client.get_orders_scoring(order_ids=order_ids)

    async def reward_percentages(self) -> dict[str, float]:
        """Polymarket's current share of each market's reward pool for this account."""
        return {str(cid): float(pct) for cid, pct in (await self.client.get_reward_percentages()).items()}

    async def held_markets(self) -> list[MarketInfo]:
        """Markets where the account holds at least one share (to unwind after a restart)."""
        from pmm.selector import market_from_gamma

        conditions = set()
        async for position in self.client.list_positions(status="OPEN").iter_items():
            if Decimal(position.current_size) >= ONE:
                conditions.add(str(position.condition_id))
        markets = []
        for condition_id in sorted(conditions):
            page = await self.client.list_markets(condition_ids=[condition_id], page_size=1).first_page()
            for item in page.items:
                info = market_from_gamma(item)
                if info is not None:
                    markets.append(info)
        return markets

    async def drain_fills(self) -> list[tuple[str, str, Decimal, Decimal, float]]:
        """Our maker fills since the last call: (asset id, side, price, shares, ts).

        Read from the account's trade history, so a fill is priced at the order that really
        filled, also when it settles after a requote. Every page since shortly before the
        newest trade seen is read (only the first page was before: fine for one market, not
        for a busy account).
        """
        after = max(self._since, self._newest_trade - TRADE_OVERLAP_SECONDS)
        trades = []
        # maker_address is required by the API (clob-openapi /data/trades); without it a deposit
        # wallet's trades could be looked up under the signing key's address instead.
        wallet = str(self.client.wallet)
        listing = self.client.list_account_trades(after=str(int(after)), maker_address=wallet)
        async for trade in listing.iter_items():
            trades.append(trade)
            if len(trades) >= MAX_TRADES_PER_READ:
                break
        if trades:
            newest = max(t.matched_at.timestamp() for t in trades)
            self._newest_trade = max(self._newest_trade, min(newest, time.time()))
        return parse_maker_fills(trades, wallet.lower(), self._since, self._seen_trades)

    async def earnings(self, date: str) -> dict[str, Decimal]:
        """Liquidity rewards paid for one UTC day (YYYY-MM-DD), per market.

        Payouts arrive as pUSD, the trading cash, a few minutes after 00:00 UTC (on-chain,
        2026-11-10), even though reward configs list USDC.e as their asset.
        """
        totals: dict[str, Decimal] = {}
        async for row in self.client.list_user_earnings_for_day(date=date).iter_items():
            key = str(row.condition_id)
            totals[key] = totals.get(key, ZERO) + Decimal(row.earnings)
        return totals

    async def close(self) -> None:
        await self.client.close()


def parse_maker_fills(
    trades: Any, wallet: str, since: float, seen: set[str]
) -> list[tuple[str, str, Decimal, Decimal, float]]:
    """Our side of each new trade: the maker orders that belong to ``wallet``."""
    fills = []
    for trade in trades:
        ts = trade.matched_at.timestamp()
        if trade.id in seen or ts < since or getattr(trade, "status", None) == "FAILED":
            continue  # a FAILED trade never settled: no shares changed hands
        seen.add(trade.id)
        for maker in trade.maker_orders:
            if str(maker.maker_address).lower() == wallet:
                fills.append(
                    (str(maker.asset_id), maker.side, Decimal(maker.price), Decimal(maker.matched_amount), ts)
                )
    return fills


class PaperExchange:
    """Simulated account on top of real public order books and real trade prints."""

    live = False
    LATE_FILL_SECONDS = 300.0  # trade feeds lag; prints this late can still fill cancelled orders
    PRINT_PAGE = 200

    def __init__(self, client: Any, cash: Decimal, clock: Callable[[], float] = time.time) -> None:
        self.client = client
        self.clock = clock
        self._cash = cash
        self._tokens: dict[str, Decimal] = {}
        self._orders: dict[str, Order] = {}
        self._born: dict[str, float] = {}
        self._dead: list[tuple[Order, float, float]] = []  # (order, placed, cancelled)
        self._markets: dict[str, MarketInfo] = {}
        self._books: dict[str, Book] = {}
        self._ids = itertools.count(1)
        self._print_since: dict[str, float] = {}
        self._seen_prints: set[tuple] = set()
        self.print_fills = 0
        self.cross_fills = 0
        self.max_print_lag = 0.0
        self._fill_log: list[tuple[str, str, Decimal, Decimal, float]] = []

    def register(self, market: MarketInfo) -> None:
        self._markets[market.yes_asset] = market
        self._markets[market.no_asset] = market
        self._print_since.setdefault(market.condition_id, self.clock())

    async def books(self, asset_ids: list[str]) -> dict[str, Book]:
        books = await fetch_books(self.client, asset_ids)
        await self.poll_prints()
        self.apply_books(books)
        return {asset: self._with_own_orders(asset, book) for asset, book in books.items()}

    def _with_own_orders(self, asset: str, book: Book) -> Book:
        """Show our paper orders in the book, as a live book would, so the bot's own-order
        handling runs in paper too."""
        market = self._markets.get(asset)
        if market is None:
            return book
        mine = [o for o in self._orders.values() if o.asset_id in (market.yes_asset, market.no_asset)]
        return overlay_orders(book, market, mine)

    async def poll_prints(self) -> None:
        """Fetch the newest real taker trades of every registered market and fill against them."""
        if not hasattr(self.client, "list_trades"):
            return
        markets = {m.condition_id: m for m in self._markets.values()}
        for condition_id, market in markets.items():
            try:
                page = await self.client.list_trades(
                    condition_id=condition_id, taker_only=True, page_size=self.PRINT_PAGE
                ).first_page()
            except Exception as error:  # paper mode keeps going without prints
                log.debug("trade feed failed for %s: %s", condition_id, error)
                continue
            since = self._print_since.get(condition_id, 0.0)
            prints = []
            for t in page.items:
                ts = t.timestamp.timestamp()
                key = (t.transaction_hash, str(t.asset_id), str(t.price), str(t.size), t.side)
                if ts < since or key in self._seen_prints:
                    continue
                self._seen_prints.add(key)
                self.max_print_lag = max(self.max_print_lag, self.clock() - ts)
                prints.append(
                    print_from_trade(
                        asset_id=str(t.asset_id),
                        side=t.side,
                        price=float(t.price),
                        size=float(t.size),
                        ts=ts,
                        yes_asset=market.yes_asset,
                    )
                )
            self.apply_prints(market, sorted(prints, key=lambda p: p.ts))

    def apply_prints(self, market: MarketInfo, prints: list[Print]) -> None:
        """Fill orders that were resting when each print happened, best price first."""
        assets = {market.yes_asset, market.no_asset}
        cutoff = self.clock() - self.LATE_FILL_SECONDS
        self._dead = [d for d in self._dead if d[2] >= cutoff]
        for p in prints:
            candidates: list[tuple[Order, bool]] = [
                (o, True) for o in self._orders.values() if o.asset_id in assets and self._born[o.id] <= p.ts
            ]
            candidates += [
                (o, False) for o, born, died in self._dead if o.asset_id in assets and born <= p.ts < died
            ]
            hit = []
            for order, alive in candidates:
                side, price = yes_terms(order.asset_id, order.side, order.price, market.yes_asset)
                if reaches(p, side, float(price)):
                    hit.append((price if side == "ask" else -price, order, alive))
            left = Decimal(str(p.size))
            for _, order, alive in sorted(hit, key=lambda h: h[0]):
                if left <= 0:
                    break
                size = min(left, order.size)
                if not alive:  # a late print on a cancelled order: its cash/shares may be reused
                    size = min(size, self._free_for(order))
                    if size <= 0:
                        continue
                self._fill(order, size, alive, ts=p.ts)
                self.print_fills += 1
                left -= size

    def apply_books(self, books: dict[str, Book]) -> None:
        """Store fresh books and fill every resting order the market moved through."""
        self._books.update(books)
        for order in list(self._orders.values()):
            market = self._markets.get(order.asset_id)
            book = self._books.get(market.yes_asset) if market else None
            if market is None or book is None:
                continue
            if self._crossed(order, market, book):
                self._fill(order, order.size, True)
                self.cross_fills += 1

    def cross_top(self, market: MarketInfo, best_bid: Decimal, best_ask: Decimal) -> None:
        """Fill orders a live top of book trades through, before the guard may pull them.

        Live, an order priced through ours is matched against ours at once: a bid at 0.25
        against our 0.247 ask is a fill, not a price move to run from (run L).
        """
        book = self._books.get(market.yes_asset)
        if book is None:
            return
        top = Book(
            bids=(Level(best_bid, Decimal(1)),),
            asks=(Level(best_ask, Decimal(1)),),
            tick=book.tick,
            min_order_size=book.min_order_size,
        )
        for order in list(self._orders.values()):
            if order.asset_id in (market.yes_asset, market.no_asset) and self._crossed(order, market, top):
                self._fill(order, order.size, True)
                self.cross_fills += 1

    @staticmethod
    def _crossed(order: Order, market: MarketInfo, book: Book) -> bool:
        is_yes = order.asset_id == market.yes_asset
        yes_price = order.price if is_yes else ONE - order.price
        yes_bid = (order.side == "BUY") == is_yes  # BUY YES or SELL NO
        if yes_bid:
            return book.best_ask is not None and book.best_ask <= yes_price
        return book.best_bid is not None and book.best_bid >= yes_price

    def _free_for(self, order: Order) -> Decimal:
        """Shares a cancelled order could still fill without overdrawing cash or tokens."""
        if order.side == "BUY":
            free_cash = self._cash - self._locked_cash()
            return max(ZERO, free_cash / order.price) if order.price > 0 else ZERO
        return max(ZERO, self._tokens.get(order.asset_id, ZERO) - self._locked_tokens(order.asset_id))

    async def drain_fills(self) -> list[tuple[str, str, Decimal, Decimal, float]]:
        """Fills since the last call: (asset id, side, price, shares, ts), exact."""
        fills, self._fill_log = self._fill_log, []
        return fills

    def _fill(self, order: Order, size: Decimal, alive: bool, ts: float | None = None) -> None:
        """``ts`` is when the trade happened: the print's time, which can be minutes before
        the trade feed reports it."""
        self._fill_log.append(
            (order.asset_id, order.side, order.price, size, self.clock() if ts is None else ts)
        )
        held = self._tokens.get(order.asset_id, ZERO)
        if order.side == "BUY":
            self._cash -= order.price * size
            self._tokens[order.asset_id] = held + size
        else:
            self._cash += order.price * size
            self._tokens[order.asset_id] = held - size
        rest = Order(order.id, order.asset_id, order.side, order.price, order.size - size)
        if alive:
            if rest.size > 0:
                self._orders[order.id] = rest
            else:
                del self._orders[order.id]
        else:
            self._dead = [(rest, b, d) if o.id == order.id else (o, b, d) for o, b, d in self._dead]
        log.info("[paper] filled %s %s @ %s", order.side, size, order.price)

    def _locked_cash(self) -> Decimal:
        return sum((o.price * o.size for o in self._orders.values() if o.side == "BUY"), ZERO)

    def _locked_tokens(self, asset_id: str) -> Decimal:
        return sum(
            (o.size for o in self._orders.values() if o.side == "SELL" and o.asset_id == asset_id),
            ZERO,
        )

    async def open_orders(self) -> list[Order]:
        return list(self._orders.values())

    async def place(self, order: DesiredOrder) -> str | None:
        market = self._markets.get(order.asset_id)
        if market is None:
            raise KeyError(f"unregistered asset {order.asset_id}")
        book = self._books.get(market.yes_asset)
        if order.size < (book.min_order_size if book else market.min_order_size):
            return None
        if order.side == "BUY" and order.price * order.size > self._cash - self._locked_cash():
            log.info("[paper] not enough cash for %s", order)
            return None
        if order.side == "SELL" and order.size > (
            self._tokens.get(order.asset_id, ZERO) - self._locked_tokens(order.asset_id)
        ):
            return None
        resting = Order(f"paper-{next(self._ids)}", order.asset_id, order.side, order.price, order.size)
        if book is not None and self._crossed(resting, market, book):
            return None  # post-only: would have taken liquidity
        self._orders[resting.id] = resting
        self._born[resting.id] = self.clock()
        return resting.id

    async def cancel(self, order_ids: list[str]) -> None:
        now = self.clock()
        for order_id in order_ids:
            order = self._orders.pop(order_id, None)
            if order is not None:
                self._dead.append((order, self._born.pop(order_id, now), now))

    async def cancel_market(self, market: MarketInfo) -> None:
        assets = {market.yes_asset, market.no_asset}
        await self.cancel([o.id for o in self._orders.values() if o.asset_id in assets])

    async def cancel_all(self) -> None:
        await self.cancel(list(self._orders))

    async def cash(self) -> Decimal:
        return self._cash

    async def inventory(self, market: MarketInfo) -> Inventory:
        return Inventory(self._tokens.get(market.yes_asset, ZERO), self._tokens.get(market.no_asset, ZERO))

    async def merge(self, market: MarketInfo) -> Decimal:
        pairs = (await self.inventory(market)).pairs
        if pairs <= ZERO:
            return ZERO
        self._tokens[market.yes_asset] -= pairs
        self._tokens[market.no_asset] -= pairs
        self._cash += pairs
        return pairs

    async def heartbeat(self) -> None:
        return None

    async def scoring(self, order_ids: list[str]) -> dict[str, bool]:
        return {}

    async def close(self) -> None:
        await self.client.close()
