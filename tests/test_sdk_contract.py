"""The bot cannot reach Polymarket in CI, so pin the SDK surface it relies on instead.

If an SDK upgrade renames a method or argument, this fails before real money does.
"""

import inspect

import pytest

polymarket = pytest.importorskip("polymarket")

from polymarket import AsyncPublicClient, AsyncSecureClient, RelayerApiKey  # noqa: E402
from polymarket.errors import (  # noqa: E402
    InsufficientAllowanceError,
    OrderHeartbeatMismatchError,
    PolymarketError,
    UserInputError,
)
from polymarket.streams import MarketSpec  # noqa: E402

SECURE_CALLS = {
    "create": {"private_key", "wallet", "api_key"},
    "place_limit_order": {"asset_id", "price", "size", "side", "post_only"},
    "cancel_orders": {"order_ids"},
    "cancel_market_orders": {"market", "asset_id"},
    "cancel_all": set(),
    "list_open_orders": set(),
    "get_balance_allowance": {"asset_type", "asset_id"},
    "merge_positions": {"condition_id", "amount"},
    "redeem_positions": {"condition_id"},
    "send_order_heartbeat": {"heartbeat_id"},
    "get_orders_scoring": {"order_ids"},
    "get_closed_only_mode": set(),
    "get_trading_approvals_state": set(),
    "setup_trading_approvals": set(),
    "list_positions": {"status"},
    "list_user_earnings_for_day": {"date"},
    "list_account_trades": {"after", "maker_address"},
    "get_reward_percentages": set(),
}
PUBLIC_CALLS = {
    "get_order_books": {"asset_ids"},
    "list_reward_markets": {"order_by", "sort_direction", "page_size"},
    "get_market": {"id", "slug"},
    "list_markets": {"condition_ids", "page_size"},
    "list_price_history": {"asset_id", "start", "end", "bucket_seconds"},
    "subscribe": set(),
}


@pytest.mark.parametrize("name,params", SECURE_CALLS.items())
def test_secure_client_surface(name, params):
    method = getattr(AsyncSecureClient, name)
    assert params <= set(inspect.signature(method).parameters)


@pytest.mark.parametrize("name,params", PUBLIC_CALLS.items())
def test_public_client_surface(name, params):
    method = getattr(AsyncPublicClient, name)
    assert params <= set(inspect.signature(method).parameters)


def test_models_have_the_fields_we_read():
    from polymarket.models.clob.account import OpenOrder
    from polymarket.models.clob.order_book import OrderBook
    from polymarket.models.clob.rewards import RewardMarket, UserEarning

    assert {"id", "asset_id", "side", "price", "original_size", "size_matched"} <= set(OpenOrder.model_fields)
    assert {"asset_id", "bids", "asks", "tick_size", "min_order_size"} <= set(OrderBook.model_fields)
    assert {
        "condition_id",
        "market_id",
        "question",
        "rewards_config",
        "rewards_max_spread",
        "rewards_min_size",
        "tokens",
        "one_day_price_change",
        "end_date",
    } <= set(RewardMarket.model_fields)
    assert {"condition_id", "earnings"} <= set(UserEarning.model_fields)

    from polymarket.models.data.portfolio import Position
    from polymarket.models.gamma.market import Market, MarketOutcome, MarketRewards, MarketTrading

    assert {"condition_id", "current_size"} <= set(Position.model_fields)
    assert {
        "id",
        "slug",
        "condition_id",
        "question",
        "version",
        "outcomes",
        "rewards",
        "state",
        "trading",
    } <= set(Market.model_fields)
    assert {"token_id", "position_id"} <= set(MarketOutcome.model_fields)
    assert {"rewards_min_size", "rewards_max_spread", "holding_rewards_enabled"} <= set(
        MarketRewards.model_fields
    )
    assert {"minimum_tick_size", "minimum_order_size", "fee_schedule"} <= set(MarketTrading.model_fields)


def test_exception_types_exist():
    assert issubclass(OrderHeartbeatMismatchError, PolymarketError)
    assert issubclass(InsufficientAllowanceError, PolymarketError)
    assert issubclass(UserInputError, PolymarketError)
    assert MarketSpec(asset_ids=["1"], custom_feature_enabled=True).asset_ids
    assert RelayerApiKey(key="k", address="0x" + "11" * 20).address


def test_sdk_internals_we_lean_on_exist():
    """Private SDK pieces the live exchange uses (pinned below 0.15): V2 ids, balance refresh."""
    from polymarket._internal.actions.account import build_update_balance_allowance_request
    from polymarket._internal.protocol import is_v2_position_id
    from polymarket._internal.wallet import signature_type_for
    from polymarket.models.clob.account import ClobTrade, MakerOrder
    from polymarket.models.clob.rewards import UserEarning

    path, params = build_update_balance_allowance_request(
        asset_type="CONDITIONAL", asset_id="7" * 77, signature_type=signature_type_for("DEPOSIT_WALLET")
    )
    assert path == "/balance-allowance/update" and params["token_id"] == "7" * 77
    assert is_v2_position_id("111") and not is_v2_position_id("7" * 77)
    assert {"id", "matched_at", "maker_orders", "status"} <= set(ClobTrade.model_fields)
    assert {"maker_address", "asset_id", "side", "price", "matched_amount"} <= set(MakerOrder.model_fields)
    assert "earnings" in UserEarning.model_fields
