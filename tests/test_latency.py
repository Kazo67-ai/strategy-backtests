import asyncio
from decimal import Decimal as D
from types import SimpleNamespace as NS

from pmm import latency
from tests.fakes import AsyncItems


class Public:
    def list_reward_markets(self, **_):
        class Page:
            async def first_page(self_inner):
                return NS(items=[NS(tokens=(NS(asset_id="1"), NS(asset_id="2")))])

        return Page()

    async def get_order_book(self, *, asset_id):
        return NS(tick_size=D("0.01"), min_order_size=D(5))

    async def get_order_books(self, *, asset_ids):
        return ()

    async def subscribe(self, spec):
        raise RuntimeError("no websocket offline")


class Secure:
    def __init__(self, balance):
        self.balance = balance
        self.posted = 0

    async def get_balance_allowance(self, *, asset_type):
        return NS(balance=self.balance)

    def list_open_orders(self):
        return AsyncItems([])

    async def cancel_all(self):
        return None

    async def create_limit_order(self, **_):
        return "signed"

    async def post_order(self, signed):
        self.posted += 1
        return NS(ok=False, code="not_enough_balance", message="not enough balance / allowance")


def notes(timings):
    return {t.name: t.note for t in timings}


def test_never_posts_from_a_blocked_ip():
    s = Secure(balance=0)
    out = asyncio.run(latency.run_latency(Public(), s, blocked=True, tries=1))
    assert s.posted == 0 and "skipped" in notes(out)["post order (must be rejected)"]


def test_never_posts_from_a_funded_wallet():
    s = Secure(balance=5_000_000)  # $5
    out = asyncio.run(latency.run_latency(Public(), s, blocked=False, tries=1))
    assert s.posted == 0 and "funds" in notes(out)["post order (must be rejected)"]


def test_empty_wallet_posts_and_records_the_rejection():
    s = Secure(balance=0)
    out = asyncio.run(latency.run_latency(Public(), s, blocked=False, tries=2))
    assert s.posted == 2
    assert "not_enough_balance" in notes(out)["post order (must be rejected)"]
    assert "step" in latency.render(out)
