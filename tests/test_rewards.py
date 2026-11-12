from decimal import Decimal as D

import pytest

from pmm.models import Order
from pmm.rewards import (
    adjusted_mid,
    competitor_scores,
    estimated_share,
    max_spread_to_price,
    order_score,
    q_min,
    side_scores,
)
from tests.fakes import NO, YES, book, market


def test_order_score_is_quadratic_in_distance():
    assert order_score(0.04, 0.0, 100) == pytest.approx(100)
    assert order_score(0.04, 0.02, 100) == pytest.approx(25)
    assert order_score(0.04, 0.04, 100) == 0
    assert order_score(0.04, 0.05, 100) == 0


def test_q_min_single_sided_scores_a_third_inside_ten_to_ninety():
    assert q_min(30, 0, mid=0.5) == pytest.approx(10)
    assert q_min(30, 0, mid=0.95) == 0
    assert q_min(30, 20, mid=0.5) == 20
    assert q_min(30, 20, mid=0.05) == 20


def test_max_spread_units():
    assert max_spread_to_price(3.5) == D("0.035")
    assert max_spread_to_price(0.035) == D("0.035")
    assert max_spread_to_price(None) == 0


def test_adjusted_mid_ignores_dust_at_the_top():
    b = book(bids=(("0.55", 1), ("0.48", 100)), asks=(("0.52", 100),))
    assert b.mid == D("0.535")
    assert adjusted_mid(b, D(20)) == D("0.50")


def test_side_scores_translate_no_orders_into_yes_book():
    m = market()
    mid = D("0.50")
    q1, q2 = side_scores([(YES, "BUY", D("0.48"), D(20)), (NO, "BUY", D("0.48"), D(20))], m, mid)
    # both 2 cents from the mid in a 4 cent band -> (0.5)^2 * 20 = 5
    assert q1 == pytest.approx(5)
    assert q2 == pytest.approx(5)
    # below the min size: no score
    assert side_scores([(YES, "BUY", D("0.48"), D(19))], m, mid) == (0, 0)


def test_competitor_scores_exclude_our_own_orders():
    m = market()
    b = book(bids=(("0.49", 50),), asks=(("0.51", 30),))
    mine = [Order("a", YES, "BUY", D("0.49"), D(20)), Order("b", NO, "BUY", D("0.49"), D(20))]
    q1, q2 = competitor_scores(b, m, D("0.50"), mine)
    assert q1 == pytest.approx(order_score(0.04, 0.01, 30))
    assert q2 == 0  # 30 - 20 = 10 left at 0.51, below the min size


def test_estimated_share():
    assert estimated_share((10, 10), (30, 30), 0.5) == pytest.approx(0.25)
    assert estimated_share((0, 0), (30, 30), 0.5) == 0


def test_uncontested_share_is_capped_for_planning():
    assert estimated_share((10, 10), (0, 0), 0.5) == 0.5
    assert estimated_share((10, 10), (0, 0), 0.5, max_share=1.0) == 1


def test_docs_worked_example_first_side():
    """docs.polymarket.com/programs/liquidity-rewards, step 2: mid 0.50, max spread 3c."""
    m = market(reward_min_size=D(100), reward_max_spread=D("0.03"))
    orders = [
        (YES, "BUY", D("0.49"), D(100)),  # bid on m, 1c
        (YES, "BUY", D("0.48"), D(200)),  # bid on m, 2c
        (NO, "SELL", D("0.51"), D(100)),  # ask on m' (NO) @ 0.51 = YES bid @ 0.49, 1c
    ]
    q_one, q_two = side_scores(orders, m, D("0.50"))
    assert q_one == pytest.approx((2 / 3) ** 2 * 100 + (1 / 3) ** 2 * 200 + (2 / 3) ** 2 * 100)
    assert q_two == 0


def test_q_two_counts_yes_asks_and_no_bids():
    m = market(reward_min_size=D(100), reward_max_spread=D("0.03"))
    orders = [(YES, "SELL", D("0.515"), D(100)), (NO, "BUY", D("0.48"), D(100))]
    q_one, q_two = side_scores(orders, m, D("0.50"))
    assert q_one == 0
    assert q_two == pytest.approx((1.5 / 3) ** 2 * 100 + (1 / 3) ** 2 * 100)


def test_band_edges_follow_the_docs():
    # [0.10, 0.90] inclusive allows single-sided scoring at 1/3
    assert q_min(9, 0, 0.10) == pytest.approx(3)
    assert q_min(9, 0, 0.90) == pytest.approx(3)
    assert q_min(9, 0, 0.0999) == 0
    assert q_min(9, 0, 0.9001) == 0


def test_touch_mid_is_polymarkets_displayed_price_only_while_tight():
    from decimal import Decimal as D

    from pmm.models import Book, Level
    from pmm.rewards import touch_mid

    def b(bid, ask, last=None):
        return Book(
            bids=(Level(D(bid), D(100)),),
            asks=(Level(D(ask), D(100)),),
            tick=D("0.01"),
            min_order_size=D(5),
            last_trade=last,
        )

    assert touch_mid(b("0.17", "0.22")) == D("0.195")
    # wide, and the book's last trade (0.76) may be the other token's: no price from this book
    assert touch_mid(b("0.055", "0.242", last=D("0.76"))) is None
    assert touch_mid(None) is None


def test_the_scoring_midpoint_counts_our_own_orders():
    """2026-11-10, Newsom 15%: others 0.31 bid / 0.37 ask of 1 share / 0.94; our 0.33 / 0.71 quotes
    are the first 20 shares on each side, so Polymarket's midpoint is 0.52 and neither scores."""
    from decimal import Decimal as D

    from pmm.models import Order
    from pmm.rewards import adjusted_mid, estimated_share, scoring_mid, side_scores
    from tests.fakes import NO, YES, book, market

    m = market(reward_max_spread=D("0.065"))
    others = book(bids=(("0.31", 51),), asks=(("0.37", 1), ("0.94", 5), ("0.99", 78)))
    assert adjusted_mid(others, m.reward_min_size) == D("0.65")
    ours = [Order("b", YES, "BUY", D("0.33"), D(20)), Order("a", NO, "BUY", D("0.29"), D(20))]  # ask 0.71
    at = scoring_mid(others, m, ours, D("0.65"))
    assert at == D("0.52")
    mine = side_scores(((o.asset_id, o.side, o.price, o.size) for o in ours), m, at)
    assert mine == (0.0, 0.0)
    assert estimated_share(mine, (0.0, 0.0), float(at)) == 0.0
    old = side_scores(((o.asset_id, o.side, o.price, o.size) for o in ours), m, D("0.65"))
    assert estimated_share(old, (0.0, 0.0), 0.65) == 0.5  # what the bot used to think
