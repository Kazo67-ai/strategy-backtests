"""Tally maker-relevant flags over every open market on gamma (public, read-only).

Flags: holdingRewardsEnabled, secondsDelay (taker delay), feesEnabled + fee rate,
rfqEnabled / comboStatus (Combos), negRisk, reward pool, best bid/ask, event id.
Used for MAKER_PLAYBOOK.md ideas 4 (neg-risk events), 6 (holding rewards),
7 (taker-delay markets) and 8 (combos).

    python research/gamma_flags.py  -> research/data/gamma_flags_<utc>.json + summary
"""

from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from pathlib import Path

import httpx

OUT = Path(__file__).parent / "data"
URL = "https://gamma-api.polymarket.com/markets"


def pool_rate(m: dict, today: date) -> float:
    total = 0.0
    for c in m.get("clobRewards") or []:
        try:
            if date.fromisoformat(c["startDate"]) <= today <= date.fromisoformat(c["endDate"]):
                total += float(c.get("rewardsDailyRate") or 0)
        except (KeyError, ValueError, TypeError):
            continue
    return total


def main(max_pages: int = 450) -> None:
    now = datetime.now(UTC)
    today = now.date()
    rows = []
    with httpx.Client(timeout=60) as http:
        for page in range(max_pages):
            params = {"closed": "false", "limit": 100, "offset": page * 100,
                      "order": "volume24hr", "ascending": "false"}
            r = http.get(URL, params=params)
            if r.status_code == 422:  # gamma caps offset (~2100): keep the top-volume slice
                print(f"offset cap hit at {page * 100}; sample = top markets by 24h volume")
                break
            r.raise_for_status()
            batch = r.json()
            for m in batch:
                ev = (m.get("events") or [{}])[0]
                fs = m.get("feeSchedule") or {}
                rows.append(
                    {
                        "id": m.get("id"),
                        "cid": m.get("conditionId"),
                        "q": (m.get("question") or "")[:100],
                        "event_id": ev.get("id"),
                        "event_title": (ev.get("title") or "")[:80],
                        "neg_risk": bool(m.get("negRisk")),
                        "holding": bool(m.get("holdingRewardsEnabled")),
                        "delay": m.get("secondsDelay") or 0,
                        "fees": bool(m.get("feesEnabled")),
                        "fee_rate": fs.get("rate"),
                        "rebate_rate": fs.get("rebateRate"),
                        "rfq": bool(m.get("rfqEnabled")),
                        "combo": m.get("comboStatus"),
                        "rate": pool_rate(m, today),
                        "min_size": m.get("rewardsMinSize"),
                        "max_spread": m.get("rewardsMaxSpread"),
                        "bid": m.get("bestBid"),
                        "ask": m.get("bestAsk"),
                        "prices": m.get("outcomePrices"),
                        "vol24": m.get("volume24hr"),
                        "created": m.get("createdAt"),
                        "end": m.get("endDate"),
                        "tokens": m.get("clobTokenIds"),
                        "accepting": m.get("acceptingOrders"),
                    }
                )
            if len(batch) < 100:
                break
            time.sleep(0.25)
    OUT.mkdir(exist_ok=True)
    path = OUT / f"gamma_flags_{now.strftime('%Y%m%dT%H%MZ')}.json"
    path.write_text(json.dumps(rows))
    print(f"{len(rows)} open markets -> {path}")

    def summary(name, sel):
        sub = [r for r in rows if sel(r)]
        paying = [r for r in sub if r["rate"] > 0]
        print(
            f"{name:28} {len(sub):>6} markets, {len(paying):>5} with a pool "
            f"(${sum(r['rate'] for r in paying):>9,.0f}/day)"
        )
        return sub

    summary("all open", lambda r: True)
    summary("accepting orders", lambda r: r["accepting"])
    hold = summary("holding rewards", lambda r: r["holding"])
    summary("taker delay > 0", lambda r: r["delay"] > 0)
    summary("fees enabled (rate>0)", lambda r: (r["fee_rate"] or 0) > 0)
    summary("rfq enabled", lambda r: r["rfq"])
    summary("neg risk", lambda r: r["neg_risk"])
    print("delay values:", Counter(r["delay"] for r in rows).most_common(6))
    print("combo status:", Counter(r["combo"] for r in rows).most_common(6))
    print("holding-reward examples:")
    for r in sorted(hold, key=lambda r: -float(r["vol24"] or 0))[:12]:
        print(f"   pool ${r['rate']:>6.0f}/d prices {r['prices']} end {str(r['end'])[:10]} {r['q']}")
    # Neg-risk events: how many outcomes per event carry their own pool.
    ev = defaultdict(list)
    for r in rows:
        if r["neg_risk"] and r["event_id"]:
            ev[r["event_id"]].append(r)
    multi = [(k, v) for k, v in ev.items() if sum(1 for x in v if x["rate"] > 0) >= 2]
    print(f"neg-risk events: {len(ev)}; with >=2 paying outcomes: {len(multi)}")
    multi.sort(key=lambda kv: -sum(x["rate"] for x in kv[1]))
    for k, v in multi[:10]:
        paying = [x for x in v if x["rate"] > 0]
        print(
            f"   event {k}: {len(v)} outcomes, {len(paying)} paying ${sum(x['rate'] for x in paying):,.0f}/d  {v[0]['event_title']}"
        )


if __name__ == "__main__":
    main()
