"""Second study: risk-rule grid, two reward estimates, splits by market and by time,
and a breakdown by market type.

    python research/study2.py

Rewards are estimated two ways because the book-based competitor score claims the
whole pool in empty books: (A) our book estimate, (B) 180 x Polymarket's
``market_competitiveness`` (the exchange agent measured our estimate at ~180x that
field across markets, log-log correlation 0.92), whichever is larger. Trading P&L comes
from real prints and does not depend on either.
"""

from __future__ import annotations

import json
import math
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pmm.fills import Print  # noqa: E402
from pmm.sim import minute_grid, replay_trades  # noqa: E402
from research.study import others_q  # noqa: E402

DATA = Path(__file__).parent / "data"
BASE = dict(
    band_fraction=0.6,
    skew_ticks_per_clip=1.0,
    max_skew_ticks=3,
    vol_move_limit=0.03,
    cooldown_seconds=600.0,
    guard_move=0.03,
    max_one_day_change=0.10,
)
GRID = {
    "band_fraction": [0.4, 0.6, 0.8],
    "skew_ticks_per_clip": [0.0, 1.0, 2.0],
    "max_skew_ticks": [1, 3, 6],
    "vol_move_limit": [math.inf, 0.02, 0.03, 0.05],
    "cooldown_seconds": [300.0, 600.0, 1800.0],
    "guard_move": [math.inf, 0.02, 0.03, 0.05],
    "max_one_day_change": [math.inf, 0.05, 0.10, 0.20],
}
CATEGORIES = [
    ("weather", r"temperature|°|rain|snow"),
    ("politics", r"republican|democrat|senate|house|election|trump|minister|government|knesset|shutdown"),
    ("ai/tech", r"model|gemini|gpt|claude|fable|arena|openai|apple|tiktok|app store"),
    ("culture/games", r"game|steam|movie|album|award|song|box office"),
    ("finance", r"earnings|stock|price|fed|rate|ipo|company"),
]


def load():
    recs = []
    for path in sorted(DATA.glob("*.json")):
        rec = json.loads(path.read_text())
        mids = minute_grid([tuple(x) for x in rec["history"]])
        if len(mids) < 120:
            continue
        rec["_mids"] = mids
        rec["_prints"] = [Print(*t) for t in rec["trades"]]
        rec["_q_book"] = others_q(rec)
        rec["_q_alt"] = max(rec["_q_book"], 180 * rec["type"]["competitiveness"])
        rec["_category"] = next(
            (name for name, pat in CATEGORIES if re.search(pat, rec["question"].lower())), "other"
        )
        recs.append(rec)
    return recs


def run(rec, params, part="all", others="book"):
    mids, prints = rec["_mids"], rec["_prints"]
    if part != "all":
        half = mids[len(mids) // 2][0]
        if part == "early":
            mids = [m for m in mids if m[0] < half]
            prints = [p for p in prints if p.ts < half]
        else:
            mids = [m for m in mids if m[0] >= half]
            prints = [p for p in prints if p.ts >= half]
    return replay_trades(
        mids,
        prints,
        max_spread=rec["max_spread"],
        tick=rec["tick"],
        min_size=rec["min_size"],
        min_order_size=rec["min_order_size"],
        daily_rate=rec["rate"],
        others_q=rec["_q_book"] if others == "book" else rec["_q_alt"],
        **params,
    )


def per_day(results, attr):
    days = sum(r.days for r in results) or 1e-9
    return sum(getattr(r, attr) for r in results) / days


def summary(recs, params):
    out = {}
    train, test = recs[::2], recs[1::2]
    for name, group, part in (
        ("train", train, "all"),
        ("test", test, "all"),
        ("early", recs, "early"),
        ("late", recs, "late"),
    ):
        book = [run(r, params, part, "book") for r in group]
        alt = [run(r, params, part, "alt") for r in group]
        out[name] = (
            per_day(book, "trading_pnl"),
            per_day(alt, "reward"),
            per_day(book, "fills"),
        )
    return out


def main() -> None:
    recs = load()
    trades = sum(len(r["trades"]) for r in recs)
    days = [(r["_mids"][-1][0] - r["_mids"][0][0]) / 86400 for r in recs]
    print(
        f"{len(recs)} markets, {trades} taker trades, {sum(days):.0f} market-days (median {statistics.median(days):.1f})"
    )
    print(
        "sources:",
        dict(
            sorted(
                defaultdict(
                    int,
                    {
                        s: sum(1 for r in recs if r.get("source", "rate_per_day") == s)
                        for s in {r.get("source", "rate_per_day") for r in recs}
                    },
                ).items()
            )
        ),
    )

    print("\nOne parameter at a time around the base; $ per market-day.")
    print("trade = trading P&L from real prints; rewB = reward with conservative competition (B)")
    print(
        f"{'param':20} {'value':>6} | {'trade tr/te/early/late':>30} | {'rewB tr/te/early/late':>30} | fills/d"
    )
    for name, values in GRID.items():
        for value in values:
            params = {**BASE, name: value}
            s = summary(recs, params)
            tr = "/".join(f"{s[k][0]:+.2f}" for k in ("train", "test", "early", "late"))
            rw = "/".join(f"{s[k][1]:.2f}" for k in ("train", "test", "early", "late"))
            fl = (s["train"][2] + s["test"][2]) / 2
            flag = " <- base" if value == BASE[name] else ""
            print(f"{name:20} {value:>6} | {tr:>30} | {rw:>30} | {fl:6.2f}{flag}")

    print("\nBreakdown at base parameters (all data); $ per market-day")
    rows = []
    for r in recs:
        x = run(r, BASE, "all", "book")
        y = run(r, BASE, "all", "alt")
        d = max(x.days, 1e-9)
        t = r["type"]
        ratio = t["spread"] / r["max_spread"] if r["max_spread"] else math.inf
        rows.append(
            dict(
                q=r["question"],
                vol=t["volume_24h"],
                ratio=ratio,
                price=r["yes_price"] or 0.5,
                cat=r["_category"],
                delay=r.get("taker_delay"),
                trade=x.trading_pnl / d,
                rewA=x.reward / d,
                rewB=y.reward / d,
                fills=x.fills / d,
                markout=x.markout_1h / d,
                days=d,
            )
        )

    def group(label, key):
        buckets = defaultdict(list)
        for row in rows:
            buckets[key(row)].append(row)
        print(f"\n{label}:")
        for k in sorted(buckets, key=str):
            g = buckets[k]
            dsum = sum(r["days"] for r in g)

            def avg(f, g=g, dsum=dsum):
                return sum(r[f] * r["days"] for r in g) / dsum

            losing = sum(1 for r in g if r["trade"] < 0)
            print(
                f"  {str(k):22} n={len(g):2} trade {avg('trade'):+6.2f} rewA {avg('rewA'):7.2f} "
                f"rewB {avg('rewB'):6.2f} fills {avg('fills'):5.2f} markout1h {avg('markout'):+6.2f} losing {losing}/{len(g)}"
            )

    group("24h volume", lambda r: "<500" if r["vol"] < 500 else "500-5k" if r["vol"] < 5000 else ">5k")
    group(
        "spread / reward band",
        lambda r: "<=1x" if r["ratio"] <= 1 else "1-3x" if r["ratio"] <= 3 else ">3x (wide)",
    )
    group(
        "YES price",
        lambda r: "<0.25" if r["price"] < 0.25 else "0.25-0.75" if r["price"] <= 0.75 else ">0.75",
    )
    group("category", lambda r: r["cat"])
    group(
        "taker delay",
        lambda r: "unknown" if r["delay"] is None else ("none" if not r["delay"] else f"{r['delay']}s"),
    )

    print("\nPer market (base):")
    for row in sorted(rows, key=lambda r: r["trade"]):
        print(
            f"  trade {row['trade']:+6.2f} rewB {row['rewB']:6.2f} fills {row['fills']:5.2f} vol {row['vol']:>9.0f} "
            f"spread/band {row['ratio']:5.1f} p {row['price']:.2f} {row['cat']:13} | {row['q'][:50]}"
        )


if __name__ == "__main__":
    main()
