"""Command line: ``python -m pmm <command>`` (or ``pmm <command>`` once installed)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from decimal import Decimal
from pathlib import Path

from pmm.awake import keep_awake
from pmm.config import Settings, load_settings

GEOBLOCK_URL = "https://polymarket.com/api/geoblock"
TIME_URL = "https://clob.polymarket.com/time"
MAX_CLOCK_SKEW_SECONDS = 10
RESTART_SECONDS = 30  # after a crash: wait 30 s, 60 s, ... up to 5 min before restarting
RESTART_MAX_SECONDS = 300


def geoblock() -> dict:
    import httpx

    return httpx.get(GEOBLOCK_URL, timeout=10).json()


def clock_skew() -> float:
    """Seconds this computer's clock runs ahead of Polymarket's (negative: behind).

    Every signed request carries the computer's time; a clock that is far off gets requests
    refused with errors that don't say why.
    """
    import time

    import httpx

    before = time.time()
    server = float(httpx.get(TIME_URL, timeout=10).text)
    return (before + time.time()) / 2 - server


def _public_client():
    from polymarket import AsyncPublicClient

    return AsyncPublicClient()


async def cmd_check(settings: Settings, _: argparse.Namespace) -> int:
    ok = True
    try:
        geo = geoblock()
        blocked = bool(geo.get("blocked"))
        print(
            f"IP {geo.get('ip')} -> {geo.get('country')}/{geo.get('region')}: "
            f"{'BLOCKED' if blocked else 'allowed'}"
        )
        ok &= not blocked
    except Exception as error:
        print(f"geoblock check failed: {error}")
        ok = False
    try:
        skew = clock_skew()
        print(f"computer clock vs Polymarket: {skew:+.0f} s")
        if abs(skew) > MAX_CLOCK_SKEW_SECONDS:
            print("  -> turn on automatic time sync in your computer's date & time settings")
            ok = False
    except Exception as error:
        print(f"clock check failed: {error}")
    if not settings.secrets.private_key:
        print("PM_PRIVATE_KEY not set: paper trading only (see docs/GUIDE.md, step 3).")
        return 0 if ok else 1

    from pmm.exchange import LiveExchange

    exchange = await LiveExchange.connect(settings.secrets)
    client = exchange.client
    try:
        print(f"wallet {client.wallet} ({client.wallet_type})")
        closed_only = await client.get_closed_only_mode()
        print(f"closed-only mode: {closed_only}")
        ok &= not closed_only
        print(f"pUSD balance: {await exchange.cash():.2f}")
        approvals = await client.get_trading_approvals_state()
        print(f"trading approvals complete: {approvals.is_fully_approved}")
        if not approvals.is_fully_approved:
            print("  -> run: python -m pmm setup-approvals")
        has_relayer = bool(settings.secrets.relayer_api_key)
        print(
            f"relayer API key: {'set' if has_relayer else 'missing (needed for merges on gasless wallets)'}"
        )
        cap = settings.capital.max_cash_usd
        usable = "the whole balance" if cap <= 0 else f"up to ${cap:.2f}"
        print(f"bot may use: {usable} (capital.max_cash_usd)")
        ok &= await _check_account_reads(exchange)
    finally:
        await exchange.close()
    print("ready" if ok else "NOT ready")
    return 0 if ok else 1


async def _check_account_reads(exchange) -> bool:
    """Run every read the live bot makes on the account once, so a broken one shows up here
    and not hours into a live run (several of them fail quietly inside the bot)."""
    from datetime import UTC, datetime, timedelta

    yesterday = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
    reads = [
        ("open orders", exchange.open_orders, lambda r: f"{len(r)} open"),
        ("held positions", exchange.held_markets, lambda r: f"{len(r)} markets with shares"),
        ("settled positions", exchange.settled, lambda r: f"{len(r)} markets to redeem"),
        ("account trades (fill feed)", exchange.drain_fills, lambda r: "readable"),
        (
            "live reward share",
            exchange.reward_percentages,
            lambda r: f"readable ({len(r)} markets earning now)",
        ),
        (
            f"rewards paid {yesterday}",
            lambda: exchange.earnings(yesterday),
            lambda r: f"${sum(r.values()):.2f}",
        ),
    ]
    ok = True
    for name, call, show in reads:
        try:
            print(f"{name}: {show(await call())}")
        except Exception as error:
            print(f"{name}: FAILED ({type(error).__name__}: {str(error)[:100]})")
            ok = False
    return ok


async def cmd_scan(settings: Settings, args: argparse.Namespace) -> int:
    from pmm.selector import scan

    cash = Decimal(str(args.cash)) if args.cash else settings.capital.paper_cash
    async with _public_client() as client:
        chosen, evaluated = await scan(client, settings, cash)
    priced = sorted(
        (c for c in evaluated if c.mid is not None),
        key=lambda c: (not c.eligible, -c.daily_return),
    )
    header = ("pool/day", "min", "band", "mid", "locks", "est/day", "ret/day")
    widths = (8, 5, 5, 5, 6, 7, 7)
    print(" ".join(f"{h:>{w}}" for h, w in zip(header, widths, strict=True)) + "  market / why not")
    for c in priced[: args.top]:
        m = c.market
        note = "; ".join(c.reasons) or "OK"
        if m.snipe:
            note = f"NEW POOL {m.pool_age_hours:.1f}h; {note}"
        print(
            f"{float(m.daily_rate):8.2f} {float(m.reward_min_size):5.0f} {float(m.reward_max_spread):5.3f} "
            f"{float(c.mid or 0):5.2f} {float(c.capital):6.2f} {c.expected_daily:7.2f} "
            f"{c.daily_return:7.2%}  {m.question[:60]}  [{note}]"
        )
    skipped = len(evaluated) - len(priced)
    print(f"\n{len(priced)} priced, {skipped} filtered before pricing (fast, ending soon, moving, excluded)")
    print("chosen:" if chosen else "chosen: none (nothing pays >= the $/day minimum for this bankroll)")
    for c in chosen:
        print(f"  {c.market.question[:80]}  ({c.market.condition_id})")
    return 0


async def cmd_costs(settings: Settings, args: argparse.Namespace) -> int:
    from pmm.selector import scan

    cash = Decimal(str(args.cash)) if args.cash else settings.capital.paper_cash
    fixed = settings.costs.fixed()
    fixed_day = fixed.per_day(float(cash))
    print(f"Bankroll ${cash:.0f}. Fixed costs (assumptions, set under [costs]):")
    print(
        f"  deposit ${fixed.deposit_usd:.2f} + withdrawal ${fixed.withdraw_usd:.2f}"
        f" + FX {fixed.fx_spread:.1%} over {fixed.horizon_days:.0f} days"
        f" + hosting ${fixed.infra_usd_month:.2f}/month = ${fixed_day:.3f}/day"
    )
    print("  trading fees: $0 (post-only maker orders); merges/approvals: $0 (gasless relayer)")
    print(f"  capital lock: {settings.costs.capital_rate:.0%}/year on cash in orders")
    async with _public_client() as client:
        _, evaluated = await scan(client, settings, cash)
    measured = sorted((c for c in evaluated if c.trading_daily is not None), key=lambda c: -c.net_daily)
    print(f"\n{'reward':>7} {'trading':>8} {'net':>7}  market")
    print("(trading = spread capture minus adverse selection, replayed on 7 days of real trades;")
    print(" * = no trade history, charged the unmeasured_cost_per_day prior instead)")
    for c in measured[: args.top]:
        flag = " " if c.measured else "*"
        row = f"{c.expected_daily:7.2f} {c.trading_daily:8.2f}{flag}{c.net_daily:7.2f}"
        print(f"{row}  {c.market.question[:70]}")
    nets = sorted((c.net_daily for c in measured if c.net_daily > 0), reverse=True)
    best = sum(nets[: settings.capital.max_markets])
    print(
        f"\nBreak-even: markets must net ${fixed_day:.2f}/day in total. "
        f"Best {settings.capital.max_markets} measured markets net ${best:.2f}/day before fixed costs."
    )
    return 0


async def cmd_run(settings: Settings, args: argparse.Namespace) -> int:
    live = args.live
    if live and not settings.runtime.live:
        print("--live needs `live = true` under [runtime] in your config too. Refusing.")
        return 2
    journal_path = settings.runtime.journal_path
    if not live:
        journal_path = str(Path(journal_path).with_name("paper-" + Path(journal_path).name))
    print(
        f"{'LIVE' if live else 'PAPER'} trading. Journal: {journal_path}. "
        f"Stop with Ctrl+C or by creating a file named {settings.risk.stop_file}."
    )
    if Path(settings.risk.stop_file).exists():
        print(f"A file named {settings.risk.stop_file} is here from an earlier stop: delete it to run.")
        return 2
    from pmm.runlock import AlreadyRunning, run_lock

    try:
        lock = run_lock(journal_path)
    except AlreadyRunning as error:
        print(error)
        return 2
    try:
        return await _run_loop(settings, args, live, journal_path)
    finally:
        if lock is not None:
            lock.close()


async def _run_loop(settings: Settings, args: argparse.Namespace, live: bool, journal_path: str) -> int:
    from pmm.bot import Bot
    from pmm.exchange import LiveExchange, PaperExchange
    from pmm.journal import Journal

    crashes = 0
    with keep_awake(live and settings.runtime.keep_awake) as awake:
        if awake != "off":
            print(f"keeping the computer awake while trading ({awake})")
        while True:
            if live:
                if geoblock().get("blocked"):
                    print("Polymarket blocks trading from this IP. Refusing to trade.")
                    return 2
                exchange = await LiveExchange.connect(settings.secrets)
                if await exchange.client.get_closed_only_mode():
                    print("Account is in closed-only mode. Refusing to trade.")
                    await exchange.close()
                    return 2
                data = exchange.client
            else:
                data = _public_client()
                exchange = PaperExchange(data, settings.capital.paper_cash)
            journal = Journal(journal_path)
            bot = Bot(settings, exchange, data, journal)
            try:
                await bot.run(max_steps=args.steps)
                return 1 if bot.halted else 0
            except (KeyboardInterrupt, asyncio.CancelledError):
                return 1 if bot.halted else 0
            except Exception:
                # An unattended run used to stay down after a crash. The bot's own exit
                # cancels its orders (and Polymarket's heartbeat does if even that fails).
                if not settings.runtime.restart_after_crash:
                    raise
                crashes += 1
                delay = min(RESTART_MAX_SECONDS, RESTART_SECONDS * crashes)
                logging.getLogger("pmm").exception(
                    "the bot crashed (%d so far): restarting in %d s", crashes, delay
                )
            finally:
                journal.close()
                await exchange.close()
            await asyncio.sleep(delay)


async def _with_live(settings: Settings, action) -> int:
    from pmm.exchange import LiveExchange

    exchange = await LiveExchange.connect(settings.secrets)
    try:
        await action(exchange)
    finally:
        await exchange.close()
    return 0


async def cmd_setup_approvals(settings: Settings, _: argparse.Namespace) -> int:
    async def action(exchange) -> None:
        handle = await exchange.client.setup_trading_approvals()
        await handle.wait()
        state = await exchange.client.get_trading_approvals_state()
        print(f"approvals complete: {state.is_fully_approved} (indexing can lag a few minutes)")

    return await _with_live(settings, action)


async def cmd_cancel_all(settings: Settings, _: argparse.Namespace) -> int:
    async def action(exchange) -> None:
        await exchange.cancel_all()
        print("all open orders cancelled")

    return await _with_live(settings, action)


async def cmd_merge(settings: Settings, _: argparse.Namespace) -> int:
    async def action(exchange) -> None:
        conditions = set()
        async for position in exchange.client.list_positions(status="MERGEABLE").iter_items():
            conditions.add(str(position.condition_id))
        for condition_id in sorted(conditions):
            handle = await exchange.client.merge_positions(condition_id=condition_id, amount="max")
            outcome = await handle.wait()
            print(f"merged {condition_id}: {outcome}")
        if not conditions:
            print("nothing to merge")

    return await _with_live(settings, action)


async def cmd_report(settings: Settings, args: argparse.Namespace) -> int:
    from pmm import report
    from pmm.journal import Journal

    path = args.journal or settings.runtime.journal_path
    if args.paper and not args.journal:
        path = str(Path(path).with_name("paper-" + Path(path).name))
    if not Path(path).exists():
        print(f"no journal at {path}")
        return 1
    journal = Journal(path)
    print(report.render(report.build(journal), journal))
    journal.close()
    return 0


async def cmd_status(settings: Settings, args: argparse.Namespace) -> int:
    """One screen while the bot runs: alive?, today's money vs the loss limit, the market, rewards."""
    import time
    from datetime import UTC, datetime

    from pmm.journal import Journal

    path = args.journal or settings.runtime.journal_path
    if args.paper and not args.journal:
        path = str(Path(path).with_name("paper-" + Path(path).name))
    if not Path(path).exists():
        print(f"no journal at {path}")
        return 1
    j = Journal(path)
    now = time.time()
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    last = j.rows("SELECT MAX(ts) FROM snapshots")[0][0]
    if last is None:
        print("no passes recorded yet")
        j.close()
        return 1
    alive = now - last < 120
    print(
        f"last pass {now - last:.0f} s ago: {'running' if alive else 'NOT running (or paused for the day)'}"
    )
    first = j.first_equity_since(midnight)
    latest = j.rows("SELECT equity, cash, inventory FROM equity ORDER BY ts DESC LIMIT 1")
    if first is not None and latest:
        start = first + j.flows_since(midnight)
        equity, cash, held = latest[0]
        floor = start - float(settings.risk.max_daily_loss_usd)
        print(
            f"today: ${start:.2f} -> ${equity:.2f} ({equity - start:+.2f}; "
            f"cash ${cash:.2f}, shares ${held:.2f}) | the daily loss limit stops it at ${floor:.2f}"
        )
    row = j.rows(
        "SELECT m.question, s.mid, s.bid, s.ask, s.est_daily, s.yes, s.no FROM snapshots s "
        "JOIN markets m USING (condition_id) ORDER BY s.ts DESC LIMIT 1"
    )
    if row:
        q, mid, bid, ask, est, yes, no = row[0]
        quotes = f"quotes {bid} / {ask}" if bid is not None and ask is not None else "paused"
        print(
            f"market: {q[:70]}\n  mid {mid:.3f}, {quotes}, est. ${est or 0:.2f}/day, "
            f"holding YES {yes:g} NO {no:g}"
        )
    share = j.rows("SELECT polymarket_pct, est_pct FROM reward_shares ORDER BY ts DESC LIMIT 1")
    if share:
        print(f"  Polymarket's live reward share {share[0][0]:.2f}% vs the bot's estimate {share[0][1]:.1f}%")
    checks = j.rows("SELECT detail FROM events WHERE kind = 'scoring' AND ts >= ?", (midnight,))
    if checks:
        ok = sum(int(d.split("/")[0]) for (d,) in checks)
        total = sum(int(d.split("/")[1]) for (d,) in checks)
        print(f"  orders scoring today: {ok} of {total} checked")
    fills = j.rows("SELECT COUNT(*), SUM(price * size) FROM fills WHERE ts >= ?", (midnight,))[0]
    events = dict(j.rows("SELECT kind, COUNT(*) FROM events WHERE ts >= ? GROUP BY kind", (midnight,)))
    print(
        f"today: {fills[0]} fills (${fills[1] or 0:.2f}), {events.get('error', 0)} errors, "
        f"{events.get('halt', 0)} loss-limit halts, {events.get('guard', 0)} guard pulls"
    )
    paid = j.rows("SELECT date, SUM(earnings) FROM rewards GROUP BY date ORDER BY date DESC LIMIT 3")
    if paid:
        print("rewards paid: " + ", ".join(f"{d} ${v:.2f}" for d, v in paid))
    j.close()
    return 0 if alive else 1


async def cmd_sim(settings: Settings, args: argparse.Namespace) -> int:
    from pmm import sim
    from pmm.exchange import book_from_sdk
    from pmm.models import MarketInfo
    from pmm.rewards import adjusted_mid, competitor_scores, max_spread_to_price

    async with _public_client() as client:
        market = await client.get_market(slug=args.slug)
        yes = str(market.outcomes.yes.token_id or market.outcomes.yes.position_id)
        no = str(market.outcomes.no.token_id or market.outcomes.no.position_id)
        max_spread = max_spread_to_price(market.rewards.rewards_max_spread)
        if not max_spread:
            print("this market has no reward band")
            return 1
        rate = sum((Decimal(r.rewards_daily_rate) for r in market.rewards.clob_rewards or ()), Decimal(0))
        info = MarketInfo(
            condition_id=str(market.condition_id),
            question=market.question or args.slug,
            yes_asset=yes,
            no_asset=no,
            reward_min_size=Decimal(market.rewards.rewards_min_size or 20),
            reward_max_spread=max_spread,
            daily_rate=rate,
        )
        book = book_from_sdk(await client.get_order_book(asset_id=yes))
        mid = adjusted_mid(book, info.reward_min_size)
        others = competitor_scores(book, info, mid) if mid is not None else (0.0, 0.0)
        mids = sim.minute_grid(await sim.price_points(client, yes, args.days))
        prints = await sim.trade_prints(client, info.condition_id, yes, args.days)
    if len(mids) < 60:
        print("not enough price history")
        return 1
    q, r = settings.quoting, settings.risk
    results = [
        sim.replay_trades(
            mids,
            prints,
            max_spread=float(max_spread),
            tick=float(book.tick),
            min_size=float(info.reward_min_size),
            min_order_size=float(book.min_order_size),
            daily_rate=float(rate),
            others_q=(others[0] + others[1]) / 2,
            band_fraction=float(b),
            size_multiplier=float(q.size_multiplier),
            skew_ticks_per_clip=q.skew_ticks_per_clip,
            max_skew_ticks=q.max_skew_ticks,
            max_inventory_usd=float(q.max_inventory_usd),
            budget=float(settings.capital.paper_cash) * (1 - settings.capital.reserve_fraction),
            vol_move_limit=r.vol_move_limit,
            cooldown_seconds=r.cooldown_seconds,
            guard_move=r.guard_move,
            max_one_day_change=settings.selection.max_one_day_change,
        )
        for b in args.bands.split(",")
    ]
    print(f"{info.question}  ({len(prints)} real trades, {len(mids) / 1440:.1f} days)")
    print(sim.render_trades(results, float(max_spread)))
    return 0


async def cmd_latency(settings: Settings, args: argparse.Namespace) -> int:
    import time

    from eth_account import Account
    from polymarket import AsyncPublicClient, AsyncSecureClient

    from pmm import latency

    try:
        blocked = bool(geoblock().get("blocked"))
    except Exception:
        blocked = True
    print(
        f"location: {'BLOCKED for trading here: orders will not be posted' if blocked else 'trading allowed'}"
    )
    key = Account.create().key.hex() if args.throwaway else settings.secrets.private_key
    if args.throwaway:
        print("using a throwaway empty wallet (random key, discarded afterwards)")
    elif key:
        print("using your configured wallet: heartbeat skipped; don't run this while the bot runs")
    else:
        print("no key: public calls only (add --throwaway to test login and order posting)")
    async with AsyncPublicClient() as public:
        secure = None
        timings = []
        if key:
            login = latency.Timing("login (derive API key)")
            start = time.perf_counter()
            wallet = Account.from_key(key).address if args.throwaway else settings.secrets.wallet
            try:
                secure = await AsyncSecureClient.create(private_key=key, wallet=wallet)
            except Exception as error:
                login.note = f"{type(error).__name__}: {str(error)[:70]}"
            login.ms.append((time.perf_counter() - start) * 1000)
            timings.append(login)
        try:
            timings += await latency.run_latency(
                public, secure, blocked, tries=args.tries, heartbeat=args.throwaway
            )
        finally:
            if secure is not None:
                await secure.close()
    print(latency.render(timings))
    return 0


COMMANDS = {
    "check": (cmd_check, "check location, wallet, balance and approvals"),
    "scan": (cmd_scan, "rank reward markets for your bankroll"),
    "costs": (cmd_costs, "every cost, measured on real trades, and the break-even"),
    "run": (cmd_run, "run the bot (paper unless --live)"),
    "report": (cmd_report, "rewards, fills and markouts per market from the journal"),
    "status": (cmd_status, "one screen: running?, today vs the loss limit, market, reward share"),
    "sim": (cmd_sim, "replay real prices and trades to compare quote distances"),
    "setup-approvals": (cmd_setup_approvals, "one-time token approvals for trading"),
    "cancel-all": (cmd_cancel_all, "cancel every open order"),
    "merge": (cmd_merge, "turn YES+NO pairs back into cash"),
    "latency": (cmd_latency, "time every API step; --throwaway posts a must-fail order from an empty wallet"),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pmm", description=__doc__)
    parser.add_argument("--config", default="config.toml", help="settings file (default config.toml)")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, (_, help_text) in COMMANDS.items():
        p = sub.add_parser(name, help=help_text)
        if name in ("scan", "costs"):
            p.add_argument("--cash", type=float, help="bankroll to size for (default paper_cash)")
            p.add_argument("--top", type=int, default=25)
        if name == "run":
            p.add_argument("--live", action="store_true", help="send real orders")
            p.add_argument("--steps", type=int, help="stop after N loops")
        if name in ("report", "status"):
            p.add_argument("--journal", help="journal file (default from config)")
            p.add_argument("--paper", action="store_true", help="read the paper-trading journal")
        if name == "latency":
            p.add_argument("--throwaway", action="store_true", help="random empty wallet, no keys needed")
            p.add_argument("--tries", type=int, default=5)
        if name == "sim":
            p.add_argument("slug", help="market slug from the polymarket.com URL")
            p.add_argument("--days", type=float, default=14)
            p.add_argument("--bands", default="0.2,0.4,0.6,0.8,1.0")
    args = parser.parse_args(argv)
    config = Path(args.config)
    if not config.exists():
        print(f"note: no {config} found, using the built-in defaults (copy config.small.toml to config.toml)")
    settings = load_settings(config if config.exists() else None)
    logging.basicConfig(
        level=settings.runtime.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    handler = COMMANDS[args.command][0]
    try:
        return asyncio.run(handler(settings, args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
