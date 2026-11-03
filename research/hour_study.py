"""Rewards and fill P&L by UTC hour of day, across all paper runs."""
import sqlite3, glob, collections, time
stats = collections.defaultdict(lambda: [0.0, 0.0, 0, 0.0])
for path in sorted(set(glob.glob("data/*/paper-journal.sqlite") + glob.glob("data/*/*/paper-journal.sqlite"))):
    if path.startswith("data/2h"): continue
    try:
        c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        for (cid,) in c.execute("select distinct condition_id from snapshots").fetchall():
            rows = c.execute("select ts, est_daily, bid, ask from snapshots where condition_id=? order by ts", (cid,)).fetchall()
            for (t, est, bid, ask), (nxt, *_) in zip(rows, rows[1:]):
                if bid is not None or ask is not None:
                    dt = min(nxt - t, 30.0); s = stats[time.gmtime(t).tm_hour]; s[0] += dt / 3600; s[1] += (est or 0) * dt / 86400
        for ts, cid, outcome, side, price, size in c.execute("select ts, condition_id, outcome, side, price, size from fills").fetchall():
            later = c.execute("select mid from snapshots where condition_id=? and ts >= ? order by ts limit 1", (cid, ts + 600)).fetchone() or c.execute("select mid from snapshots where condition_id=? order by ts desc limit 1", (cid,)).fetchone()
            if not later or later[0] is None: continue
            v = later[0] if outcome == "YES" else 1 - later[0]
            s = stats[time.gmtime(ts).tm_hour]; s[2] += 1; s[3] += (v - price) * size if side == "BUY" else (price - v) * size
    except sqlite3.Error:
        continue
print(f"{'UTC hours':10} {'mkt-hours':>9} {'rewards/mkt-h':>13} {'fills/mkt-h':>11} {'fill P&L/mkt-h':>14} {'net/mkt-h':>10}")
for block in range(0, 24, 3):
    h = rew = n = pnl = 0.0
    for hr in range(block, block + 3):
        a = stats[hr]; h += a[0]; rew += a[1]; n += a[2]; pnl += a[3]
    if h:
        print(f"{block:02d}-{block + 3:02d}      {h:9.1f} {rew / h:13.3f} {n / h:11.2f} {pnl / h:+14.3f} {(rew + pnl) / h:+10.3f}")
