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
        self._jumped_at: dict[str, float] = {}  # a move waiting to be confirmed by the next pass
        self._day: str | None = None
        self.day_start_equity: Decimal | None = None
        self._equity: deque[Decimal] = deque()  # the last few readings, for a steady loss check
        self.halted_reason: str | None = None

    # --- account level -------------------------------------------------------------

    def update_equity(self, equity: Decimal, now: datetime) -> bool:
        """Track the UTC day's starting equity. Returns True once the daily loss limit is hit.

        The check uses the median of the last ``loss_check_passes`` readings: positions in
        thin books are marked at mids that flicker, which swung equity about $2 between
        passes and halted a run on one low reading (2026-11-02 23:02, $99.37 after $101.17).
        """
        self._equity.append(equity)
        while len(self._equity) > max(1, self.risk.loss_check_passes):
            self._equity.popleft()
        equity = sorted(self._equity)[len(self._equity) // 2]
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

    def resume_day(self, day: str, start_equity: Decimal) -> None:
        """Carry a UTC day's starting equity over a restart (``day`` is YYYY-MM-DD)."""
        self._day = day
        self.day_start_equity = start_equity

    def shift_day_start(self, amount: Decimal) -> None:
        """Move the day's reference by a deposit (+), withdrawal (-) or payout: not trading."""
        if self.day_start_equity is None:
            return
        self.day_start_equity += amount
        self._equity = deque(e + amount for e in self._equity)

    def clear_halt(self) -> None:
        """Start the new day's loss check afresh after a halt (old readings would skew the median)."""
        self.halted_reason = None
        self._equity.clear()

    def stop_requested(self) -> bool:
        return Path(self.risk.stop_file).exists()

    # --- market level --------------------------------------------------------------

    def record_mid(self, condition_id: str, mid: float, ts: float) -> None:
        """Track the mid; start a cooldown when it moves ``vol_move_limit`` within the window.

        With ``vol_confirm`` a move must still be there on the next pass. In thin books one
        order flashing or flickering at the top moved the size-adjusted mid 3c and back
        within a pass (run L: a 10 s flash bid; run N: an ask flipping 0.65 / 0.73), and each
        cost a 10-minute pause. A move that holds still pauses, one pass later; quoting is
        held meanwhile (``unconfirmed``), so a real move is never quoted into.
        """
        window = self._mids.setdefault(condition_id, deque())
        while window and ts - window[0][0] > self.risk.vol_window_seconds:
            window.popleft()
        limit = self.risk.vol_move_limit - 1e-9
        jumped_at = self._jumped_at.pop(condition_id, None)
        if jumped_at is not None:
            before = [m for t, m in window if t < jumped_at]
            if before and max([*before, mid]) - min([*before, mid]) >= limit:
                self.start_cooldown(condition_id, ts)  # it held: a real move
                return
            # it came back: forget the flash so it can't trigger the window again
            self._mids[condition_id] = window = deque((t, m) for t, m in window if t < jumped_at)
        window.append((ts, mid))
        prices = [m for _, m in window]
        if max(prices) - min(prices) >= limit:
            if self.risk.vol_confirm and jumped_at is None:
                self._jumped_at[condition_id] = ts
            else:
                self.start_cooldown(condition_id, ts)

    def unconfirmed(self, condition_id: str) -> bool:
        """A move seen this pass that the next pass has to confirm: don't quote meanwhile."""
        return condition_id in self._jumped_at

    def start_cooldown(self, condition_id: str, ts: float) -> None:
        self._cooldown_until[condition_id] = ts + self.risk.cooldown_seconds
        self._mids.pop(condition_id, None)
        self._jumped_at.pop(condition_id, None)

    def cooling_down(self, condition_id: str, ts: float) -> bool:
        return ts < self._cooldown_until.get(condition_id, 0.0)

    def quiet(self, now: datetime) -> str | None:
        """Why nothing is quoted at this hour (``quiet_hours_utc``), or None.

        Fills cost the most from 15 to 18 UTC (US morning news): -$0.43 per market-hour against
        $0.48 of rewards, over 113 market-hours of paper runs (research/hour_study.py).
        """
        hour = now.astimezone(UTC).hour
        for start, end in self.risk.quiet_hours_utc:
            inside = start <= hour < end if start <= end else (hour >= start or hour < end)
            if inside:
                return f"quiet hours ({start:02d}-{end:02d} UTC)"
        return None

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
