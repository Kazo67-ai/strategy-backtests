"""Would a per-position stop have helped? For each fill in the long tests, follow the position's mark for 2 h:
when it first loses STOP dollars, exit at the others' touch (taker) and compare with holding."""
import sqlite3, sys, glob
STOPS = [1.5, 2.0, 3.0]
runs = sorted(glob.glob("data/6h2/*/paper-journal.sqlite") + glob.glob("data/10h/*/paper-journal.sqlite") + glob.glob("data/[a-z]/paper-journal.sqlite"))
res = {s: [0, 0.0, 0.0, 0, 0] for s in STOPS}  # triggered, pnl with stop, pnl holding, helped, hurt
n = 0
for path in runs:
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        fills = c.execute("select ts, condition_id, outcome, side, price, size from fills where side='BUY'").fetchall()
    except sqlite3.Error:
        continue
    for ts, cid, outcome, side, price, size in fills:
        snaps = c.execute("select ts, mid, best_bid, best_ask from snapshots where condition_id=? and ts > ? and ts < ? order by ts",
                          (cid, ts, ts + 7200)).fetchall()
        if len(snaps) < 10:
            continue
        n += 1
        def value(mid): return mid if outcome == "YES" else 1 - mid
        def exit_px(bb, ba, mid):  # selling our tokens to the others' best bid (YES) / 1 - best ask (NO)
            if outcome == "YES": return bb if bb is not None else mid - 0.05
            return 1 - ba if ba is not None else 1 - mid - 0.05
        hold = (value(snaps[-1][1]) - price) * size
        for s in STOPS:
            hit = next(((t, m, bb, ba) for t, m, bb, ba in snaps if (value(m) - price) * size <= -s), None)
            r = res[s]
            if hit:
                r[0] += 1
                stop_pnl = (exit_px(hit[2], hit[3], hit[1]) - price) * size
                r[1] += stop_pnl; r[2] += hold
                r[3] += stop_pnl > hold; r[4] += stop_pnl < hold
print(f"{n} buy fills followed for up to 2 h across {len(runs)} runs")
for s, (k, sp, hp, helped, hurt) in res.items():
    print(f"stop at -${s}: triggered {k}, P&L with stop {sp:+.2f} vs holding {hp:+.2f} (difference {sp - hp:+.2f}); helped {helped}, hurt {hurt}")
