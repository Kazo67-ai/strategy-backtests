"""Replay the volatility pause on the mids the bot journaled: fixed rule vs confirmed moves.

For every market in the given paper runs, feed the per-pass size-adjusted mids to
``RiskManager`` twice (``vol_confirm`` off and on) and compare the time spent paused.
Where only the old rule was paused, the new rule would have been quoting: those
stretches are checked against the real taker prints the side scanner recorded
(``watch.sqlite``), with our quotes at the market's band distance around the mid, to see
which prints would have filled us and what each fill was worth 5 minutes later.

    PYTHONPATH=. python research/pause_replay.py data/d data/e ... data/n
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from pmm.config import RiskSettings, SelectionSettings
from pmm.risk import RiskManager

BAND_FRACTION = 0.6
SHARES = 20


def paused_spans(mids: list[tuple[float, float]], confirm: bool) -> tuple[list[tuple[float, float]], int]:
    """(start, end) of every stretch the rule keeps the market from quoting, and cooldowns started."""
    r = RiskManager(RiskSettings(vol_confirm=confirm), SelectionSettings())
    spans, start, cooldowns = [], None, 0
    for i, (ts, mid) in enumerate(mids):
        was_cooling = r.cooling_down("m", ts)
        if not was_cooling:
            r.record_mid("m", mid, ts)
            if r.cooling_down("m", ts):
                cooldowns += 1
        held = r.cooling_down("m", ts) or r.unconfirmed("m")
        if held and start is None:
            start = ts
        if not held and start is not None:
            spans.append((start, ts))
            start = None
        if i == len(mids) - 1 and start is not None:
            spans.append((start, ts))
    return spans, cooldowns


def minus(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Parts of the spans in ``a`` not covered by ``b``."""
    out = []
    for s, e in a:
        cur = s
        for bs, be in sorted(b):
            if be <= cur or bs >= e:
                continue
            if bs > cur:
                out.append((cur, bs))
            cur = max(cur, be)
        if cur < e:
            out.append((cur, e))
    return out


def main(runs: list[Path]) -> None:
    total = {"old": 0.0, "new": 0.0, "old_cd": 0, "new_cd": 0, "fills": 0, "value": 0.0, "checked": 0.0}
    for run in runs:
        journal = run / "paper-journal.sqlite"
        if not journal.exists():
            continue
        j = sqlite3.connect(f"file:{journal}?mode=ro", uri=True)
        watch = run / "watch.sqlite"
        w = sqlite3.connect(f"file:{watch}?mode=ro", uri=True) if watch.exists() else None
        markets = j.execute("SELECT condition_id, question, max_spread FROM markets").fetchall()
        for cid, question, band in markets:
            mids = j.execute(
                "SELECT ts, mid FROM snapshots WHERE condition_id = ? AND mid IS NOT NULL ORDER BY ts", (cid,)
            ).fetchall()
            if len(mids) < 3:
                continue
            old, old_cd = paused_spans(mids, confirm=False)
            new, new_cd = paused_spans(mids, confirm=True)
            old_s = sum(e - s for s, e in old)
            new_s = sum(e - s for s, e in new)
            total["old"] += old_s
            total["new"] += new_s
            total["old_cd"] += old_cd
            total["new_cd"] += new_cd
            freed = minus(old, new)  # quoting under the new rule, paused under the old
            fills, value = 0, 0.0
            if w is not None and freed:
                distance = band * BAND_FRACTION
                for s, e in freed:
                    total["checked"] += e - s
                    for ts, price, direction in w.execute(
                        "SELECT ts, yes_price, direction FROM prints WHERE cid = ? AND ts BETWEEN ? AND ?",
                        (cid, s, e),
                    ):
                        mid = next((m for t, m in reversed(mids) if t <= ts), None)
                        later = next((m for t, m in mids if t >= ts + 300), None)
                        if mid is None or later is None:
                            continue
                        bid, ask = mid - distance, mid + distance
                        if direction < 0 and price <= bid:
                            fills += 1
                            value += (later - bid) * SHARES
                        elif direction > 0 and price >= ask:
                            fills += 1
                            value += (ask - later) * SHARES
            total["fills"] += fills
            total["value"] += value
            if old_cd != new_cd or fills:
                print(
                    f"{run.name} {question[:55]:55} cooldowns {old_cd} -> {new_cd}, paused {old_s / 60:5.1f} -> "
                    f"{new_s / 60:5.1f} min"
                    + (
                        f" | prints that would have filled us meanwhile: {fills} ({value:+.2f}$ after 5 min)"
                        if w
                        else ""
                    )
                )
    print(
        f"\nall runs: cooldowns {total['old_cd']} -> {total['new_cd']}, paused {total['old'] / 60:.0f} -> "
        f"{total['new'] / 60:.0f} min; extra quoting checked against prints: {total['checked'] / 60:.0f} min, "
        f"{total['fills']} would-be fills worth {total['value']:+.2f}$ after 5 min"
    )


if __name__ == "__main__":
    main([Path(p) for p in sys.argv[1:]])
