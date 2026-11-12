import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from pmm.config import Settings as _Settings
from pmm.selector import Candidate, choose, evaluate, market_from_reward, prefilter, scan
from tests.fakes import NO, YES, FakeClient, book, market, reward_market

NOW = datetime.now(UTC)


def Settings():  # noqa: N802 - the price arithmetic in these tests assumes band 0.5
    s = _Settings()
    s.quoting.band_fraction = 0.5
    return s


def test_market_from_reward_reads_band_in_cents_and_orders_outcomes():
    rm = reward_market(max_spread=3.5)
    rm.tokens = tuple(reversed(rm.tokens))  # API order is not guaranteed
    m = market_from_reward(rm, NOW)
    assert m.reward_max_spread == D("0.035")
    assert (m.yes_asset, m.no_asset) == (YES, NO)
    assert m.daily_rate == 10


def test_market_without_active_rewards_is_skipped():
    assert market_from_reward(reward_market(rate=0), NOW) is None


def test_prefilter_reasons():
    s = Settings()
    m = market_from_reward(reward_market(question="Bitcoin Up or Down today?"), NOW)
    assert any("fast market" in r for r in prefilter(m, D("0.5"), s, NOW))
    m = market_from_reward(reward_market(end_days=1), NOW)
    assert "ends too soon" in prefilter(m, D("0.5"), s, NOW)
    m = market_from_reward(reward_market(one_day_change="0.25"), NOW)
    assert any("moved" in r for r in prefilter(m, D("0.5"), s, NOW))
    m = market_from_reward(reward_market(), NOW)
    assert any("outside" in r for r in prefilter(m, D("0.95"), s, NOW))
    assert prefilter(m, D("0.5"), s, NOW) == []


def test_evaluate_prices_share_against_competition():
    s = Settings()
    empty = evaluate(market(), book(bids=(("0.49", 10),), asks=(("0.51", 10),)), s, D(100))
    crowded = evaluate(market(), book(bids=(("0.49", 5000),), asks=(("0.51", 5000),)), s, D(100))
    assert empty.share == 0.5 and empty.eligible  # uncontested: capped planning share
    assert crowded.share < 0.01
    assert not crowded.eligible  # under the $1/day payout minimum
    assert empty.capital == D("19.20")  # 20 x 0.48 on each side


def test_evaluate_rejects_markets_too_big_for_the_bankroll():
    c = evaluate(
        market(reward_min_size=D(200)), book(bids=(("0.49", 10),), asks=(("0.51", 10),)), Settings(), D(88)
    )
    assert any("needs $" in r for r in c.reasons)


def test_choose_by_return_within_cash_and_market_count():
    s = Settings()
    s.capital.max_markets = 2

    def cand(cid, capital, daily):
        c = Candidate(market(condition_id=cid), capital=D(capital), expected_daily=daily, mid=D("0.5"))
        return c

    picked = choose([cand("a", 50, 1.0), cand("b", 20, 1.0), cand("c", 40, 2.0)], s, D(70))
    assert [c.market.condition_id for c in picked] == ["b", "c"]


def test_scan_end_to_end_offline():
    client = FakeClient(
        {YES: book(bids=(("0.49", 30),), asks=(("0.51", 30),))},
        [
            reward_market(),
            reward_market(condition_id="0x" + "cd" * 32, question="BTC up or down?", yes="9", no="8"),
        ],
    )
    chosen, evaluated = asyncio.run(scan(client, Settings(), D(110)))
    assert [c.market.yes_asset for c in chosen] == [YES]
    assert len(evaluated) == 2


def test_market_from_gamma():
    from types import SimpleNamespace as NS

    from pmm.selector import market_from_gamma

    gamma = NS(
        id="7",
        slug="s",
        condition_id="0x" + "ab" * 32,
        question="Q?",
        version="v1",
        outcomes=NS(yes=NS(token_id="1", position_id=None), no=NS(token_id="2", position_id=None)),
        rewards=NS(rewards_max_spread=None, rewards_min_size=None),
        state=NS(end_date=None),
        trading=NS(minimum_tick_size=D("0.001"), minimum_order_size=D(5)),
    )
    m = market_from_gamma(gamma)
    assert (m.yes_asset, m.no_asset, m.tick, m.reward_max_spread) == ("1", "2", D("0.001"), D("0.03"))


def test_payout_minimum_applies_to_the_days_total():
    s = Settings()
    s.capital.max_markets = 4

    def cand(cid, daily):
        return Candidate(market(condition_id=cid), capital=D(18), expected_daily=daily, mid=D("0.5"))

    assert choose([cand("a", 0.4), cand("b", 0.4)], s, D(88)) == []
    picked = choose([cand("a", 0.4), cand("b", 0.4), cand("c", 0.3)], s, D(88))
    assert [c.market.condition_id for c in picked] == ["a", "b", "c"]


def test_new_pools_are_marked_and_keep_their_wide_books():
    from dataclasses import replace

    now = datetime.now(UTC)
    rm = reward_market()
    rm.created_at = now - timedelta(hours=2)
    m = market_from_reward(rm, now)
    assert 1.9 < m.pool_age_hours < 2.1
    wide = book(bids=(("0.40", 30),), asks=(("0.60", 30),))  # 5x the 4c band
    s = Settings()
    assert any("wider" in r for r in evaluate(market(), wide, s, D(100)).reasons)
    assert not any("wider" in r for r in evaluate(replace(market(), snipe=True), wide, s, D(100)).reasons)


def test_a_renewed_reward_period_is_not_a_new_pool():
    # Polymarket restarts most reward periods at 00:00 UTC; an old market stays old (r12).
    now = datetime.now(UTC)
    rm = reward_market()
    rm.rewards_config[0].start_date = now - timedelta(hours=1)
    rm.created_at = now - timedelta(days=30)
    assert market_from_reward(rm, now).pool_age_hours > 700
    del rm.created_at  # creation unknown: not treated as new either
    assert market_from_reward(rm, now).pool_age_hours is None


def test_choose_reserves_a_capped_number_of_snipe_slots():
    from dataclasses import replace

    s = Settings()
    s.capital.max_markets = 4
    s.selection.snipe_max_markets = 1

    def cand(cid, daily, snipe=False):
        m = replace(market(condition_id=cid), snipe=snipe)
        return Candidate(m, capital=D(18), expected_daily=daily, mid=D("0.5"))

    picked = choose([cand("a", 3.0), cand("n1", 0.5, True), cand("n2", 0.4, True), cand("b", 2.0)], s, D(88))
    assert [c.market.condition_id for c in picked] == ["n1", "a", "b"]
    s.capital.max_markets = 1  # no slot to spare: the new pool competes on return like the rest
    picked = choose([cand("a", 3.0), cand("n1", 0.5, True), cand("b", 2.0)], s, D(88))
    assert [c.market.condition_id for c in picked] == ["a"]


def test_scan_also_looks_at_the_newest_pools():
    now = datetime.now(UTC)
    fresh = reward_market(condition_id="0x" + "ee" * 32, question="Brand new pool?", yes="77", no="78")
    fresh.created_at = now - timedelta(hours=1)
    client = FakeClient(
        {
            YES: book(bids=(("0.49", 30),), asks=(("0.51", 30),)),
            "77": book(bids=(("0.40", 30),), asks=(("0.60", 30),)),
        },
        [reward_market(), fresh],
    )
    chosen, _ = asyncio.run(scan(client, Settings(), D(110)))
    assert chosen[0].market.snipe and chosen[0].market.yes_asset == "77"


def test_rescale_share_for_a_closer_band():
    from pmm.selector import rescale_share

    # contested: 10% at 0.6 -> our score x2.25 at 0.4 -> 0.2 share
    assert rescale_share(0.10, 0.6, 0.4) == pytest.approx(2.25 / (2.25 + 9))
    assert rescale_share(0.5, 0.6, 0.4) == 0.5  # uncontested stays at the cap
    assert rescale_share(0.0, 0.6, 0.4) == 0.0


def test_share_at_scores_the_real_quotes_on_the_book():
    from pmm.selector import share_at

    s = Settings()
    s.quoting.band_fraction = 0.6  # 0.5 and 0.4 round to the same tick in this book
    b = book(bids=(("0.49", 200),), asks=(("0.51", 200),))
    c = evaluate(market(), b, s, D(100))
    assert share_at(c, s, s.quoting.band_fraction) == pytest.approx(c.share)
    assert share_at(c, s, 0.4) > c.share


def test_questions_about_past_or_imminent_dates_are_skipped():
    from pmm.selector import latest_question_date

    now = datetime(2026, 10, 29, 3, tzinfo=UTC)
    assert latest_question_date("Shipping targeted in Hormuz on October 26, 2026?", now).day == 26
    assert latest_question_date("#1 seller for the week of October 27 - November 3?", now).month == 11
    assert latest_question_date("Released by January 3?", now).year == 2027
    assert latest_question_date("Will Shas be in the next government?", now) is None
    s = Settings()
    # built at the real time (the fake reward program starts a day before it); judged at `now`
    past = market_from_reward(reward_market(question="Shipping targeted in Hormuz on October 26, 2026?"), NOW)
    soon = market_from_reward(reward_market(question="Senate vote on October 30?"), NOW)
    later = market_from_reward(reward_market(question="Senate vote on November 9?"), NOW)
    assert any("already decided" in r for r in prefilter(past, D("0.5"), s, now))
    assert any("already decided" in r for r in prefilter(soon, D("0.5"), s, now))
    assert prefilter(later, D("0.5"), s, now) == []


def test_smoother_uses_the_median_of_recent_scans():
    from pmm.selector import RewardSmoother

    sm = RewardSmoother(3)
    estimates = []
    for value in (2.0, 15.0, 2.2):
        c = Candidate(market(), mid=D("0.5"), expected_daily=value)
        sm.apply([c])
        estimates.append(c.expected_daily)
    assert estimates == [2.0, 8.5, 2.2]  # the one-scan spike never ranks at 15


def test_a_cut_pool_counts_at_once_despite_the_smoothing():
    from pmm.selector import RewardSmoother

    sm = RewardSmoother(3)
    for _ in range(2):  # two scans at $27/day with a 20% share
        sm.apply([Candidate(market(daily_rate=D(27)), mid=D("0.5"), expected_daily=5.4)])
    cut = Candidate(market(daily_rate=D(2)), mid=D("0.5"), expected_daily=0.4)  # r13: $27 -> $2
    sm.apply([cut])
    assert cut.expected_daily == pytest.approx(0.4)  # not the 5.4 of the two older scans


def test_a_raised_pool_counts_only_once_the_raise_has_lasted():
    """r13 followed raises of $2 -> $20-27/day through three markets; each was cut within
    3 to 20 minutes. A pool is valued at its lowest rate of the last three scans."""
    from pmm.selector import RateHistory

    client = FakeClient({YES: book(bids=(("0.49", 30),), asks=(("0.51", 30),))}, [reward_market(rate=1)])
    rates = RateHistory(3)

    def picked(rate):
        client.reward_markets = [reward_market(rate=rate)]
        chosen, evaluated = asyncio.run(scan(client, Settings(), D(110), rates=rates))
        return chosen, evaluated[0]

    chosen, seen = picked(1)
    assert not chosen and any("/day < $" in r for r in seen.reasons)
    for _ in range(2):  # raised to $27/day: still valued at the $1 of the earlier scans...
        chosen, seen = picked(27)
        assert not chosen and any("/day < $" in r for r in seen.reasons)
        assert seen.market.daily_rate == D(27)  # ...while the market carries today's rate
    chosen, seen = picked(27)  # the third scan in a row at $27
    assert [c.market.daily_rate for c in chosen] == [D(27)]
    chosen, seen = picked(5)  # a cut counts at once
    assert seen.expected_daily <= 5


def test_the_first_scan_and_unlisted_pools():
    from pmm.selector import RateHistory

    rates = RateHistory(3)
    assert rates.floor("a", D(20)) == D(20)  # nothing seen yet: the rate as listed
    rates.note({"a": D(20)})
    assert rates.floor("a", D(25)) == D(20)
    assert rates.floor("b", D(25)) == D(0)  # not listed a scan ago: it paid nothing then
    rates.note({"a": D(25), "b": D(25)})
    rates.note({"a": D(25), "b": D(25)})
    assert rates.floor("b", D(25)) == D(25)  # listed at this rate for three scans
    assert RateHistory(1).floor("a", D(7)) == D(7)  # 1 = off


def test_reward_terms_reads_one_market_from_the_listing():
    from pmm.selector import reward_terms

    client = FakeClient({}, [reward_market(condition_id="0xother"), reward_market(rate=2, min_size=50)])
    quoted = market(market_id="42")
    assert asyncio.run(reward_terms(client, quoted, NOW)) == (D(2), D(50), D("0.04"))
    client.reward_markets = []
    assert asyncio.run(reward_terms(client, quoted, NOW)) is None  # not listed: unknown
    assert asyncio.run(reward_terms(client, market(), NOW)) is None  # no market id to ask with


def test_incumbents_need_a_clearly_better_challenger():
    s = Settings()
    s.capital.max_markets = 1
    s.selection.min_total_daily_reward = 0

    def cand(cid, daily):
        return Candidate(market(condition_id=cid), capital=D(18), expected_daily=daily, mid=D("0.5"))

    held, challenger = cand("held", 2.0), cand("new", 2.4)
    assert choose([held, challenger], s, D(88), frozenset({"held"}))[0].market.condition_id == "held"
    challenger.expected_daily = 2.8
    assert choose([held, challenger], s, D(88), frozenset({"held"}))[0].market.condition_id == "new"


def test_scan_excludes_markets_reported_stuck():
    client = FakeClient({YES: book(bids=(("0.49", 30),), asks=(("0.51", 30),))}, [reward_market()])
    from tests.fakes import CID

    chosen, evaluated = asyncio.run(scan(client, Settings(), D(110), exclude=frozenset({CID})))
    assert chosen == [] and any("stuck" in r for c in evaluated for r in c.reasons)


def test_quote_share_discounts_markets_that_pause_a_lot():
    from pmm.selector import apply_quote_share

    s = Settings()
    contested = Candidate(market(condition_id="a"), mid=D("0.5"), share=0.1, expected_daily=3.0)
    alone = Candidate(market(condition_id="b"), mid=D("0.5"), share=0.5, expected_daily=100.0)
    known = Candidate(market(condition_id="c"), mid=D("0.5"), share=0.5, expected_daily=100.0)
    apply_quote_share([contested, alone, known], s, {"c": 0.25})
    assert contested.expected_daily == 3.0  # no history, contested: unchanged
    assert alone.expected_daily == pytest.approx(100 * s.selection.uncontested_quote_share)
    assert known.expected_daily == pytest.approx(25.0)  # our own history wins over the prior


def test_markets_with_an_excluded_tag_are_skipped():
    tennis = reward_market(
        condition_id="0x" + "ee" * 32, question="Will X reach the next stage?", yes="77", no="78"
    )
    client = FakeClient(
        {
            YES: book(bids=(("0.49", 30),), asks=(("0.51", 30),)),
            "77": book(bids=(("0.49", 30),), asks=(("0.51", 30),)),
        },
        [reward_market(), tennis],
    )
    client.tagged = [tennis]  # Polymarket tags it "sports"
    chosen, evaluated = asyncio.run(scan(client, Settings(), D(110)))
    assert [c.market.yes_asset for c in chosen] == [YES]
    assert any("tagged sports" in r for c in evaluated for r in c.reasons)


def test_tournament_round_questions_are_excluded_by_keyword():
    s = Settings()
    m = market_from_reward(
        reward_market(question="Will Genie Bouchard advance to the Quarterfinals in Women's Singles?"), NOW
    )
    assert any("excluded keyword" in r for r in prefilter(m, D("0.5"), s, NOW))


def test_candidates_the_replay_did_not_reach_carry_the_unmeasured_cost():
    s = Settings()
    s.selection.measure_limit = 0  # nothing replayed
    client = FakeClient({YES: book(bids=(("0.49", 30),), asks=(("0.51", 30),))}, [reward_market()])
    _, evaluated = asyncio.run(scan(client, s, D(110)))
    priced = [c for c in evaluated if c.mid is not None]
    assert priced and all(c.trading_daily == -s.selection.unmeasured_cost_per_day for c in priced)
    assert not any(c.measured for c in priced)


def test_a_calm_sibling_we_quote_is_not_excluded_with_its_stuck_event():
    """Run H: Yashar got stuck and took the calm Yisrael Beiteinu (same event) out with it."""
    calm = reward_market()
    calm.event_id = "e1"
    client = FakeClient({YES: book(bids=(("0.49", 30),), asks=(("0.51", 30),))}, [calm])
    from tests.fakes import CID

    kwargs = dict(exclude_events=frozenset({"e1"}))
    _, evaluated = asyncio.run(scan(client, Settings(), D(110), **kwargs))
    assert any("same event" in r for c in evaluated for r in c.reasons)  # new sibling: kept out
    _, evaluated = asyncio.run(scan(client, Settings(), D(110), incumbents=frozenset({CID}), **kwargs))
    assert not any("same event" in r for c in evaluated for r in c.reasons)  # quoted sibling stays


def test_scan_does_not_count_our_own_live_orders_as_competition():
    from pmm.models import Order

    mine = [Order("1", YES, "BUY", D("0.49"), D(30)), Order("2", NO, "BUY", D("0.49"), D(30))]
    alone = FakeClient({YES: book(bids=(("0.40", 100),), asks=(("0.60", 100),))}, [reward_market()])
    ours = FakeClient(
        {YES: book(bids=(("0.49", 30), ("0.40", 100)), asks=(("0.51", 30), ("0.60", 100)))}, [reward_market()]
    )
    _, base = asyncio.run(scan(alone, Settings(), D(110)))
    _, seen = asyncio.run(scan(ours, Settings(), D(110), own_orders=mine))
    assert seen[0].share == pytest.approx(base[0].share)
    _, counted = asyncio.run(scan(ours, Settings(), D(110)))
    assert counted[0].share < base[0].share  # without stripping we compete with ourselves


def test_markets_we_quote_are_always_priced_even_past_the_book_limit():
    big = reward_market(condition_id="big", rate=50, yes="y1", no="n1")
    held = reward_market(condition_id="held", rate=10, yes="y2", no="n2")
    tight = book(bids=(("0.49", 30),), asks=(("0.51", 30),))
    client = FakeClient({"y1": tight, "y2": tight}, [big, held])
    s = Settings()
    s.selection.book_limit = 1
    _, evaluated = asyncio.run(scan(client, s, D(110)))
    assert {c.market.condition_id for c in evaluated if c.mid is not None} == {"big"}
    _, evaluated = asyncio.run(scan(client, s, D(110), incumbents=frozenset({"held"})))
    assert {c.market.condition_id for c in evaluated if c.mid is not None} == {"big", "held"}


def test_a_new_pool_without_a_price_is_not_sniped():
    m = market(snipe=True)
    empty = book(bids=(("0.01", 226),), asks=(("0.99", 226),))
    c = evaluate(m, empty, Settings(), D(110))
    assert any("no price" in r for r in c.reasons)
    wide = book(bids=(("0.40", 50),), asks=(("0.55", 50),))  # wide but priced: still a snipe
    assert not any("no price" in r for r in evaluate(m, wide, Settings(), D(110)).reasons)
    from dataclasses import replace

    traded = replace(empty, last_trade=D("0.39"))  # no makers yet, but it has traded (night runs)
    assert not any("no price" in r for r in evaluate(m, traded, Settings(), D(110)).reasons)


def test_one_market_per_event():
    """Runs N/O held MetaMask 'by March' and 'by June': one announcement hit both."""
    from dataclasses import replace

    s = Settings()
    s.capital.max_markets = 4
    march = Candidate(
        replace(market(condition_id="mar"), event_id="metamask"),
        mid=D("0.5"),
        capital=D(19),
        expected_daily=9.0,
    )
    june = Candidate(
        replace(market(condition_id="jun"), event_id="metamask"),
        mid=D("0.5"),
        capital=D(19),
        expected_daily=8.0,
    )
    other = Candidate(
        replace(market(condition_id="snb"), event_id="snb"), mid=D("0.5"), capital=D(19), expected_daily=5.0
    )
    chosen = {c.market.condition_id for c in choose([march, june, other], s, D(88))}
    assert chosen == {"mar", "snb"}
    s.selection.max_markets_per_event = 2
    assert {c.market.condition_id for c in choose([march, june, other], s, D(88))} == {"mar", "jun", "snb"}


def test_liquid_and_thin_market_filters():
    from dataclasses import replace

    crowded = book(bids=(("0.49", 500),), asks=(("0.51", 500),))  # others dominate the band
    empty = book(bids=(("0.40", 100),), asks=(("0.60", 100),))  # nobody else in the band
    m = replace(market(), volume_24h=D(5000))
    liquid = Settings()
    liquid.selection.max_share = 0.3
    assert not any("uncontested" in r for r in evaluate(m, crowded, liquid, D(110)).reasons)
    assert any("uncontested" in r for r in evaluate(m, empty, liquid, D(110)).reasons)
    thin = Settings()
    thin.selection.min_share = 0.3
    assert any("contested" in r for r in evaluate(m, crowded, thin, D(110)).reasons)
    assert not any("contested" in r for r in evaluate(m, empty, thin, D(110)).reasons)
    liquid.selection.min_volume_24h = 10000
    assert any("thin trading" in r for r in evaluate(m, crowded, liquid, D(110)).reasons)


def test_news_and_insider_categories_are_excluded_by_default():
    s = Settings()
    now = NOW
    for q in (
        'Will "Housewife - Tate McRae" be the #1 US song this week?',
        "Will Meta be the third-best AI lab at the end of November 2026?",
        "Will NVIDIA be the largest company in the world by market cap on November 30?",
        "Israel x Iran ceasefire continues through November 7?",
        "Will Rockstar's game be the Steam #1 top seller?",
        "Will Williams-Sonoma (WSM) beat quarterly earnings?",
        "Walmart (WMT) Q3 US comp sales (ex-fuel) growth 1% to 2%?",
    ):
        m = market_from_reward(reward_market(question=q), now)
        assert any("excluded keyword" in r for r in prefilter(m, D("0.5"), s, now)), q
    m = market_from_reward(
        reward_market(question="Will the median home value in Chicago be above $350,000?"), now
    )
    assert not any("excluded keyword" in r for r in prefilter(m, D("0.5"), s, now))


def test_max_others_spread_skips_books_too_wide_to_price():
    wide = book(bids=(("0.08", 30),), asks=(("0.41", 30),))  # run small30mid's Elon tweet book
    s = Settings()
    s.selection.max_book_width = 100  # isolate the new rule
    assert not any(
        "too wide to price" in r for r in evaluate(market(), wide, s, D(100)).reasons
    )  # off by default
    s.selection.max_others_spread = 0.30
    assert any("too wide to price" in r for r in evaluate(market(), wide, s, D(100)).reasons)
    narrow = book(bids=(("0.38", 30),), asks=(("0.41", 30),))
    assert not any("too wide to price" in r for r in evaluate(market(), narrow, s, D(100)).reasons)


def test_a_market_that_paid_little_while_quoted_is_ranked_on_that():
    empty = reward_market(condition_id="0x" + "aa" * 32, question="Empty band?", rate=100, yes="31", no="32")
    busy = reward_market(condition_id="0x" + "bb" * 32, question="Busy band?", rate=100, yes="41", no="42")
    client = FakeClient(
        {
            "31": book(
                bids=(("0.40", 30),), asks=(("0.60", 30),)
            ),  # nobody in the band: reads as half the pool
            "41": book(bids=(("0.49", 300),), asks=(("0.51", 300),)),  # crowded: a small share
        },
        [empty, busy],
    )
    s = Settings()
    s.capital.max_markets = 1
    s.selection.max_book_width = 100
    s.selection.measure_limit = 0
    chosen, _ = asyncio.run(scan(client, s, D(110)))
    assert chosen[0].market.question == "Empty band?"
    chosen, _ = asyncio.run(scan(client, s, D(110), realized={"0x" + "aa" * 32: 0.5}))
    assert chosen[0].market.question == "Busy band?"  # it paid $0.50/day when we quoted it


def test_live_scans_read_our_own_orders_after_the_books():
    """Orders read at the start of a ~45 s scan went stale before the books were stripped."""
    import asyncio
    from decimal import Decimal as D

    from pmm.config import Settings
    from pmm.models import Order
    from pmm.selector import scan
    from tests.fakes import YES, FakeClient, book, reward_market

    client = FakeClient(
        {YES: book(bids=(("0.49", 30), ("0.48", 20)), asks=(("0.51", 30),))}, [reward_market()]
    )
    asked = []

    async def own_orders():
        asked.append(len(asked))
        return [Order("mine", YES, "BUY", D("0.48"), D(20))]

    s = Settings()
    s.quoting.band_fraction = 0.5
    _, evaluated = asyncio.run(scan(client, s, D(110), own_orders=own_orders))
    assert asked == [0]
    assert evaluated[0].book.bids[-1].price == D("0.49")  # our 0.48 bid stripped


def test_markets_without_a_live_record_are_scaled_by_the_newcomer_factor():
    import asyncio
    from decimal import Decimal as D

    from pmm.config import Settings
    from pmm.selector import scan
    from tests.fakes import CID, YES, FakeClient, book, reward_market

    client = FakeClient({YES: book(bids=(("0.49", 30),), asks=(("0.51", 30),))}, [reward_market()])
    s = Settings()
    s.quoting.band_fraction = 0.5
    _, (new,) = asyncio.run(scan(client, s, D(110), newcomer_factor=0.5))
    assert new.expected_daily == pytest.approx(new.raw_daily * 0.5) and new.raw_daily > 0
    _, (quoted,) = asyncio.run(scan(client, s, D(110), newcomer_factor=0.5, realized={CID: 1e9}))
    assert quoted.expected_daily == pytest.approx(quoted.raw_daily)  # its live record caps it instead


def test_markets_settling_on_outside_odds_are_excluded_by_default():
    from pmm.selector import prefilter

    s = Settings()
    for q in (
        "Newsom's Democratic nomination odds hit 15% by December 31?",
        "Will Kaito mindshare of X exceed 5%?",
        "Will Polymarket launch a token by 2027?",
    ):
        assert "excluded keyword (fast market)" in prefilter(market(question=q), None, s, NOW)


def test_optional_caps_on_pool_size_and_trading_volume():
    from tests.fakes import market as fake_market

    s = Settings()
    s.quoting.band_fraction = 0.5
    s.selection.max_daily_rate = 50
    s.selection.max_volume_24h = 500
    c = evaluate(fake_market(daily_rate=D(200), volume_24h=D(2000)), book(), s, D(100))
    assert any("max_daily_rate" in r for r in c.reasons) and any("busy" in r for r in c.reasons)
