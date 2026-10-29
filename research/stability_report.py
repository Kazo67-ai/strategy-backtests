"""Summarise research/data/stability.json (from estimate_stability.py).

    python research/stability_report.py

For markets the selector would price: snapshot-to-snapshot change of the reward
estimate, and churn of the top-4 set (by estimate, eligible only) when choosing on
the raw latest snapshot vs the median of the last 3 snapshots, and with a 30%
hysteresis (keep a held market unless a newcomer beats it by 30%).
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path


def top(est: dict[str, float], k: int = 4) -> list[str]:
    return [c for c, _ in sorted(est.items(), key=lambda x: -x[1])[:k]]


def main() -> None:
    d = json.loads(Path("research/data/stability.json").read_text())
    mk = d["markets"]
    n = len(d["times"])
    print(f"{len(mk)} markets x {n} snapshots, {d['times'][0]} .. {d['times'][-1]}")
    rel = []
    big = []
    for m in mk.values():
        e = [x for x in m["est"] if x is not None]
        if len(e) < 2 or max(e) < 0.25:
            continue
        for a, b in zip(e, e[1:]):
            if a > 0:
                rel.append(abs(b - a) / a)
        big.append((max(e) / max(min(e), 1e-9), max(e), min(e), m["q"]))
    rel.sort()
    print(f"pairs with est >= $0.25: {len(rel)}; |change| median {statistics.median(rel):.0%}, "
          f"p75 {rel[int(len(rel) * .75)]:.0%}, p90 {rel[int(len(rel) * .9)]:.0%}, "
          f">50%: {sum(r > .5 for r in rel) / len(rel):.0%}")
    big.sort(reverse=True)
    print("largest max/min swings:")
    for ratio, hi, lo, q in big[:8]:
        print(f"  x{ratio:6.1f}  {lo:6.2f} -> {hi:6.2f}  {q[:70]}")

    def est_at(i: int, mode: str) -> dict[str, float]:
        out = {}
        for cid, m in mk.items():
            if not m["ok"][i]:
                continue
            if mode == "raw":
                v = m["est"][i]
            else:
                w = [x for x in m["est"][max(0, i - 2): i + 1] if x is not None]
                v = statistics.median(w) if w else None
            if v is not None and v >= 0.25:
                out[cid] = v
        return out

    for mode in ("raw", "median3"):
        held: list[str] = []
        switches = 0
        hyst_held: list[str] = []
        hyst_sw = 0
        start = 0 if mode == "raw" else 2
        for i in range(start, n):
            est = est_at(i, mode)
            new = top(est)
            if held:
                switches += len(set(new) - set(held))
            held = new
            # hysteresis: replace a held market only if a newcomer beats it by 30%
            cur = [c for c in hyst_held if c in est]
            for c in top(est, 8):
                if c in cur:
                    continue
                if len(cur) < 4:
                    cur.append(c)
                    continue
                worst = min(cur, key=lambda x: est[x])
                if est[c] > 1.3 * est[worst]:
                    cur.remove(worst)
                    cur.append(c)
                    if hyst_held:
                        hyst_sw += 1
            hyst_held = cur
        steps = n - start - 1
        print(f"{mode:8s}: top-4 replacements per rescan {switches / max(steps, 1):.2f} "
              f"(hysteresis 30%: {hyst_sw / max(steps, 1):.2f}); final est sum "
              f"{sum(est_at(n - 1, mode).get(c, 0) for c in held):.2f}")


if __name__ == "__main__":
    main()
