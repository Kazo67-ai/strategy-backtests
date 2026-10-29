"""How much do the selector's reward estimates swing between scans, and does smoothing help?

    python research/estimate_stability.py --snapshots 6 --gap 45

Lists reward markets once (selector prefilter, config.toml), then prices the same
150-market shortlist from fresh books every --gap seconds (one batched book request per
snapshot). Writes research/data/stability.json with every market's estimate per
snapshot plus the full prefiltered list (question, pool, created time) for the
recurring-series check. Read-only.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from polymarket import AsyncPublicClient  # noqa: E402

from pmm.config import load_settings  # noqa: E402
from pmm.exchange import fetch_books  # noqa: E402
from pmm.selector import evaluate, market_from_reward, prefilter  # noqa: E402


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshots", type=int, default=6)
    ap.add_argument("--gap", type=float, default=45.0)
    args = ap.parse_args()
    settings = load_settings(Path("config.toml"))
    sel = settings.selection
    deployable = Decimal("110") * Decimal(str(1 - settings.capital.reserve_fraction))
    now = datetime.now(UTC)
    out: dict = {"markets": {}, "all": [], "times": []}
    async with AsyncPublicClient() as client:
        pre = []
        known = set()
        seen = 0
        async for rm in client.list_reward_markets(
            order_by="rate_per_day", sort_direction="DESC", page_size=500
        ).iter_items():
            seen += 1
            if seen > sel.scan_limit:
                break
            if str(rm.condition_id) in known:
                continue
            known.add(str(rm.condition_id))
            m = market_from_reward(rm, now)
            if m is None:
                continue
            yes = next((t.price for t in rm.tokens if str(t.asset_id) == m.yes_asset), None)
            reasons = prefilter(m, yes, settings, now)
            raw = rm.model_dump(mode="json") if hasattr(rm, "model_dump") else {}
            out["all"].append(
                {
                    "cid": m.condition_id,
                    "q": m.question,
                    "pool": float(m.daily_rate),
                    "min": float(m.reward_min_size),
                    "reasons": reasons,
                    "event": raw.get("event_slug") or raw.get("market_slug"),
                    "created": raw.get("created_at") or raw.get("start_date"),
                }
            )
            pre.append((m, reasons))
        passing = [m for m, r in pre if not r]
        passing.sort(key=lambda m: m.daily_rate / max(m.reward_min_size, Decimal(1)), reverse=True)
        shortlist = passing[: sel.book_limit]
        for k in range(args.snapshots):
            t0 = time.time()
            books = await fetch_books(client, [m.yes_asset for m in shortlist])
            out["times"].append(datetime.now(UTC).isoformat())
            for m in shortlist:
                b = books.get(m.yes_asset)
                rec = out["markets"].setdefault(
                    m.condition_id, {"q": m.question, "pool": float(m.daily_rate), "est": [], "mid": [], "ok": []}
                )
                if b is None:
                    rec["est"].append(None)
                    rec["mid"].append(None)
                    rec["ok"].append(False)
                    continue
                c = evaluate(m, b, settings, deployable)
                rec["est"].append(c.expected_daily)
                rec["mid"].append(float(c.mid) if c.mid is not None else None)
                rec["ok"].append(c.eligible)
            print(f"snapshot {k + 1}/{args.snapshots} done", flush=True)
            if k + 1 < args.snapshots:
                await asyncio.sleep(max(0.0, args.gap - (time.time() - t0)))
    Path("research/data").mkdir(parents=True, exist_ok=True)
    Path("research/data/stability.json").write_text(json.dumps(out))
    print("wrote research/data/stability.json")


if __name__ == "__main__":
    asyncio.run(main())
