"""Per-market net $/day by band_fraction, and creation timing of new reward pools.

    python research/band_net.py [research/data/inventory_variants_strict.json]

Net = replayed trading P&L (research/data/inventory_variants.json) + the selector's live
reward estimate at band 0.6 (research/data/stability.json, median over snapshots) scaled
by the replayed reward ratio of each band vs 0.6 (linear when our share is small).
"""

import json
import sys
import statistics
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

inv = json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else "research/data/inventory_variants.json").read_text())
stab = json.loads(Path("research/data/stability.json").read_text())
st = stab["markets"]
bands = ["band_7", "base", "band_5", "band_4", "band_3"]
tot = {b: 0.0 for b in bands}
best_tot = 0.0
n = 0
print(f"{'est@.6':>7} " + " ".join(f"{b:>7}" for b in bands) + "  market")
for r in inv:
    m = st.get(r["cid"])
    if not m:
        continue
    e = [x for x in m["est"] if x is not None]
    est = statistics.median(e) if e else 0.0
    base_rw = r["base"]["reward_units"] or 1e-9
    nets = {b: est * r[b]["reward_units"] / base_rw + r[b]["trading_per_day"] for b in bands}
    for b in bands:
        tot[b] += nets[b]
    best_tot += max(nets.values())
    n += 1
    print(f"{est:7.2f} " + " ".join(f"{nets[b]:+7.2f}" for b in bands) + f"  {r['q'][:55]}")
print(f"\n{n} markets; total net $/day: " + ", ".join(f"{b} {tot[b]:+.2f}" for b in bands)
      + f", per-market best {best_tot:+.2f}")

now = datetime.now(UTC)
wd, hr = Counter(), Counter()
k = 0
for r in stab["all"]:
    if not r.get("created"):
        continue
    t = datetime.fromisoformat(r["created"].replace("Z", "+00:00"))
    if now - t < timedelta(days=7):
        k += 1
        wd[t.strftime("%a")] += 1
        hr[t.hour] += 1
print(f"\nall reward markets created in the last 7 days: {k}; weekday {dict(wd.most_common())}")
print(f"  hour UTC (top 8): {hr.most_common(8)}")
