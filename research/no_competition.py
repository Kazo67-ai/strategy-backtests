"""Pull the server's own "no competition" reward-market list (public, no auth).

``GET clob.polymarket.com/rewards/user/markets?no_competition=true`` is the endpoint
behind polymarket.com/rewards. Without auth it answers for the zero address, so the
earnings fields are zero, but the ``no_competition`` filter and ``market_competitiveness``
are global. This is the cheapest way to find pools nobody is scoring in right now.

    python research/no_competition.py            -> research/data/nocomp_<utc>.json + summary
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path

import httpx

OUT = Path(__file__).parent / "data"
URL = "https://clob.polymarket.com/rewards/user/markets"


def fetch_all(params: dict) -> list[dict]:
    rows, cursor = [], None
    while True:
        q = dict(params, page_size=500)
        if cursor:
            q["next_cursor"] = cursor
        resp = httpx.get(URL, params=q, timeout=60)
        resp.raise_for_status()
        page = resp.json()
        rows += page.get("data") or []
        cursor = page.get("next_cursor")
        if not cursor or cursor == "LTE=":
            return rows
        time.sleep(0.4)


def active_rate(row: dict, today: date) -> float:
    total = 0.0
    for c in row.get("rewards_config") or []:
        if date.fromisoformat(c["start_date"]) <= today <= date.fromisoformat(c["end_date"]):
            total += float(c["rate_per_day"])
    return total


def main() -> None:
    now = datetime.now(UTC)
    today = now.date()
    OUT.mkdir(exist_ok=True)
    t0 = time.time()
    rows = fetch_all({"no_competition": "true"})
    print(f"{len(rows)} no-competition markets in {time.time() - t0:.0f}s")
    path = OUT / f"nocomp_{now.strftime('%Y%m%dT%H%MZ')}.json"
    path.write_text(json.dumps(rows))
    paying = []
    for r in rows:
        rate = active_rate(r, today)
        if rate <= 0:
            continue
        yes = next((t for t in r["tokens"] if t["outcome"].lower() == "yes"), r["tokens"][0])
        p = float(yes["price"])
        starts = [c["start_date"] for c in r["rewards_config"]]
        paying.append(
            {
                "rate": rate,
                "p": p,
                "min_size": float(r["rewards_min_size"]),
                "max_spread": float(r["rewards_max_spread"]),
                "spread": float(r.get("spread") or 0),
                "start": min(starts),
                "q": r["question"][:80],
                "cid": r["condition_id"],
                "vol": float(r.get("volume_24hr") or 0),
                "asset": r["rewards_config"][0]["asset_address"],
            }
        )
    print(f"{len(paying)} with an active pool; total ${sum(x['rate'] for x in paying):,.0f}/day")
    inside = [x for x in paying if 0.10 <= x["p"] <= 0.90]
    print(
        f"  mid in [0.10,0.90]: {len(inside)} (${sum(x['rate'] for x in inside):,.0f}/day); "
        f"outside: {len(paying) - len(inside)} (${sum(x['rate'] for x in paying if x not in inside):,.0f}/day)"
    )
    by_start = Counter(x["start"] for x in paying)
    print("  by pool start date:", sorted(by_start.items())[-10:])
    print("  min sizes:", Counter(x["min_size"] for x in paying).most_common(8))
    print("  rate median", statistics.median([x["rate"] for x in paying]) if paying else 0)
    print("  reward asset:", Counter(x["asset"] for x in paying).most_common(3))
    # Cheapest to cover at min size: two buys inside the band ~ min_size * (1 - spread)
    # if mid in range; outside the range one leg is the expensive side.
    for x in sorted(paying, key=lambda x: -x["rate"])[:40]:
        print(
            f"  ${x['rate']:>7.1f}/d p={x['p']:.3f} min={x['min_size']:>5.0f} v={x['max_spread']}c "
            f"book-spread={x['spread']:.3f} start={x['start']} vol24={x['vol']:>9.0f} {x['q']}"
        )


if __name__ == "__main__":
    sys.exit(main())
