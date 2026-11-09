"""What the bot's markets pay under Polymarket's per-minute scoring, from minute_sampler.py data.

Per minute and market, a 20-share bot quoting both sides (near the band edge when it is
alone, at the configured band otherwise) gets

    share = bot Q_min / (bot Q_min + others' Q_min)      (others: mean of their two sides,
                                                           the bot's own convention)

and over a day Polymarket pays pool x the average share over the minutes the bot quoted
(minutes with no maker at all don't count). This prints, per market and for a
one-market bot that picks a market every hour:

  * a single look (the first minute of the hour, capped at half the pool like the bot)
    against what the following hour actually averaged: how much one look overstates;
  * picking on a single look (the old bot) vs picking on last hour's average (the
    ``realized_hours`` rule): $/day for one market slot;
  * Polymarket's ``market_competitiveness`` against our measured competition.

    python research/minute_report.py [--db research/data/minute.sqlite]
"""

from __future__ import annotations

import argparse
import collections
import math
import sqlite3
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pmm.rewards import MAX_PLANNING_SHARE, q_min  # noqa: E402


def minute_share(mid, o1, o2, b1, b2, e1, e2, no_price) -> float | None:
    """The bot's share in one sample; None when it would not quote (no price)."""
    if no_price:
        return None
    others = (o1 + o2) / 2
    if others <= 0:
        mine = q_min(e1, e2, mid) or q_min(b1, b2, mid)
        return 1.0 if mine > 0 else None
    mine = q_min(b1, b2, mid)
    return mine / (mine + others) if mine > 0 else 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="research/data/minute.sqlite")
    args = ap.parse_args()
    c = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    meta = {cid: (q, pool) for cid, q, pool in c.execute("SELECT condition_id, question, pool FROM markets")}
    t0, t1, n = c.execute("SELECT min(ts), max(ts), count(DISTINCT ts) FROM samples").fetchone()
    if not n:
        print("no samples yet")
        return
    hours = (t1 - t0) / 3600
    print(f"{n} minute samples over {hours:.1f} h, {len(meta)} markets\n")

    # per market, per hour bucket: list of shares; plus the first sample's (single-look) share
    by_hour: dict[tuple[str, int], list[float]] = collections.defaultdict(list)
    first: dict[tuple[str, int], float] = {}
    alone = collections.Counter()
    total = collections.Counter()
    others_mean = collections.defaultdict(list)
    for ts, cid, mid, o1, o2, b1, b2, e1, e2, npx in c.execute(
        "SELECT ts, condition_id, mid, others_q1, others_q2, band_q1, band_q2, edge_q1, edge_q2, no_price "
        "FROM samples ORDER BY ts"
    ):
        h = int((ts - t0) // 3600)
        s = minute_share(mid, o1, o2, b1, b2, e1, e2, npx)
        if s is None:
            continue
        by_hour[(cid, h)].append(s)
        first.setdefault((cid, h), s)
        total[cid] += 1
        alone[cid] += s >= 0.999
        others_mean[cid].append(
            min(o1, o2) if not (0.10 <= mid <= 0.90) else max(min(o1, o2), max(o1, o2) / 3)
        )

    # 1. per market over the whole recording
    print(f"{'market':50} {'pool':>5} {'alone':>6} {'avg share':>9} {'$/day':>7}")
    day_value = {}
    for cid, (q, pool) in sorted(meta.items(), key=lambda kv: -kv[1][1]):
        shares = [s for (m, _), v in by_hour.items() if m == cid for s in v]
        if not shares:
            continue
        avg = statistics.fmean(shares)
        day_value[cid] = avg * pool
        print(f"{q[:50]:50} {pool:5.0f} {alone[cid] / total[cid]:6.0%} {avg:9.1%} {avg * pool:7.2f}")

    # 2. single look vs the hour that follows
    pairs = [
        (min(first[k], MAX_PLANNING_SHARE), statistics.fmean(v)) for k, v in by_hour.items() if len(v) >= 30
    ]
    looked = [a for a, _ in pairs]
    got = [b for _, b in pairs]
    print(
        f"\nsingle look (capped at {MAX_PLANNING_SHARE:.0%}) vs the next hour's average share, {len(pairs)} market-hours:"
    )
    if pairs:
        print(f"  mean look {statistics.fmean(looked):.1%}, mean hour {statistics.fmean(got):.1%}")
    empty = [b for a, b in pairs if a >= MAX_PLANNING_SHARE - 1e-9]
    if empty:
        print(
            f"  looks that saw an empty band ({len(empty)}): the hour then averaged {statistics.fmean(empty):.1%} share"
        )

    # 3. a one-market bot: pick every hour on a single look, or on last hour's average
    hours_n = max(h for _, h in by_hour) + 1
    pool = {cid: p for cid, (_, p) in meta.items()}
    look_total = real_total = 0.0
    for h in range(1, hours_n):
        cands = [cid for (cid, hh) in by_hour if hh == h and len(by_hour[(cid, hh)]) >= 30]
        if not cands:
            continue
        pick_look = max(cands, key=lambda cid: min(first[(cid, h)], MAX_PLANNING_SHARE) * pool[cid])
        with_past = [cid for cid in cands if (cid, h - 1) in by_hour]
        pick_real = max(
            with_past or cands,
            key=lambda cid: (
                min(
                    min(first[(cid, h)], MAX_PLANNING_SHARE),
                    statistics.fmean(by_hour.get((cid, h - 1), [1.0])),
                )
                * pool[cid]
            ),
        )
        look_total += statistics.fmean(by_hour[(pick_look, h)]) * pool[pick_look] / 24
        real_total += statistics.fmean(by_hour[(pick_real, h)]) * pool[pick_real] / 24
    span = hours_n - 1
    if span:
        print(f"\none-market bot over {span} h, earning by Polymarket's per-minute rule:")
        print(f"  picking on a single look:       ${look_total:6.2f}  (${look_total * 24 / span:.2f}/day)")
        print(f"  picking on last hour's average: ${real_total:6.2f}  (${real_total * 24 / span:.2f}/day)")

    # 4. Polymarket's competitiveness vs measured competition
    comp = collections.defaultdict(list)
    for cid, v in c.execute(
        "SELECT condition_id, competitiveness FROM listings WHERE competitiveness IS NOT NULL"
    ):
        comp[cid].append(v)
    xs, ys = [], []
    for cid, values in comp.items():
        if others_mean.get(cid):
            xs.append(statistics.fmean(others_mean[cid]))
            ys.append(statistics.fmean(values))
    pos = [(x, y) for x, y in zip(xs, ys, strict=True) if x > 0 and y > 0]
    if len(pos) >= 5:
        lx = [math.log(x) for x, _ in pos]
        ly = [math.log(y) for _, y in pos]
        r = statistics.correlation(lx, ly)
        ratio = statistics.median(x / y for x, y in pos)
        print(
            f"\nmarket_competitiveness vs our measured others' Q_min (day means, {len(pos)} markets):"
            f" log correlation {r:.2f}, median ratio ours/theirs {ratio:.0f}"
        )
        zero_ours = sum(1 for x, y in zip(xs, ys, strict=True) if x == 0 and y > 0)
        print(f"  markets we saw as empty all day but Polymarket rates as contested: {zero_ours}")


if __name__ == "__main__":
    main()
