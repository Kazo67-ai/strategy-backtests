"""Recurring (weekly/daily/monthly) reward markets: how many, how big, when created, how contested.

    python research/series_check.py     # reads research/data/stability.json

A market counts as recurring when its question or event slug names a period
(week/weekly/daily/monthly, or a "Mon D - Mon D" / "Mon D-D" date range). Reports pool
sizes, creation weekday/hour (UTC) and, for those priced in the stability snapshots,
the median estimated reward vs non-recurring markets.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter
from datetime import datetime
from pathlib import Path

MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
PAT = re.compile(
    rf"\b(week|weekly|daily|monthly)\b|{MON}\.? \d{{1,2}}\s*[-–]\s*({MON}\.? )?\d{{1,2}}\b|{MON}-\d{{1,2}}-{MON}-\d{{1,2}}",
    re.I,
)


def main() -> None:
    data = json.loads(Path("research/data/stability.json").read_text())
    rows = data["all"]
    rec = [r for r in rows if PAT.search(r["q"]) or PAT.search(r.get("event") or "")]
    print(f"{len(rows)} reward markets listed; {len(rec)} look recurring ({len(rec) / len(rows):.0%})")
    for label, group in (("recurring", rec), ("all", rows)):
        pools = [r["pool"] for r in group]
        ok = [r for r in group if not r["reasons"]]
        print(f"  {label:9s}: pool median {statistics.median(pools):6.1f}  sum {sum(pools):8.0f}  "
              f"pass prefilter {len(ok)} ({len(ok) / len(group):.0%})")
    reasons = Counter(x.split(" ")[0] for r in rec for x in r["reasons"])
    print("  recurring prefilter rejects:", reasons.most_common(6))
    # creation timing
    wd, hr = Counter(), Counter()
    for r in rec:
        if r.get("created"):
            t = datetime.fromisoformat(r["created"].replace("Z", "+00:00"))
            wd[t.strftime("%a")] += 1
            hr[t.hour] += 1
    print("  created weekday:", dict(wd.most_common()))
    print("  created hour UTC (top 8):", hr.most_common(8))
    # stems: same event slug minus dates/numbers -> series size
    stems = Counter(re.sub(r"(-\d+)+|-(" + MON + r")\b", "", r.get("event") or "") for r in rec)
    print("  biggest stems:", stems.most_common(10))
    # estimated reward for priced ones
    priced = data["markets"]
    rec_ids = {r["cid"] for r in rec}

    def med(ids_in: bool) -> tuple[int, float, float]:
        ests = [
            statistics.median([e for e in m["est"] if e is not None] or [0])
            for cid, m in priced.items()
            if (cid in rec_ids) == ids_in
        ]
        if not ests:
            return 0, 0.0, 0.0
        return len(ests), statistics.median(ests), sum(1 for e in ests if e >= 1) / len(ests)

    for flag, name in ((True, "recurring"), (False, "other")):
        n, m, f = med(flag)
        print(f"  priced {name:9s}: n={n:3d}  median est ${m:5.2f}/day  share >= $1/day {f:.0%}")
    for cid, m in priced.items():
        if cid in rec_ids:
            e = [x for x in m["est"] if x is not None]
            print(f"    {statistics.median(e or [0]):6.2f}  pool {m['pool']:6.1f}  {m['q'][:70]}")


if __name__ == "__main__":
    main()
