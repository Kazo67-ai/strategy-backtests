"""Reward markets whose mid is outside [0.10, 0.90]: only two-sided makers score there.

Two things the bot's selector gets wrong in this region (pmm/rewards.py):

1. Competition. Outside [0.10, 0.90] each maker scores min(Q_one, Q_two) of their OWN
   orders, so one-sided liquidity (e.g. a whale's 0.97 NO bid) scores nothing. The sum
   of everyone's Q_min is at most min(sum Q_one, sum Q_two) of the whole book, which
   can be far below the (Q_one + Q_two) / 2 that estimated_share() assumes.
2. Capital. Quoting both sides with two BUYs needs ~N dollars (the expensive side costs
   ~0.95 a share). Holding N of the CHEAP token and offering it back (SELL cheap at the
   ask) plus a BUY cheap at the bid needs only ~N * (bid + mid): about 2 * p * N.

For every such market with an active pool >= --min-rate, this re-fetches the live book
and prints both competition bounds, our share at min size, and capital both ways.

    python research/extreme_mid.py research/data/landscape_<utc>.csv
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from polymarket import AsyncPublicClient  # noqa: E402

from pmm.exchange import book_from_sdk  # noqa: E402
from pmm.models import MarketInfo  # noqa: E402
from pmm.rewards import adjusted_mid, competitor_scores, order_score  # noqa: E402

OUT = Path(__file__).parent / "data"


def quote_plan(mid: float, v: float, tick: float, frac: float = 0.5):
    """Bid/ask at frac of the band from the adjusted mid, on the tick grid, inside (0,1)."""
    bid = max(tick, round((mid - frac * v) / tick) * tick)
    ask = min(1 - tick, round((mid + frac * v) / tick) * tick)
    return bid, ask


async def main(path: Path, min_rate: float) -> None:
    rows = [r for r in csv.DictReader(path.open())]
    ext = []
    for r in rows:
        try:
            mid = float(r["mid"])
        except (KeyError, ValueError):
            continue
        if float(r["rate"]) >= min_rate and not (0.10 <= mid <= 0.90):
            ext.append(r)
    print(f"{len(ext)} markets with mid outside [0.10,0.90] and pool >= ${min_rate}/day")
    out = []
    async with AsyncPublicClient() as client:
        # yes asset ids are not in the CSV; one pass over the reward-market listing (~30 s)
        wanted = {r["condition_id"] for r in ext}
        info = {}
        n_seen = 0
        async for page in client.list_reward_markets(
            order_by="rate_per_day", sort_direction="DESC", page_size=500
        ):
            for rm in page.items:
                if str(rm.condition_id) in wanted:
                    info[str(rm.condition_id)] = rm
            n_seen += len(page.items)
            if not page.items or len(info) == len(wanted) or n_seen >= 20_000:
                break
        yes_ids = {}
        for cid, mr in info.items():
            toks = list(mr.tokens)
            yes = next((t for t in toks if t.outcome.strip().lower() == "yes"), toks[0])
            no = next((t for t in toks if t is not yes), toks[-1])
            yes_ids[cid] = (str(yes.asset_id), str(no.asset_id))
        books = {}
        ids = [y for y, _ in yes_ids.values()]
        for i in range(0, len(ids), 400):
            for ob in await client.get_order_books(asset_ids=ids[i : i + 400]):
                books[str(ob.asset_id)] = book_from_sdk(ob)
    for r in ext:
        cid = r["condition_id"]
        if cid not in yes_ids or yes_ids[cid][0] not in books:
            continue
        book = books[yes_ids[cid][0]]
        m = MarketInfo(
            condition_id=cid,
            question=r["question"],
            yes_asset=yes_ids[cid][0],
            no_asset=yes_ids[cid][1],
            reward_min_size=Decimal(r["min_size"]),
            reward_max_spread=Decimal(r["max_spread"]),
            daily_rate=Decimal(r["rate"]),
        )
        amid = adjusted_mid(book, m.reward_min_size)
        if amid is None:
            continue
        mid = float(amid)
        v = float(m.reward_max_spread)
        n = float(m.reward_min_size)
        q1, q2 = competitor_scores(book, m, amid)
        tick = float(book.tick)
        bid, ask = quote_plan(mid, v, tick)
        my1 = order_score(v, max(0.0, mid - bid), n)
        my2 = order_score(v, max(0.0, ask - mid), n)
        mine = min(my1, my2)
        others_avg = (q1 + q2) / 2  # what pmm.rewards.estimated_share assumes
        others_min = min(q1, q2)  # upper bound on everyone's two-sided Q_min here
        share_avg = mine / (mine + others_avg) if mine > 0 else 0.0
        share_min = mine / (mine + others_min) if mine > 0 else 0.0
        cap_two_buys = n * bid + n * (1 - ask)
        cheap = mid if mid < 0.5 else 1 - mid
        cap_cheap = n * (bid if mid < 0.5 else 1 - ask) + n * cheap
        rate = float(r["rate"]) + float(r.get("sponsored_rate") or 0)
        out.append(
            {
                "cid": cid,
                "q": r["question"][:70],
                "rate": rate,
                "mid": round(mid, 4),
                "v": v,
                "n": n,
                "tick": tick,
                "bid": round(bid, 4),
                "ask": round(ask, 4),
                "others_q1": round(q1, 1),
                "others_q2": round(q2, 1),
                "mine": round(mine, 2),
                "share_avg_model": round(share_avg, 3),
                "share_min_bound": round(share_min, 3),
                "cap_two_buys": round(cap_two_buys, 2),
                "cap_cheap_token": round(cap_cheap, 2),
                "inventory_at_risk": round(n * cheap, 2),
                "exp_day_min_bound_cap50": round(min(share_min, 0.5) * rate, 2),
                "end": r.get("end_date", "")[:10],
                "vol24": r.get("volume_24h"),
            }
        )
    out.sort(key=lambda x: -x["exp_day_min_bound_cap50"] / max(x["cap_cheap_token"], 1))
    dest = OUT / (path.stem.replace("landscape", "extreme") + ".json")
    dest.write_text(json.dumps(out))
    one_side_empty = sum(1 for x in out if min(x["others_q1"], x["others_q2"]) == 0)
    print(f"{len(out)} priced; {one_side_empty} have NO in-band liquidity on one side (nobody can score)")
    fits = [x for x in out if x["cap_cheap_token"] <= 40]
    print(
        f"{len(fits)} fit in $40 with the cheap-token method; with two BUYs: "
        f"{sum(1 for x in out if x['cap_two_buys'] <= 40)}"
    )
    print("top by $/day per $ (cheap-token capital, share capped at 50%):")
    for x in out[:30]:
        print(
            f"  ${x['rate']:>6.0f}/d mid {x['mid']:.3f} v{x['v']} n{x['n']:.0f} | others q1 {x['others_q1']:>8.1f} "
            f"q2 {x['others_q2']:>8.1f} mine {x['mine']:>6.1f} | share avg {x['share_avg_model']:.2f} "
            f"minb {x['share_min_bound']:.2f} | cap 2buys ${x['cap_two_buys']:>6.1f} cheap ${x['cap_cheap_token']:>5.1f} "
            f"-> ${x['exp_day_min_bound_cap50']:>6.2f}/d | {x['q']}"
        )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", type=Path)
    ap.add_argument("--min-rate", type=float, default=2.0)
    a = ap.parse_args()
    asyncio.run(main(a.csv, a.min_rate))
