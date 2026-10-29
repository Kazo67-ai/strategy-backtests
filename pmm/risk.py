"""Risk limits. With ~100 EUR one bad fill can cost a quarter of the account, so the
bot would rather stop quoting than guess."""

from __future__ import annotations

from collections import deque
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from pmm.config import RiskSettings, SelectionSettings
from pmm.models import MarketInfo


class RiskManager:
    def __init__(self, risk: RiskSettings, selection: SelectionSettings) -> None:
        self.risk = risk
        self.selection = selection
        self._mids: dict[str, deque[tuple[float, float]]] = {}
        self._cooldown_until: dict[str, float] = {}
        self._day: str | None = None
        self.day_start_equity: Decimal | None = None
        self.halted_reason: str | None = None

    # --- account level -------------------------------------------------------------

    def update_equity(self, equity: Decimal, now: datetime) -> bool:
        """Track the UTC day's starting equity. Returns True once the daily loss limit is hit."""
        day = now.astimezone(UTC).date().isoformat()
        if day != self._day:
            self._day = day
            self.day_start_equity = equity
        assert self.day_start_equity is not None
        if equity <= self.day_start_equity - self.risk.max_daily_loss_usd:
            self.halted_reason = (
                f"daily loss limit: equity {equity:.2f} vs {self.day_start_equity:.2f} at UTC day start"
            )
            return True
        return False

    def stop_requested(self) -> bool:
        return Path(self.risk.stop_file).exists()

    # --- market level --------------------------------------------------------------

    def record_mid(self, condition_id: str, mid: float, ts: float) -> None:
        window = self._mids.setdefault(condition_id, deque())
        window.append((ts, mid))
        while window and ts - window[0][0] > self.risk.vol_window_seconds:
            window.popleft()
        prices = [m for _, m in window]
        if max(prices) - min(prices) >= self.risk.vol_move_limit:
            self.start_cooldown(condition_id, ts)

    def start_cooldown(self, condition_id: str, ts: float) -> None:
        self._cooldown_until[condition_id] = ts + self.risk.cooldown_seconds
        self._mids.pop(condition_id, None)

    def cooling_down(self, condition_id: str, ts: float) -> bool:
        return ts < self._cooldown_until.get(condition_id, 0.0)

    def blackout(self, market: MarketInfo, now: datetime) -> str | None:
        """Why we must not quote this market right now, or None."""
        if market.end_date is not None:
            if market.end_date - now < timedelta(hours=self.selection.min_hours_to_end):
                return "close to its end date"
        question = market.question.lower()
        for window in self.risk.blackouts:
            match = window.match.lower()
            if (match == market.condition_id.lower() or match in question) and (
                window.start <= now <= window.end
            ):
                return f"blackout window '{window.match}'"
        return None
