"""End-to-end loop on the paper exchange with scripted books."""

import asyncio
from decimal import Decimal as D

import pytest

from pmm.bot import Bot
from pmm.config import Settings
from pmm.exchange import PaperExchange
from pmm.journal import Journal
from tests.fakes import CID, NO, YES, FakeClient, book, market, sdk_book


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


@pytest.fixture
def setup(tmp_path):
    settings = Settings()
    settings.quoting.band_fraction = 0.5  # the price arithmetic below assumes 0.5
    # These tests check other mechanics; edge quoting and leaving after a fill (on by
    # default) are switched on explicitly where they are tested.
    settings.quoting.alone_band_fraction = 0
    settings.risk.burn_after_fill_hours = 0
    settings.risk.stop_file = str(tmp_path / "STOP")
    client = FakeClient({YES: book()})
    exchange = PaperExchange(client, D(110))
    journal = Journal(":memory:")
    clock = Clock()
    bot = Bot(settings, exchange, client, journal, clock=clock)
    bot.set_markets([market()])
    return bot, client, exchange, journal, clock


def run(coro):
    return asyncio.run(coro)


def test_first_step_quotes_both_sides(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())
    orders = run(exchange.open_orders())
    assert sorted((o.asset_id, o.side, o.price) for o in orders) == [
        (YES, "BUY", D("0.48")),
        (NO, "BUY", D("0.48")),
    ]
    assert journal.rows("SELECT COUNT(*) FROM snapshots")[0][0] == 1


def test_fill_is_journaled_and_inventory_is_offered_back(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())
    # someone sells YES down to our 0.48 bid (a 2.5 cent move: below the volatility limit)
    client.books[YES] = book(bids=(("0.47", 100),), asks=(("0.48", 100),))
    clock.t += 10
    run(bot.step())
    fills = journal.rows("SELECT outcome, side, price, size FROM fills")
    assert fills == [("YES", "BUY", 0.48, 20.0)]
    orders = {(o.asset_id, o.side) for o in run(exchange.open_orders())}
    assert (YES, "SELL") in orders  # exit the inventory instead of buying NO


def test_volatility_pulls_quotes(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())
    client.books[YES] = book(bids=(("0.40", 100),), asks=(("0.70", 100),))  # mid 0.55, no cross
    clock.t += 10
    run(bot.step())
    assert run(exchange.open_orders()) == []
    assert journal.rows("SELECT kind FROM events WHERE kind = 'pull'")


def test_guard_cancels_on_websocket_jump(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())
    run(bot.on_tick(YES, D("0.49"), D("0.51")))
    assert run(exchange.open_orders())
    run(bot.on_tick(YES, D("0.49"), D("0.50")))  # the others' ask drops a cent: mid -0.5c
    assert run(exchange.open_orders())
    run(bot.on_tick(YES, D("0.44"), D("0.46")))  # mid 0.50 -> 0.475
    assert run(exchange.open_orders()) == []
    # the REST book did not move (dust flashed through top of book): requote next pass
    assert not bot.risk.cooling_down(CID, clock.t)
    clock.t += 10
    run(bot.step())
    assert len(run(exchange.open_orders())) == 2


def test_guard_firing_during_a_pass_blocks_placement(setup):
    bot, client, exchange, journal, clock = setup
    bot.guard_fired[CID] = clock.t  # same instant the pass starts
    run(bot.step())
    assert run(exchange.open_orders()) == []
    clock.t += 10
    run(bot.step())
    assert len(run(exchange.open_orders())) == 2


def test_fetch_books_batches_and_skips_unknown_ids():
    from pmm.exchange import BOOK_BATCH, fetch_books

    calls = []

    class Client:
        async def get_order_books(self, *, asset_ids):
            calls.append(len(asset_ids))
            # real CLOB: unknown ids are silently left out, order is not preserved
            return tuple(sdk_book(a, book()) for a in reversed(asset_ids) if a != "unknown")

    ids = [str(i) for i in range(BOOK_BATCH + 5)] + ["unknown"]
    books = run(fetch_books(Client(), ids))
    assert calls == [BOOK_BATCH, 6]
    assert set(books) == set(ids) - {"unknown"}


def test_daily_loss_limit_halts_and_cancels(setup):
    bot, client, exchange, journal, clock = setup
    bot.s.risk.max_daily_loss_usd = D(5)
    bot.s.risk.loss_check_passes = 1  # every reading counts (smoothing has its own test)
    exchange._tokens = {YES: D(40)}  # held shares, worth $20 at 0.50
    run(bot.step())
    client.books[YES] = book(bids=(("0.29", 100),), asks=(("0.31", 100),))  # now worth $12: a real loss
    clock.t += 10
    run(bot.step())
    assert bot.halted
    assert run(exchange.open_orders()) == []


def test_merge_does_not_count_as_a_fill(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())
    exchange._tokens = {YES: D(20), NO: D(20)}
    exchange._cash -= D("19.20")
    clock.t += 10
    run(bot.step())
    fills_before = journal.rows("SELECT COUNT(*) FROM fills")[0][0]
    run(bot.merge_pairs())
    clock.t += 10
    run(bot.step())
    assert journal.rows("SELECT COUNT(*) FROM fills")[0][0] == fills_before
    assert run(exchange.inventory(market())).pairs == 0


def test_run_stops_on_stop_file_and_cleans_up(setup, tmp_path):
    bot, client, exchange, journal, clock = setup
    bot.s.runtime.refresh_seconds = 0
    bot.s.runtime.websocket_guard = False

    async def no_scan():
        bot._last_select = clock.t

    bot.select_markets = no_scan
    run(bot.run(max_steps=2))
    assert run(exchange.open_orders()) == []
    (tmp_path / "STOP").write_text("")
    run(bot.run(max_steps=5))
    assert journal.rows("SELECT COUNT(*) FROM snapshots")[0][0] == 2


def test_deselected_market_only_unwinds(setup):
    bot, client, exchange, journal, clock = setup
    exchange._tokens = {YES: D(20)}
    bot.set_markets([])
    bot.exiting = {CID: market()}
    exchange.register(market())
    run(bot.step())
    assert [(o.asset_id, o.side) for o in run(exchange.open_orders())] == [(YES, "SELL")]


def test_fill_that_settles_late_is_priced_from_the_last_quote(setup):
    bot, client, exchange, journal, clock = setup
    exchange.drain_fills = None  # an exchange without an exact fill feed: infer from balances
    run(bot.step())
    bot.resting = {CID: []}  # the order already left the book when the balance moved
    exchange._tokens = {YES: D(20)}
    clock.t += 10
    run(bot.step())
    assert journal.rows("SELECT outcome, side, price FROM fills") == [("YES", "BUY", 0.48)]


def test_fill_edge_uses_the_mid_while_the_order_rested(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())
    client.books[YES] = book(bids=(("0.47", 100),), asks=(("0.48", 100),))
    clock.t += 10
    run(bot.step())
    assert journal.rows("SELECT mid FROM fills") == [(0.50,)]


def test_leftover_positions_are_adopted_for_unwinding(setup):
    bot, client, exchange, journal, clock = setup
    other = market(condition_id="0x" + "ef" * 32, yes_asset="333", no_asset="444")

    async def held_markets():
        return [market(), other]

    exchange.held_markets = held_markets
    journal.market(other)  # the bot quoted it in an earlier run
    run(bot.adopt_positions())
    assert list(bot.exiting) == [other.condition_id]  # the quoted market is not "exiting"


def test_positions_the_bot_never_quoted_are_left_alone(setup):
    """Every position on the account was sold at start-up, the user's own bets included."""
    bot, client, exchange, journal, clock = setup
    own_bet = market(condition_id="0x" + "9e" * 32, yes_asset="555", no_asset="666")

    async def held_markets():
        return [own_bet]

    exchange.held_markets = held_markets
    run(bot.adopt_positions())
    assert bot.exiting == {}


def test_a_won_settled_market_is_redeemed_and_is_not_a_deposit(setup):
    """Settled shares can't be sold; winnings waited for a manual claim on the website."""
    bot, client, exchange, journal, clock = setup
    exchange._tokens = {YES: D(20)}  # worth $10 at 0.50
    for _ in range(3):
        run(bot.step())
        clock.t += 10
    redeemed = []

    async def settled():
        return {} if redeemed else {CID: [(YES, D(20), D(1))]}

    async def redeem(cid, m):
        redeemed.append(cid)
        exchange._tokens = {}
        exchange._cash += D(20)
        return True

    exchange.settled, exchange.redeem = settled, redeem
    client.books.pop(YES)  # a settled market has no book
    run(bot.redeem_settled())
    run(bot.redeem_settled())  # the next check must not redeem or count it twice
    for _ in range(3):
        run(bot.step())
        clock.t += 10
    assert redeemed == [CID]
    assert journal.rows("SELECT detail FROM events WHERE kind = 'redeem'") == [("20.0000",)]
    assert journal.rows("SELECT COUNT(*) FROM events WHERE kind = 'external_flow'")[0][0] == 0
    assert journal.rows("SELECT equity FROM equity ORDER BY ts DESC LIMIT 1")[0][0] == 130.0


def test_a_lost_settled_market_counts_against_the_loss_limit(setup):
    """It stayed valued at the last price, so the daily loss limit never saw the loss."""
    bot, client, exchange, journal, clock = setup
    bot.s.risk.max_daily_loss_usd = D(5)
    bot.s.risk.loss_check_passes = 1
    exchange._tokens = {NO: D(20)}  # worth $10 at 0.50
    run(bot.step())
    clock.t += 10

    async def settled():
        return {CID: [(NO, D(20), D(0))], "0x" + "9e" * 32: [("555", D(50), D(1))]}

    asked = []

    async def redeem(cid, m):  # e.g. no relayer key: the shares stay, worth nothing
        asked.append(cid)
        return False

    exchange.settled, exchange.redeem = settled, redeem
    client.books.pop(YES)
    run(bot.redeem_settled())
    assert asked == [CID]  # the other market is not this bot's: untouched
    assert bot._settled[CID] == D(1)  # YES won, so the NO shares pay 0
    run(bot.step())
    assert bot.halted


def test_a_market_whose_balance_lookup_fails_is_skipped(setup):
    bot, client, exchange, journal, clock = setup
    broken = market(condition_id="0x" + "ef" * 32, yes_asset="333", no_asset="444")
    bot.exiting[broken.condition_id] = broken
    original = exchange.inventory

    async def inventory(m):
        if m.condition_id == broken.condition_id:
            raise RuntimeError("v2 asset")
        return await original(m)

    exchange.inventory = inventory
    run(bot.step())
    assert len(run(exchange.open_orders())) == 2


def test_a_cut_reward_pool_is_noticed_within_a_minute(setup):
    """r13: a pool went from $27 to $2/day with its minimum size raised from 20 to 50; the bot
    read it at the next scan, up to 10 minutes later, and counted the old rate until then."""
    from tests.fakes import reward_market

    bot, client, exchange, journal, clock = setup
    bot.set_markets([market(market_id="42")])
    bot._last_select = clock.t
    client.reward_markets = [reward_market(rate=2, min_size=50)]
    run(bot.refresh_reward_terms())
    assert bot.markets[CID].daily_rate == D(10)  # checked a moment ago: not yet
    clock.t += 61
    run(bot.refresh_reward_terms())
    assert (bot.markets[CID].daily_rate, bot.markets[CID].reward_min_size) == (D(2), D(50))
    assert journal.rows("SELECT detail FROM events WHERE kind = 'terms'") == [
        ("$10/day, min 20, band 0.04 -> $2/day, min 50, band 0.04",)
    ]
    assert bot._last_select == float("-inf")  # choose markets again now
    run(bot.step())
    est, rule = journal.rows("SELECT est_daily, formula_daily FROM snapshots")[-1]
    assert est <= rule <= 2  # the estimate is counted at the new rate


def test_better_or_unreadable_reward_terms_do_not_force_a_rescan(setup):
    from tests.fakes import reward_market

    bot, client, exchange, journal, clock = setup
    bot.set_markets([market(market_id="42")])
    bot._last_select = clock.t
    client.reward_markets = [reward_market(rate=12)]
    clock.t += 61
    run(bot.refresh_reward_terms())
    assert bot.markets[CID].daily_rate == D(12)  # a raise is counted...
    assert bot._last_select == clock.t - 61  # ...but nothing has to change now
    client.reward_markets = []  # not listed in this answer: unknown, the next scan decides
    client.list_reward_markets = lambda **kwargs: (_ for _ in ()).throw(RuntimeError("offline"))
    clock.t += 61
    run(bot.refresh_reward_terms())
    assert bot.markets[CID].daily_rate == D(12)
    assert journal.rows("SELECT COUNT(*) FROM events WHERE kind = 'terms'")[0][0] == 1


def test_snipe_markets_hold_less_inventory(setup):
    from dataclasses import replace

    bot, client, exchange, journal, clock = setup
    bot.s.selection.snipe_max_inventory_usd = D(10)
    assert bot._params_for(market()).max_inventory_usd == bot.params.max_inventory_usd
    assert bot._params_for(replace(market(), snipe=True)).max_inventory_usd == D(10)


def test_per_market_band_is_used_for_quoting(setup):
    from dataclasses import replace

    bot, client, exchange, journal, clock = setup
    assert bot._params_for(replace(market(), band_fraction=0.4)).band_fraction == 0.4


def test_guard_fires_before_the_price_reaches_our_orders(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())
    ref = bot.quoted_mid[YES]
    quoted, threshold = ref.mid, ref.threshold
    bid = max(o.price for o in run(exchange.open_orders()) if o.asset_id == YES)
    assert threshold < quoted - bid  # fires before the mid reaches our bid
    assert threshold < D("0.03")  # tighter than the old fixed 3c
    run(bot.on_tick(YES, ref.bid, ref.ask - threshold))  # others' mid moves threshold / 2
    assert run(exchange.open_orders())  # small wiggle: quotes stay
    run(bot.on_tick(YES, ref.bid, ref.ask - 2 * threshold))  # ... and a full threshold
    assert run(exchange.open_orders()) == []  # pulled before the bid could fill


def test_pauses_are_logged_even_without_open_orders_and_resume(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())
    run(bot.on_tick(YES, D("0.44"), D("0.46")))  # guard cancels everything first
    assert run(exchange.open_orders()) == []
    bot.risk.start_cooldown(CID, clock.t)
    clock.t += 10
    run(bot.step())
    kinds = [k for (k,) in journal.rows("SELECT kind FROM events ORDER BY ts")]
    assert "pause" in kinds  # logged although no orders were left to pull
    paused = journal.rows("SELECT bid, ask, est_daily FROM snapshots ORDER BY ts DESC LIMIT 1")
    assert paused == [(None, None, 0.0)]  # paused markets stay visible
    clock.t += bot.s.risk.cooldown_seconds + 10
    run(bot.step())
    assert [k for (k,) in journal.rows("SELECT kind FROM events")][-1] == "resume"


def test_stuck_markets_are_swapped_out_at_the_next_rescan(setup, monkeypatch):
    import pmm.bot as botmod

    bot, client, exchange, journal, clock = setup
    for i in range(181):  # a full 30-min window, three passes in four paused
        bot._note_pause(CID, clock.t + i * 10, "price moving" if i % 4 else None, market())
    clock.t += 1800
    assert bot.paused_fraction(CID) == pytest.approx(0.75, abs=0.01)
    assert bot.paused_seconds(CID) > 900
    seen = {}

    async def fake_scan(*args, **kwargs):
        seen.update(kwargs)
        return [], []

    monkeypatch.setattr(botmod, "scan", fake_scan)
    run(bot.select_markets())
    assert CID in seen["exclude"] and CID not in seen["incumbents"]
    assert ("stuck",) in journal.rows("SELECT kind FROM events")


def test_dust_left_after_exiting_still_counts_in_equity(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())
    exchange._tokens = {YES: D("0.58")}  # a fill too small to sell (min order 5)
    bot.set_markets([])
    clock.t += 10
    run(bot.step())  # exits the market, keeps the dust
    assert CID in bot.dust
    clock.t += 10
    run(bot.step())
    cash, inventory = journal.rows("SELECT cash, inventory FROM equity ORDER BY ts DESC LIMIT 1")[0]
    assert inventory == pytest.approx(0.58 * 0.50)  # valued at the mid, not dropped
    exchange._tokens = {}  # merged or redeemed
    clock.t += 10
    run(bot.step())
    assert CID not in bot.dust


def test_stuck_markets_and_their_event_stay_excluded_for_a_while(setup, monkeypatch):
    from dataclasses import replace

    import pmm.bot as botmod

    bot, client, exchange, journal, clock = setup
    bot.markets = {CID: replace(market(), event_id="ev1")}
    for i in range(181):
        bot._note_pause(CID, clock.t + i * 10, "price moving", market())
    calls = []

    async def fake_scan(*args, **kwargs):
        calls.append(kwargs)
        return [], []

    monkeypatch.setattr(botmod, "scan", fake_scan)
    run(bot.select_markets())  # marks it stuck
    bot.markets = {}  # it was swapped out
    clock.t += 30 * 60
    run(bot.select_markets())  # 30 min later: still excluded, siblings too
    assert CID in calls[-1]["exclude"] and "ev1" in calls[-1]["exclude_events"]
    clock.t += 31 * 60
    run(bot.select_markets())  # after 61 min it may come back
    assert CID not in calls[-1]["exclude"] and not calls[-1]["exclude_events"]


def test_a_dropped_connection_is_retried_at_once(setup, monkeypatch):
    bot, client, exchange, journal, clock = setup
    bot.s.runtime.websocket_guard = False

    class TransportError(Exception):
        pass

    calls = {"step": 0, "sleep": 0}
    real_step = bot.step

    async def flaky_step():
        calls["step"] += 1
        if calls["step"] == 1:
            raise TransportError("Request failed")
        await real_step()

    async def no_select():
        bot._last_select = clock.t

    async def fake_sleep(_):
        calls["sleep"] += 1

    bot.step = flaky_step
    bot.select_markets = no_select
    monkeypatch.setattr("pmm.bot.asyncio.sleep", fake_sleep)
    run(bot.run(max_steps=1))
    assert calls == {"step": 2, "sleep": 0}  # retried without waiting a pass


def test_dropped_incumbents_are_logged_with_the_reason(setup, monkeypatch):
    import pmm.bot as botmod
    from pmm.selector import Candidate

    bot, client, exchange, journal, clock = setup
    gone = Candidate(market(), reasons=["book 5.0x wider than the reward band"])

    async def fake_scan(*args, **kwargs):
        return [], [gone]

    monkeypatch.setattr(botmod, "scan", fake_scan)
    run(bot.select_markets())
    assert journal.rows("SELECT kind, detail FROM events WHERE kind = 'dropped'") == [
        ("dropped", "book 5.0x wider than the reward band")
    ]


def test_each_market_gets_the_cash_it_was_chosen_with(setup):
    bot, client, exchange, journal, clock = setup
    big = market(condition_id="big", yes_asset="b1", no_asset="b2")
    bot.markets = {CID: market(), "big": big}
    bot.planned_capital = {CID: D(18), "big": D(46)}
    budgets = bot._budgets(D(88))
    assert budgets["big"] == pytest.approx(D("50.6"))  # 46 + 10%, not an equal $44 split
    assert budgets[CID] == pytest.approx(D("19.8"))
    squeezed = bot._budgets(D(32))  # less cash than planned: scaled, still proportional
    assert squeezed["big"] / squeezed[CID] == pytest.approx(D(46) / D(18))


def test_a_paused_market_being_left_still_finishes_its_exit(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())
    bot.set_markets([])  # deselected while it can't quote
    bot.risk.start_cooldown(CID, clock.t)
    clock.t += 10
    run(bot.step())
    assert CID not in bot.exiting
    assert ("exited",) in journal.rows("SELECT kind FROM events")


def test_exact_fills_are_priced_at_the_order_that_filled(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())  # bid 0.48 resting on the paper exchange
    bot.resting[CID] = [o for o in bot.resting[CID]]  # the bot's view...
    bot.last_quote = {k: D("0.47") for k in bot.last_quote}  # ...was requoted meanwhile
    client.books[YES] = book(bids=(("0.47", 100),), asks=(("0.48", 100),))
    clock.t += 10
    run(bot.step())
    assert journal.rows("SELECT side, price FROM fills") == [("BUY", 0.48)]


def test_stuck_exclusions_survive_a_restart(setup):
    from pmm.bot import Bot

    bot, client, exchange, journal, clock = setup
    journal.save_stuck("market", CID, clock.t + 600)
    journal.save_stuck("event", "ev1", clock.t + 600)
    journal.save_stuck("market", "old", clock.t - 1)  # already expired
    again = Bot(bot.s, exchange, client, journal, clock=clock)
    assert again._stuck_until == {CID: clock.t + 600}
    assert again._stuck_events == {"ev1": clock.t + 600}


def test_one_cooldown_right_after_joining_is_not_stuck(setup, monkeypatch):
    import pmm.bot as botmod

    bot, client, exchange, journal, clock = setup
    for i in range(61):  # joined 10 min ago, paused 9 of them: one ordinary cooldown
        bot._note_pause(CID, clock.t + i * 10, "price moving" if 2 < i < 57 else None, market())
    clock.t += 600
    assert bot.paused_fraction(CID) > 0.5  # the old rule swapped this out (run H)
    seen = {}

    async def fake_scan(*args, **kwargs):
        seen.update(kwargs)
        return [], []

    monkeypatch.setattr(botmod, "scan", fake_scan)
    run(bot.select_markets())
    assert CID not in seen["exclude"] and CID in seen["incumbents"]
    # nor is it valued as if it were paused 90% of the time: 9 of the 30-min window
    assert seen["quote_share"][CID] == pytest.approx(1 - 540 / 1800, abs=0.01)


def test_repeat_offenders_stay_out_longer(setup, monkeypatch):
    from dataclasses import replace

    import pmm.bot as botmod

    async def fake_scan(*args, **kwargs):
        return [], []

    monkeypatch.setattr(botmod, "scan", fake_scan)
    bot, client, exchange, journal, clock = setup
    lengths = []
    for _ in range(3):
        bot.set_markets([replace(market(), event_id="e1")])
        bot._pause_log.clear()
        for i in range(181):
            bot._note_pause(CID, clock.t + i * 10, "price moving", market())
        clock.t += 1800
        run(bot.select_markets())
        lengths.append(round((bot._stuck_until[CID] - clock.t) / 60))
        assert bot._stuck_events["e1"] == bot._stuck_until[CID]
        clock.t += 60
    assert lengths == [60, 120, 240]


def test_own_orders_in_the_book_do_not_drag_the_mid(setup):
    """Alone in a wide book, our quotes are the top of book. With an inventory skew the
    quotes moved, the mid followed them, and the quotes walked a tick every pass."""
    bot, client, exchange, journal, clock = setup
    client.books[YES] = book(bids=(("0.40", 100),), asks=(("0.60", 100),))
    run(bot.step())
    exchange._tokens = {YES: D(20)}  # long one clip: skew one tick down
    asks = []
    for _ in range(5):
        clock.t += 10
        run(bot.step())
        asks.append(min(o.price for o in run(exchange.open_orders()) if o.side == "SELL"))
    assert asks == [D("0.51")] * 5
    assert not journal.rows("SELECT kind FROM events WHERE kind = 'pause'")


def test_guard_reads_a_feed_that_shows_our_own_orders(setup):
    bot, client, exchange, journal, clock = setup
    client.books[YES] = book(bids=(("0.40", 100),), asks=(("0.60", 100),))
    run(bot.step())  # alone: our 0.48 / 0.52 are the live top of book
    run(bot.on_tick(YES, D("0.48"), D("0.52")))  # the feed shows our own quotes
    assert run(exchange.open_orders())
    run(bot.on_tick(YES, D("0.40"), D("0.52")))  # between cancelling and replacing our bid
    assert run(exchange.open_orders())
    run(bot.on_tick(YES, D("0.48"), D("0.49")))  # someone offers inside our ask
    assert run(exchange.open_orders()) == []


def test_a_late_reported_fill_keeps_its_trade_time_and_the_mid_back_then(tmp_path):
    """Run K: the trade feed reported a print 5 min late; the fill was stamped with the
    mid of 5 min later (0.45 against a 0.32 sell), which faked a -$2.60 markout."""
    from pmm.fills import Print

    settings = Settings()
    settings.quoting.band_fraction = 0.5
    settings.risk.stop_file = str(tmp_path / "STOP")
    client = FakeClient({YES: book()})
    clock = Clock()
    exchange = PaperExchange(client, D(110), clock=clock)
    journal = Journal(":memory:")
    bot = Bot(settings, exchange, client, journal, clock=clock)
    bot.set_markets([market()])
    start = clock.t
    run(bot.step())  # bid 0.48 rests with the mid at 0.50
    client.books[YES] = book(bids=(("0.50", 100),), asks=(("0.52", 100),))  # mid 0.51, nothing crossed
    for _ in range(3):
        clock.t += 10
        run(bot.step())  # requoted around 0.51: the 0.48 bid is cancelled
    exchange.apply_prints(market(), [Print(ts=start + 5, yes_price=0.48, direction=-1, size=20.0)])
    clock.t += 10
    run(bot.step())
    assert journal.rows("SELECT ts, price, mid FROM fills") == [(start + 5, 0.48, 0.50)]


def test_a_price_through_our_quote_fills_before_the_guard_pulls(setup):
    """Run L: a bid at 0.25 appeared over our 0.247 ask. Live, that is a fill at once;
    paper let the guard cancel the order first."""
    bot, client, exchange, journal, clock = setup
    run(bot.step())  # quotes 0.48 / 0.52 around 0.50
    run(bot.on_tick(YES, D("0.53"), D("0.55")))  # someone bids through our 0.52 ask
    assert run(exchange.open_orders()) == []  # the guard still pulls the rest
    clock.t += 10
    run(bot.step())
    assert journal.rows("SELECT outcome, side, price FROM fills") == [("NO", "BUY", 0.48)]


def test_an_empty_book_has_no_price_to_quote_around(setup):
    """Run M: a brand-new market at 0.01 / 0.99 read as a 0.50 mid; we bid 0.47 and were
    filled when real traders arrived at 0.21 / 0.27."""
    bot, client, exchange, journal, clock = setup
    client.books[YES] = book(bids=(("0.01", 226),), asks=(("0.99", 226),))
    run(bot.step())
    assert run(exchange.open_orders()) == []
    assert ("pause",) in journal.rows("SELECT kind FROM events")


def test_a_flash_in_the_book_holds_quotes_for_one_pass_only(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())  # quotes around 0.50
    client.books[YES] = book(bids=(("0.49", 100),), asks=(("0.58", 100),))  # an ask flashes: mid 0.535
    clock.t += 10
    run(bot.step())
    assert run(exchange.open_orders()) == []  # held back while it's unconfirmed
    client.books[YES] = book()  # gone again
    clock.t += 10
    run(bot.step())
    assert len(run(exchange.open_orders())) == 2  # quoting again after one pass, no 10-min pause
    assert not bot.risk.cooling_down(CID, clock.t)


def test_a_late_fill_after_leaving_a_market_is_valued_and_sold(tmp_path):
    """Run N: a fill reported after the bot had left MetaMask counted as $0 and the daily
    loss limit halted the bot on a loss that did not exist."""
    from pmm.fills import Print

    settings = Settings()
    settings.quoting.band_fraction = 0.5
    settings.risk.stop_file = str(tmp_path / "STOP")
    client = FakeClient({YES: book()})
    clock = Clock()
    exchange = PaperExchange(client, D(110), clock=clock)
    journal = Journal(":memory:")
    bot = Bot(settings, exchange, client, journal, clock=clock)
    bot.set_markets([market()])
    start = clock.t
    run(bot.step())  # bid 0.48 rests
    bot.set_markets([])
    clock.t += 10
    run(bot.step())  # flat: the market is left, its orders cancelled
    assert CID not in bot.exiting and CID not in bot.markets
    exchange.apply_prints(market(), [Print(ts=start + 5, yes_price=0.48, direction=-1, size=20.0)])
    clock.t += 10
    run(bot.step())
    assert not bot.halted
    assert CID in bot.exiting  # tracked again, to be sold
    cash, inventory = journal.rows("SELECT cash, inventory FROM equity ORDER BY ts DESC LIMIT 1")[0]
    assert inventory == pytest.approx(10.0)  # 20 YES at the 0.50 mid, not $0
    assert any(o.side == "SELL" for o in run(exchange.open_orders()))


def test_alone_in_the_band_quotes_at_the_far_edge(setup):
    bot, client, exchange, journal, clock = setup
    bot.s.quoting.alone_band_fraction = 0.9
    client.books[YES] = book(bids=(("0.40", 100),), asks=(("0.60", 100),))  # nobody in the band
    run(bot.step())
    prices = sorted((o.asset_id, o.price) for o in run(exchange.open_orders()))
    # 0.9 x 4c from 0.50 rounds to 0.46: on the band edge, scoring nothing; 0.47 is the
    # farthest price that still scores (the normal distance would be 0.48)
    assert prices == [(YES, D("0.47")), (NO, D("0.47"))]


def test_with_competition_the_normal_distance_stays(setup):
    bot, client, exchange, journal, clock = setup
    bot.s.quoting.alone_band_fraction = 0.9
    run(bot.step())  # others at 0.49 / 0.51 with 100 shares each
    prices = sorted((o.asset_id, o.price) for o in run(exchange.open_orders()))
    assert prices == [(YES, D("0.48")), (NO, D("0.48"))]


def test_a_fill_burns_the_market_when_configured(setup):
    from dataclasses import replace

    bot, client, exchange, journal, clock = setup
    bot.s.risk.burn_after_fill_hours = 24
    bot.set_markets([replace(market(), event_id="e1")])
    run(bot.step())
    client.books[YES] = book(bids=(("0.47", 100),), asks=(("0.48", 100),))  # sells through our 0.48 bid
    clock.t += 10
    run(bot.step())
    assert journal.rows("SELECT side FROM fills") == [("BUY",)]
    assert CID in bot.exiting and CID not in bot.markets
    assert bot._stuck_until[CID] == pytest.approx(clock.t + 24 * 3600, abs=60)
    assert "e1" in bot._stuck_events
    orders = run(exchange.open_orders())
    assert orders and all(o.side == "SELL" for o in orders)  # only unwinding


def test_quiet_hours_pull_quotes_without_counting_as_stuck(setup, tmp_path):
    from datetime import UTC, datetime

    bot, client, exchange, journal, clock = setup
    bot.s.risk.quiet_hours_utc = [[15, 18]]
    bot.now = lambda: datetime(2026, 11, 3, 14, 59, tzinfo=UTC)
    run(bot.step())
    assert len(run(exchange.open_orders())) == 2
    bot.now = lambda: datetime(2026, 11, 3, 15, 0, tzinfo=UTC)
    for _ in range(200):  # over half an hour of quiet passes
        clock.t += 10
        run(bot.step())
    assert run(exchange.open_orders()) == []
    assert bot.paused_seconds(CID) == 0  # the stuck rule doesn't see it
    bot.now = lambda: datetime(2026, 11, 3, 18, 0, tzinfo=UTC)
    clock.t += 10
    run(bot.step())
    assert len(run(exchange.open_orders())) == 2


def test_a_paused_market_keeps_selling_held_shares_at_the_cheapest_other_price(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())
    exchange._tokens = {NO: D(20)}  # holding 20 NO, as run small30mid did
    bot.risk.start_cooldown(CID, clock.t)
    clock.t += 10
    run(bot.step())
    orders = [(o.asset_id, o.side, o.price, o.size) for o in run(exchange.open_orders())]
    assert orders == [(NO, "SELL", D("0.51"), D(20))]  # others bid YES 0.49 -> NO offered at 0.51
    assert journal.rows("SELECT COUNT(*) FROM events WHERE kind = 'pull'")[0][0] == 1
    clock.t += 10
    run(bot.step())  # still paused: the same sell stays, no new pull
    assert [(o.side, o.price) for o in run(exchange.open_orders())] == [("SELL", D("0.51"))]
    assert journal.rows("SELECT COUNT(*) FROM events WHERE kind = 'pull'")[0][0] == 1
    bot.s.risk.exit_during_pause = False
    clock.t += 10
    run(bot.step())
    assert run(exchange.open_orders()) == []  # the old behaviour: everything pulled


def test_rescans_get_what_a_market_paid_while_quoted(setup, monkeypatch):
    import pmm.bot as botmod

    bot, client, exchange, journal, clock = setup
    for _ in range(31):  # five minutes of two-sided quoting
        run(bot.step())
        clock.t += 10
    paid = bot.realized_daily(clock.t)
    snaps = [e for (e,) in journal.rows("SELECT est_daily FROM snapshots")]
    assert paid[CID] == pytest.approx(sum(snaps) / len(snaps))
    seen = {}

    async def fake_scan(*args, **kwargs):
        seen.update(kwargs)
        return [], []

    monkeypatch.setattr(botmod, "scan", fake_scan)
    run(bot.select_markets())
    assert seen["realized"] == paid
    assert bot.realized_daily(clock.t + 4 * 3600) == {}  # older than realized_hours: forgotten


def test_a_thin_book_flicker_does_not_mark_held_shares_down(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())
    exchange._tokens = {NO: D(20)}  # 20 NO, worth about 0.51 at a 0.49 / 0.51 book
    clock.t += 10
    run(bot.step())
    held = journal.rows("SELECT inventory FROM equity ORDER BY ts DESC LIMIT 1")[0][0]
    assert held == pytest.approx(10.0)
    # the 0.51 ask leaves; the next seller is at 0.93 (the size-adjusted mid reads 0.71)
    from dataclasses import replace

    # and the book's market-wide last trade is a NO print (2026-11-08 22:21): ignore it
    client.books[YES] = replace(book(bids=(("0.49", 100),), asks=(("0.93", 100),)), last_trade=D("0.76"))
    clock.t += 10
    run(bot.step())
    held = journal.rows("SELECT inventory FROM equity ORDER BY ts DESC LIMIT 1")[0][0]
    assert held == pytest.approx(10.0)  # still the last tight-book price, 0.50
    clock.t += 7200  # hours later, still wide around the old price: still 0.50
    run(bot.step())
    held = journal.rows("SELECT inventory FROM equity ORDER BY ts DESC LIMIT 1")[0][0]
    assert held == pytest.approx(10.0)
    # someone now bids 0.70 for YES: the price has moved past 0.50, NO is worth at most 0.30
    client.books[YES] = book(bids=(("0.70", 100),), asks=(("0.93", 100),))
    clock.t += 10
    run(bot.step())
    held = journal.rows("SELECT inventory FROM equity ORDER BY ts DESC LIMIT 1")[0][0]
    assert held == pytest.approx(6.0)


# --- pre-live review (2026-11-09): live-only paths the paper runs never exercised ---------


def test_a_failed_merge_check_does_not_stop_the_bot(setup):
    """Live merges read balances over the network; a dropped connection there escaped
    ``run`` and ended the whole process (paper merges never touch the network)."""
    bot, client, exchange, journal, clock = setup

    async def broken(market):
        raise ConnectionError("proxy reset")

    exchange.merge = broken
    run(bot.merge_pairs())  # logged, retried at the next merge check
    assert bot._last_merge == clock.t


def test_rewards_are_refetched_every_hour_for_recent_days(setup):
    """A day's payout can appear hours after midnight; one look at 00:00 lost it for good."""
    from datetime import UTC, datetime

    bot, client, exchange, journal, clock = setup
    bot.now = lambda: datetime(2026, 11, 11, 0, 5, tzinfo=UTC)
    published: dict[str, dict[str, D]] = {}
    asked: list[str] = []

    async def earnings(day):
        asked.append(day)
        return published.get(day, {})

    exchange.earnings = earnings
    run(bot.record_rewards())
    assert asked == ["2026-11-11", "2026-11-10", "2026-11-09"]
    assert journal.rows("SELECT * FROM rewards") == []
    published["2026-11-10"] = {CID: D("1.25")}  # paid at 00:40
    clock.t += 1800
    run(bot.record_rewards())  # within the hour: no new request
    assert len(asked) == 3
    clock.t += 1800
    run(bot.record_rewards())
    assert journal.rows("SELECT * FROM rewards") == [("2026-11-10", CID, 1.25)]


def test_scoring_checks_are_journaled_per_market(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())
    ids = [o.id for o in bot.resting[CID]]

    async def scoring(order_ids):
        return {order_id: order_id == ids[0] for order_id in order_ids}

    exchange.scoring = scoring
    run(bot.check_scoring())
    assert journal.rows("SELECT condition_id, detail FROM events WHERE kind = 'scoring'") == [(CID, "1/2")]
    assert journal.rows("SELECT detail FROM events WHERE kind = 'not_scoring'") == [(ids[1],)]


def test_the_cash_cap_keeps_a_bigger_wallet_trading_like_a_small_one(setup):
    bot, client, exchange, journal, clock = setup
    assert bot._usable_cash(D(110)) == D(110)  # 0 = no cap
    bot.s.capital.max_cash_usd = D(43)
    bot._held_value = D(9)  # shares bought earlier count against the cap
    assert bot._usable_cash(D(101)) == D(34)
    assert bot._usable_cash(D(20)) == D(20)
    bot.s.capital.max_cash_usd = D(10)  # $8 to spend: a 20-share quote locks $9.60
    bot._held_value = D(0)
    run(bot.step())
    assert [o for o in run(exchange.open_orders()) if o.side == "BUY"] == []


def test_a_restart_on_the_same_day_keeps_the_daily_loss_limit(tmp_path):
    """A halt exits the process; restarting it the same UTC day used to reset the limit."""
    from datetime import UTC, datetime

    settings = Settings()
    settings.quoting.band_fraction = 0.5
    settings.risk.stop_file = str(tmp_path / "STOP")
    settings.risk.max_daily_loss_usd = D(5)
    settings.risk.loss_check_passes = 1
    clock = Clock()
    clock.t = datetime(2026, 11, 10, 9, tzinfo=UTC).timestamp()

    def now():
        return datetime.fromtimestamp(clock.t, UTC)

    path = tmp_path / "journal.sqlite"
    client = FakeClient({YES: book()})
    first = Bot(settings, PaperExchange(client, D(110)), client, Journal(path), clock=clock, now=now)
    first.set_markets([market()])
    run(first.step())  # the day starts at $110
    first.journal.close()

    clock.t += 3600  # restarted an hour later with $8 less
    again = Bot(settings, PaperExchange(client, D(102)), client, Journal(path), clock=clock, now=now)
    again.set_markets([market()])
    assert again.risk.day_start_equity == D(110)
    run(again.step())
    assert again.halted

    clock.t += 86400  # the next UTC day starts afresh
    again.halted = False
    run(again.step())
    assert not again.halted


def test_a_failed_guard_cancel_cancels_everything(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())

    async def broken(market):
        raise ConnectionError("proxy reset")

    exchange.cancel_market = broken
    run(bot.on_tick(YES, D("0.44"), D("0.46")))  # mid 0.50 -> 0.45
    assert run(exchange.open_orders()) == []


def test_a_loss_limit_halt_waits_for_the_next_utc_day_and_carries_on(tmp_path):
    """The halt used to end the process: an unattended run stayed off for good."""
    from datetime import UTC, datetime

    settings = Settings()
    settings.quoting.band_fraction = 0.5
    settings.risk.stop_file = str(tmp_path / "STOP")
    settings.risk.max_daily_loss_usd = D(5)
    settings.risk.loss_check_passes = 1
    settings.runtime.refresh_seconds = 0
    settings.runtime.websocket_guard = False
    clock = Clock()
    clock.t = datetime(2026, 11, 10, 22, tzinfo=UTC).timestamp()
    client = FakeClient({YES: book()})
    exchange = PaperExchange(client, D(110))
    bot = Bot(settings, exchange, client, Journal(":memory:"), clock=clock)
    bot.set_markets([market()])
    waits = []

    def now():
        if bot.halted:  # every poll while halted moves the clock an hour on
            waits.append(clock.t)
            clock.t += 3600
        return datetime.fromtimestamp(clock.t, UTC)

    bot.now = now

    async def no_scan():
        bot._last_select = clock.t

    bot.select_markets = no_scan
    exchange._tokens = {YES: D(40)}
    run(bot.step())
    client.books[YES] = book(bids=(("0.29", 100),), asks=(("0.31", 100),))  # held shares lose $8
    run(bot.run(max_steps=3))
    assert len(waits) >= 2  # waited through 23:00 into the next day
    assert not bot.halted
    assert bot.journal.rows("SELECT kind FROM events WHERE kind IN ('halt', 'resume_after_halt')") == [
        ("halt",),
        ("resume_after_halt",),
    ]
    # quoting again after the wait (the run's exit then cancelled the orders)
    assert bot.journal.rows("SELECT bid FROM snapshots ORDER BY ts DESC LIMIT 1")[0][0] is not None


def test_a_halt_still_ends_the_run_when_resume_is_off(setup):
    bot, client, exchange, journal, clock = setup
    bot.s.risk.resume_next_day = False
    bot.s.risk.max_daily_loss_usd = D(5)
    bot.s.risk.loss_check_passes = 1
    bot.s.runtime.refresh_seconds = 0
    bot.s.runtime.websocket_guard = False

    async def no_scan():
        bot._last_select = clock.t

    bot.select_markets = no_scan
    exchange._tokens = {YES: D(40)}
    run(bot.step())
    client.books[YES] = book(bids=(("0.29", 100),), asks=(("0.31", 100),))  # held shares lose $8
    run(bot.run(max_steps=50))
    assert bot.halted
    assert journal.rows("SELECT COUNT(*) FROM snapshots")[0][0] == 2


def test_a_slow_rescan_does_not_stop_the_quote_loop(setup):
    """A rescan takes ~45 s live; the loop kept quoting meanwhile only since 2026-11-09."""
    bot, client, exchange, journal, clock = setup
    bot.s.runtime.refresh_seconds = 0
    bot.s.runtime.websocket_guard = False
    started = []

    async def slow_scan():
        started.append(clock.t)
        bot._last_select = clock.t
        await asyncio.sleep(3600)

    bot.select_markets = slow_scan
    run(bot.run(max_steps=4))
    assert len(started) == 1  # one rescan at a time
    assert journal.rows("SELECT COUNT(*) FROM snapshots")[0][0] == 4
    assert bot._scan_task.cancelled()


def test_the_journal_logs_the_uncapped_rule_next_to_the_estimate(setup):
    bot, client, exchange, journal, clock = setup
    client.books[YES] = book(bids=(("0.49", 5),), asks=(("0.51", 5),))  # nobody else in the band
    run(bot.step())
    est, rule = journal.rows("SELECT est_daily, formula_daily FROM snapshots")[0]
    assert est == pytest.approx(5.0)  # capped at half the $10 pool
    assert rule == pytest.approx(10.0)


def test_polymarket_live_reward_share_is_journaled_next_to_the_estimate(setup):
    """Polymarket's own share answers in minutes what the daily payout answers in a day."""
    bot, client, exchange, journal, clock = setup
    client.books[YES] = book(bids=(("0.49", 5),), asks=(("0.51", 5),))  # nobody else in the band
    run(bot.step())

    async def reward_percentages():
        return {CID: 3.25, "0xelsewhere": 40.0}

    exchange.reward_percentages = reward_percentages
    run(bot.check_reward_share())
    assert journal.rows("SELECT condition_id, polymarket_pct, est_pct, rule_pct FROM reward_shares") == [
        (CID, 3.25, 50.0, 100.0)
    ]

    async def nothing():
        return {}  # a market missing from the answer earns nothing now

    exchange.reward_percentages = nothing
    run(bot.check_reward_share())
    assert journal.rows("SELECT polymarket_pct FROM reward_shares ORDER BY rowid")[-1] == (0.0,)


def test_the_reward_share_check_is_skipped_in_paper_mode(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())
    run(bot.check_reward_share())  # PaperExchange has no live share
    assert journal.rows("SELECT COUNT(*) FROM reward_shares") == [(0,)]


# --- Opus audit (2026-11-10) ---------------------------------------------------------------


def test_a_failed_balance_read_keeps_held_shares_in_equity(setup):
    """Dropping the market valued its shares at $0: four failed reads halted on a phantom loss."""
    bot, client, exchange, journal, clock = setup
    bot.s.risk.max_daily_loss_usd = D(5)
    run(bot.step())
    exchange._tokens = {YES: D(20)}
    exchange._cash -= D("9.60")
    clock.t += 10
    run(bot.step())
    before = journal.rows("SELECT equity FROM equity ORDER BY ts DESC LIMIT 1")[0][0]

    async def broken(m):
        raise ConnectionError("proxy reset")

    exchange.inventory = broken
    for _ in range(6):
        clock.t += 10
        run(bot.step())
    assert not bot.halted
    assert journal.rows("SELECT equity FROM equity ORDER BY ts DESC LIMIT 1")[0][0] == pytest.approx(before)


def test_a_balance_that_leaves_out_locked_cash_is_detected(setup):
    """If Polymarket's balance excludes cash in our open BUYs, placing quotes must not read as a loss."""
    bot, client, exchange, journal, clock = setup
    bot.s.risk.max_daily_loss_usd = D(5)
    bot.s.risk.loss_check_passes = 1
    full_cash = exchange.cash

    async def net_cash():
        locked = sum((o.price * o.size for o in exchange._orders.values() if o.side == "BUY"), D(0))
        return await full_cash() - locked

    exchange.cash = net_cash
    for _ in range(3):
        run(bot.step())
        clock.t += 10
    assert bot._cash_is_net is True
    assert not bot.halted
    assert journal.rows("SELECT ROUND(equity, 2) FROM equity ORDER BY ts DESC LIMIT 1") == [(110.0,)]


def test_a_full_balance_is_recognised_as_such(setup):
    bot, client, exchange, journal, clock = setup
    for _ in range(3):
        run(bot.step())
        clock.t += 10
    assert bot._cash_is_net is False


def test_fills_inferred_while_the_feed_was_down_are_not_journaled_twice(setup):
    bot, client, exchange, journal, clock = setup
    run(bot.step())
    trade_ts = clock.t + 5
    feed = {"fail": True}

    async def drain():
        if feed["fail"]:
            raise ConnectionError("feed down")
        return [(YES, "BUY", D("0.48"), D(20), trade_ts)]  # the feed reaches back 15 min

    exchange.drain_fills = drain
    exchange._tokens = {YES: D(20)}
    exchange._cash -= D("9.60")
    clock.t += 10
    run(bot.step())  # inferred from the balance change
    feed["fail"] = False
    clock.t += 10
    run(bot.step())
    assert journal.rows("SELECT COUNT(*) FROM fills") == [(1,)]


def test_deposits_and_withdrawals_move_the_loss_limit_with_them(setup):
    """The limit watched the whole wallet: a withdrawal halted the bot, a deposit hid losses."""
    bot, client, exchange, journal, clock = setup
    bot.s.risk.max_daily_loss_usd = D(5)
    bot.s.risk.loss_check_passes = 1
    for _ in range(3):
        run(bot.step())
        clock.t += 10
    exchange._cash -= D(20)  # withdrawal
    for _ in range(3):
        run(bot.step())
        clock.t += 10
    assert not bot.halted
    assert journal.rows("SELECT detail FROM events WHERE kind = 'external_flow'") == [("-20.00",)]
    exchange._cash += D(60)  # deposit
    for _ in range(3):
        run(bot.step())
        clock.t += 10
    assert bot.risk.day_start_equity == D(150)
    exchange._tokens = {YES: D(40)}  # a real trading loss after the deposit still counts
    bot.risk.shift_day_start(D(20))  # (the shares came from nowhere: count them as the day's start)
    run(bot.step())
    client.books[YES] = book(bids=(("0.29", 100),), asks=(("0.31", 100),))
    clock.t += 10
    run(bot.step())
    assert bot.halted


def test_a_restart_counts_money_moved_earlier_that_day(tmp_path):
    from datetime import UTC, datetime

    journal = Journal(tmp_path / "j.sqlite")
    day = datetime(2026, 11, 10, tzinfo=UTC).timestamp()
    journal.equity(day + 3600, 43.0, 0.0)
    journal.event("external_flow", None, "50.00", ts=day + 7200)  # a deposit at 02:00
    settings = Settings()
    settings.risk.stop_file = str(tmp_path / "STOP")
    client = FakeClient({YES: book()})
    bot = Bot(
        settings,
        PaperExchange(client, D(93)),
        client,
        journal,
        now=lambda: datetime(2026, 11, 10, 12, tzinfo=UTC),
    )
    assert bot.risk.day_start_equity == D(93)


def test_the_newcomer_factor_is_learned_from_the_bots_own_picks(setup):
    bot, client, exchange, journal, clock = setup
    assert bot._newcomer_factor(clock.t) == 0.5  # the prior until 3 picks are measured
    for k, (promised, paid) in enumerate([(20.0, 8.0), (10.0, 3.0), (30.0, 18.0), (40.0, 4.0)]):
        cid, start = f"0x{k:064x}", clock.t + k * 4000
        journal.event("pick", cid, f"{promised}", ts=start)
        for i in range(40):
            journal.snapshot(start + i * 10, cid, mid=0.5, est_daily=paid)
    ratios = sorted([0.4, 0.3, 0.6, 0.1])
    assert bot._newcomer_factor(clock.t + 20000) == pytest.approx((ratios[1] + ratios[2]) / 2)
    bot.s.selection.newcomer_factor = 1.0
    assert bot._newcomer_factor(clock.t + 20000) == 1.0  # off


def test_a_halt_keeps_offering_held_shares_until_the_next_day(setup):
    """A halt cancelled every order, held shares included: up to ~$30 sat unmanaged until 00:00."""
    bot, client, exchange, journal, clock = setup
    bot.s.risk.max_daily_loss_usd = D(5)
    bot.s.risk.loss_check_passes = 1
    exchange._tokens = {YES: D(40)}
    run(bot.step())
    client.books[YES] = book(bids=(("0.29", 100),), asks=(("0.31", 100),))  # a real loss: halt
    clock.t += 10
    run(bot.step())
    assert bot.halted
    clock.t += 10
    run(bot.step())  # halt mode: sells only
    orders = run(exchange.open_orders())
    assert orders and all(o.side == "SELL" for o in orders)
    assert {(o.asset_id, o.price) for o in orders} == {(YES, D("0.31"))}  # at the cheapest other seller


def test_held_shares_join_the_others_best_price_inside_the_band(setup):
    from pmm.models import Inventory
    from pmm.quoting import QuoteParams, build_quotes

    m = market()  # band 4c around 0.50
    b = book(bids=(("0.49", 100),), asks=(("0.51", 100),))
    # 10 shares: half a clip, so the inventory lean doesn't move the quote; our ask stays 0.52
    orders = build_quotes(m, b, Inventory(yes=D(10)), QuoteParams(band_fraction=0.5), D(100))
    sells = [o for o in orders if o.side == "SELL"]
    assert sells == [type(sells[0])(YES, "SELL", D("0.51"), D(10), "exit")]  # not our wider 0.52 ask
    far = book(bids=(("0.49", 100),), asks=(("0.60", 100),))  # the others' ask is outside the band
    sells = [
        o
        for o in build_quotes(m, far, Inventory(yes=D(20)), QuoteParams(band_fraction=0.5), D(100))
        if o.side == "SELL"
    ]
    assert sells[0].price < D("0.60")
