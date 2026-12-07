"""What actually happened: rewards, fills and adverse selection per market.

Markout = how the mid moved after each fill, in our favour (+) or against us (-).
Spread capture is the markout at the moment of the fill; the 1-hour markout is the
trading profit that survives informed flow. A market where rewards don't cover the
1-hour markout loses money however good the reward pool looks.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pmm.journal import Journal

HORIZONS = (("1m", 60), ("10m", 600), ("1h", 3600))


@dataclass
class MarketReport:
    condition_id: str
    question: str
    hours_quoted: float = 0.0
    est_reward_per_day: float = 0.0
    paid_rewards: float = 0.0
    fills: int = 0
    volume: float = 0.0
    capture: float = 0.0  # $ edge at fill time vs the mid
    markouts: dict[str, float] = field(default_factory=dict)  # $ by horizon
    unmarked: int = 0  # fills too recent for the longest horizon
    scoring_checks: int = 0  # live: orders Polymarket was asked about
    scoring_ok: int = 0  # ...and how many of them scored
    share_checks: int = 0  # live: Polymarket's reward percentage vs our estimate
    polymarket_share: float = 0.0  # mean of Polymarket's number (as returned)
    our_share: float = 0.0  # mean of our estimated share, 0-1

    @property
    def trading_pnl(self) -> float:
        return self.markouts.get("1h", self.capture)

    def advice(self) -> str:
        reward = self.paid_rewards or self.est_reward_per_day * self.hours_quoted / 24
        if self.fills and self.trading_pnl < 0 and reward + self.trading_pnl < 0:
            return "losing: adverse selection > rewards. Widen band_fraction or drop it."
        if self.fills and self.markouts.get("1h", 0) < 0 < self.capture:
            return "fills look good at first, then price runs: informed flow. Quote wider."
        if self.hours_quoted > 48 and self.est_reward_per_day < 1:
            return "below the $1/day payout minimum: rewards may never be paid."
        return "ok"


def _yes_terms(outcome: str, side: str, price: float) -> tuple[int, float]:
    """(+1 long YES / -1 short YES, price in YES terms) for a fill."""
    long_yes = (side == "BUY") == (outcome == "YES")
    yes_price = price if outcome == "YES" else 1 - price
    return (1 if long_yes else -1), yes_price


def build(journal: Journal) -> list[MarketReport]:
    reports: dict[str, MarketReport] = {}
    for cid, question in journal.rows("SELECT condition_id, question FROM markets"):
        reports[cid] = MarketReport(cid, question or cid)

    for cid, first, last, est in journal.rows(
        "SELECT condition_id, MIN(ts), MAX(ts), AVG(est_daily) FROM snapshots GROUP BY condition_id"
    ):
        r = reports.setdefault(cid, MarketReport(cid, cid))
        r.hours_quoted = (last - first) / 3600
        r.est_reward_per_day = est or 0.0

    for cid, total in journal.rows("SELECT condition_id, SUM(earnings) FROM rewards GROUP BY condition_id"):
        reports.setdefault(cid, MarketReport(cid, cid)).paid_rewards = total or 0.0

    for cid, checks, ok in journal.rows(
        "SELECT condition_id, COUNT(*), SUM(scoring) FROM scoring GROUP BY condition_id"
    ):
        r = reports.setdefault(cid, MarketReport(cid, cid))
        r.scoring_checks, r.scoring_ok = checks, ok or 0
    for cid, checks, theirs, ours in journal.rows(
        "SELECT condition_id, COUNT(*), AVG(polymarket), AVG(estimate) FROM shares GROUP BY condition_id"
    ):
        r = reports.setdefault(cid, MarketReport(cid, cid))
        r.share_checks, r.polymarket_share, r.our_share = checks, theirs or 0.0, ours or 0.0

    last_ts = journal.rows("SELECT MAX(ts) FROM snapshots")[0][0] or 0.0
    for ts, cid, outcome, side, price, size, mid in journal.rows(
        "SELECT ts, condition_id, outcome, side, price, size, mid FROM fills"
    ):
        r = reports.setdefault(cid, MarketReport(cid, cid))
        direction, yes_price = _yes_terms(outcome, side, price)
        r.fills += 1
        r.volume += size * price
        if mid is not None:
            r.capture += direction * (mid - yes_price) * size
        for name, seconds in HORIZONS:
            if ts + seconds > last_ts:
                if name == HORIZONS[-1][0]:
                    r.unmarked += 1
                continue
            later = journal.mid_at(cid, ts + seconds)
            if later is not None:
                r.markouts[name] = r.markouts.get(name, 0.0) + direction * (later - yes_price) * size
    return sorted(reports.values(), key=lambda r: r.hours_quoted, reverse=True)


def render(reports: list[MarketReport], journal: Journal) -> str:
    lines = []
    equity = journal.rows("SELECT ts, equity FROM equity ORDER BY ts")
    if equity:
        start, end = equity[0][1], equity[-1][1]
        peak, drawdown = start, 0.0
        for _, value in equity:
            peak = max(peak, value)
            drawdown = max(drawdown, peak - value)
        days = max((equity[-1][0] - equity[0][0]) / 86400, 1e-9)
        lines.append(
            f"Equity {start:.2f} -> {end:.2f} ({end - start:+.2f}) over {days:.1f} days, "
            f"max drawdown {drawdown:.2f}"
        )
        lines.append("(paper equity has no rewards in it; live rewards arrive daily as cash)")
    for r in reports:
        lines.append("")
        lines.append(r.question[:90])
        lines.append(
            f"  quoted {r.hours_quoted:.1f} h | est. reward ${r.est_reward_per_day:.2f}/day | "
            f"paid rewards ${r.paid_rewards:.2f}"
        )
        marks = "  ".join(f"{k} {v:+.2f}" for k, v in r.markouts.items())
        lines.append(
            f"  fills {r.fills} (${r.volume:.2f}) | capture {r.capture:+.2f} | markouts {marks or '-'}"
            + (f" | {r.unmarked} fills too recent" if r.unmarked else "")
        )
        if r.scoring_checks or r.share_checks:
            lines.append(
                f"  live: orders scoring {r.scoring_ok}/{r.scoring_checks} checks"
                + (
                    f" | Polymarket's share {r.polymarket_share:g} (its own number) vs our estimate "
                    f"{100 * r.our_share:.1f}% over {r.share_checks} checks"
                    if r.share_checks
                    else ""
                )
            )
        lines.append(f"  -> {r.advice()}")
    lines.extend(_live_summary(journal))
    if not reports:
        lines.append("Journal is empty. Run the bot first (paper mode is fine).")
    return "\n".join(lines)


BAND_BUCKETS = ((0.0, 0.5), (0.5, 0.75), (0.75, 0.9), (0.9, 9.9))


def _live_summary(journal: Journal) -> list[str]:
    """Live only: do orders score by where they sit in the band, and what was paid per day."""
    lines = []
    rows = journal.rows("SELECT band_position, scoring FROM scoring WHERE band_position IS NOT NULL")
    if rows:
        lines += [
            "",
            "Do our orders score? (Polymarket's answer, by position in the reward band: 0 = mid, 1 = edge)",
        ]
        for lo, hi in BAND_BUCKETS:
            hits = [ok for pos, ok in rows if lo <= pos < hi]
            if hits:
                label = f"{lo:.2f}-{hi:.2f}" if hi < 9 else f"{lo:.2f}+"
                lines.append(f"  {label:>9}: {sum(hits)}/{len(hits)} scoring ({sum(hits) / len(hits):.0%})")
    paid = journal.rows("SELECT date, SUM(earnings), COUNT(*) FROM rewards GROUP BY date ORDER BY date")
    if paid:
        lines += ["", "Rewards Polymarket paid (today: accrued so far)"]
        lines += [f"  {day}: ${total:.2f} across {n} market(s)" for day, total, n in paid]
    return lines
