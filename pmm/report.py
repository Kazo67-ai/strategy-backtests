"""What actually happened: rewards, fills and adverse selection per market.

Markout = how the mid moved after each fill, in our favour (+) or against us (-).
Spread capture is the markout at the moment of the fill; the 1-hour markout is the
trading profit that survives informed flow. A market where rewards don't cover the
1-hour markout loses money however good the reward pool looks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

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
    scoring_ok: int = 0  # live: resting orders Polymarket said were scoring, summed over checks
    scoring_checked: int = 0
    share_checks: int = 0  # live: Polymarket's own share of the pool, averaged over 5-minute checks
    share_polymarket: float = 0.0  # %
    share_estimate: float = 0.0  # % (bot's planning estimate)
    share_rule: float = 0.0  # % (published rule, uncapped)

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

    for cid, detail in journal.rows("SELECT condition_id, detail FROM events WHERE kind = 'scoring'"):
        ok, _, checked = (detail or "").partition("/")
        if ok.isdigit() and checked.isdigit():
            r = reports.setdefault(cid, MarketReport(cid, cid))
            r.scoring_ok += int(ok)
            r.scoring_checked += int(checked)

    for cid, n, real, est, rule in journal.rows(
        "SELECT condition_id, COUNT(*), AVG(polymarket_pct), AVG(est_pct), AVG(rule_pct) "
        "FROM reward_shares GROUP BY condition_id"
    ):
        r = reports.setdefault(cid, MarketReport(cid, cid))
        r.share_checks, r.share_polymarket, r.share_estimate, r.share_rule = n, real, est, rule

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
            # at most 10 min past the horizon: after the bot left a market the next snapshot
            # can be hours later, which is not a markout
            later = journal.mid_at(cid, ts + seconds, within=600)
            if later is not None:
                r.markouts[name] = r.markouts.get(name, 0.0) + direction * (later - yes_price) * size
    return sorted(reports.values(), key=lambda r: r.hours_quoted, reverse=True)


def daily_estimates(journal: Journal, column: str = "est_daily") -> dict[tuple[str, str], float]:
    """The bot's estimated reward in $ per (UTC date, market): its $/day estimate summed over
    the time it was recorded (each snapshot counts until the next, at most a minute).

    ``est_daily`` is the bot's planning estimate (a lone share capped at 50%, as the selector
    uses); ``formula_daily`` is the published rule without that cap.
    """
    if column not in ("est_daily", "formula_daily"):
        raise ValueError(column)
    out: dict[tuple[str, str], float] = {}
    rows = journal.rows(f"SELECT condition_id, ts, {column} FROM snapshots ORDER BY condition_id, ts")
    for (cid, ts, est), (next_cid, next_ts, _) in zip(rows, rows[1:], strict=False):
        if next_cid != cid:
            continue
        day = datetime.fromtimestamp(ts, UTC).date().isoformat()
        out[(day, cid)] = out.get((day, cid), 0.0) + (est or 0.0) * min(next_ts - ts, 60.0) / 86400
    return out


def render_daily(journal: Journal) -> list[str]:
    """Paid vs estimated per UTC day (live): the number the first live run is for."""
    paid = {(day, cid): amount for day, cid, amount in journal.rows("SELECT * FROM rewards")}
    if not paid:
        return []
    estimated = daily_estimates(journal)
    formula = daily_estimates(journal, "formula_daily")
    questions = dict(journal.rows("SELECT condition_id, question FROM markets"))
    lines = [
        "",
        "Rewards per UTC day: estimated by the bot vs paid by Polymarket (today: so far)",
        "(est. = the bot's planning estimate, a lone share capped at 50%;",
        " rule = Polymarket's published rule without that cap)",
    ]
    for day in sorted({d for d, _ in (*paid, *estimated)}):
        cids = {c for d, c in (*paid, *estimated) if d == day}
        est = sum(estimated.get((day, c), 0.0) for c in cids)
        rule = sum(formula.get((day, c), 0.0) for c in cids)
        got = sum(paid.get((day, c), 0.0) for c in cids)
        ratio = f"{got / est:.0%} of the estimate" if est > 0.005 else "no estimate"
        lines.append(f"  {day}: est. ${est:.2f} (rule ${rule:.2f}), paid ${got:.2f} ({ratio})")
        for c in sorted(cids, key=lambda c: -estimated.get((day, c), 0.0)):
            e, p = estimated.get((day, c), 0.0), paid.get((day, c), 0.0)
            if e >= 0.005 or p >= 0.005:
                lines.append(f"    est. ${e:6.2f}  paid ${p:6.2f}  {(questions.get(c) or c)[:60]}")
    return lines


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
    lines += render_daily(journal)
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
        if r.scoring_checked:
            lines.append(
                f"  orders scoring rewards: {r.scoring_ok} of {r.scoring_checked} checked "
                f"({r.scoring_ok / r.scoring_checked:.0%}; Polymarket's own answer, every 5 min)"
            )
        if r.share_checks:
            lines.append(
                f"  share of the pool, Polymarket's live figure: {r.share_polymarket:.2f}% "
                f"vs bot estimate {r.share_estimate:.1f}% (published rule {r.share_rule:.1f}%), "
                f"average of {r.share_checks} checks"
            )
        lines.append(f"  -> {r.advice()}")
    if not reports:
        lines.append("Journal is empty. Run the bot first (paper mode is fine).")
    return "\n".join(lines)
