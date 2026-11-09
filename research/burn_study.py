"""Is leaving a market after a fill worth it? In runs that stayed (no burn), after each fill in a market:
rewards earned there afterwards vs the 10-min P&L of the later fills there, over windows of 2 h and 24 h."""
import sqlite3, glob
runs = ["data/6h/plain", "data/6h2/plain", "data/6h2/liquid", "data/10h/plain", "data/10h/plain3", "data/10h/plain4", "data/t", "data/6h/liquid"]
for window in (900, 1800, 3600):
    tot_rew = tot_pnl = 0.0; n = later_fills = 0
    for run in runs:
        try:
            c = sqlite3.connect(f"file:{run}/paper-journal.sqlite?mode=ro", uri=True)
            fills = c.execute("select ts, condition_id from fills order by ts").fetchall()
        except sqlite3.Error:
            continue
        seen = {}
        for ts, cid in fills:
            if cid in seen and ts - seen[cid] < window:
                continue  # only the first fill opens a "would have burned" window
            seen[cid] = ts
            n += 1
            rows = c.execute("select ts, est_daily, bid, ask from snapshots where condition_id=? and ts > ? and ts < ? order by ts", (cid, ts, ts + window)).fetchall()
            for (t, est, bid, ask), (nxt, *_) in zip(rows, rows[1:]):
                if bid is not None or ask is not None:
                    tot_rew += (est or 0) * min(nxt - t, 30) / 86400
            for fts, outcome, side, price, size in c.execute("select ts, outcome, side, price, size from fills where condition_id=? and ts > ? + 5 and ts < ?", (cid, ts, ts + window)):
                later = c.execute("select mid from snapshots where condition_id=? and ts >= ? order by ts limit 1", (cid, fts + 600)).fetchone() or c.execute("select mid from snapshots where condition_id=? order by ts desc limit 1", (cid,)).fetchone()
                v = later[0] if outcome == "YES" else 1 - later[0]
                tot_pnl += (v - price) * size if side == "BUY" else (price - v) * size
                later_fills += 1
    print(f"window {window // 60} min after a first fill ({n} cases): rewards earned there afterwards ${tot_rew:.2f}, "
          f"{later_fills} later fills worth {tot_pnl:+.2f} after 10 min -> staying was worth {tot_rew + tot_pnl:+.2f}")
