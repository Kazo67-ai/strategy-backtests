"""What if these keywords had been excluded? Rewards and fill P&L of the markets they match, across all runs."""
import sqlite3, glob, collections, sys
KEYWORDS = {
    "charts": ["#1 ", "#2 ", " song", "billboard", "spotify", "steam ", "app store", "netflix", "top seller", "box office", "monthly listeners"],
    "rankings": ["ai lab", "best ai", "ai model", "largest company", "chinese ai", "-to-video", "-to-image", "text-to-"],
    "conflict": ["ceasefire", "houthi", "putin", "israel x iran", "ben gurion", "airlines suspend", "strike on", "invade", "capture"],
}
runs = sorted(set(glob.glob("data/*/paper-journal.sqlite") + glob.glob("data/*/*/paper-journal.sqlite")))
for group, words in KEYWORDS.items():
    rew = pnl = hours = 0.0; fills = 0; names = collections.Counter()
    for path in runs:
        if path.startswith("data/2h"): continue
        try:
            c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            q = dict(c.execute("select condition_id, question from markets"))
        except sqlite3.Error:
            continue
        hit = {cid for cid, qq in q.items() if any(w in qq.lower() for w in words)}
        for cid in hit:
            names[q[cid][:50]] += 1
            rows = c.execute("select ts, est_daily, bid, ask from snapshots where condition_id=? order by ts", (cid,)).fetchall()
            for (t, est, bid, ask), (nxt, *_) in zip(rows, rows[1:]):
                if bid is not None or ask is not None:
                    dt = min(nxt - t, 30.0); hours += dt / 3600; rew += (est or 0) * dt / 86400
            for ts, outcome, side, price, size in c.execute("select ts, outcome, side, price, size from fills where condition_id=?", (cid,)).fetchall():
                later = c.execute("select mid from snapshots where condition_id=? and ts >= ? order by ts limit 1", (cid, ts + 600)).fetchone() or c.execute("select mid from snapshots where condition_id=? order by ts desc limit 1", (cid,)).fetchone()
                v = later[0] if outcome == "YES" else 1 - later[0]
                fills += 1; pnl += (v - price) * size if side == "BUY" else (price - v) * size
    print(f"{group:9}: {len(names):3} distinct markets, {hours:5.1f} market-hours, rewards ${rew:6.2f}, {fills} fills worth {pnl:+.2f} -> excluding saves {-(rew + pnl):+.2f}")
    print("           e.g.", "; ".join(n for n, _ in names.most_common(6)))
