"""Rewards and fill P&L by market category, across all paper runs (each run counted once)."""
import sqlite3, glob, re, collections
CATS = [
    ("central bank / rates", r"bank of|central bank|rate|ecb|fed |snb|rba|rbnz|selic|monetary"),
    ("macro data (CPI, GDP, PMI, jobs)", r"cpi|gdp|pmi|inflation|payroll|unemployment|sentiment|ppi|retail sales|comp sales|comparable sales"),
    ("company / AI rankings", r"largest company|second-largest|best ai|ai lab|ai model|text-to|image-to|top .* ai|#1 .* ai|chinese ai"),
    ("charts / media (#1 song, app, Steam, Netflix)", r"#1|#2|song|billboard|spotify|steam|netflix|app store|top seller|box office"),
    ("awards / entertainment", r"oscar|academy|best .* film|best rap|grammy|halftime|best sound|film editing|animated"),
    ("politics / people", r"trump|government|election|minister|president|coalition|knesset|senate|governor|approval"),
    ("crypto / tokens", r"token|metamask|bitcoin|ethereum|crypto|airdrop"),
    ("housing / prices", r"home value|house price|gas hit|gas price"),
    ("geopolitics / conflict", r"iran|israel|ceasefire|houthi|putin|russia|ukraine|ben gurion|china|taiwan"),
]
def cat(q):
    ql = q.lower()
    for name, rx in CATS:
        if re.search(rx, ql): return name
    return "other"
runs = sorted(set(glob.glob("data/*/paper-journal.sqlite") + glob.glob("data/*/*/paper-journal.sqlite")))
skip = {"data/n/paper-journal.sqlite", "data/p/paper-journal.sqlite", "data/2h"}  # duplicates of parallel arms are fine to keep; all arms are separate accounts
stats = collections.defaultdict(lambda: [0.0, 0.0, 0, 0.0])  # quoting hours, rewards, fills, fill pnl
for path in runs:
    if path.startswith("data/2h"): continue  # running now
    try:
        c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        q = dict(c.execute("select condition_id, question from markets"))
        for (cid,) in c.execute("select distinct condition_id from snapshots").fetchall():
            rows = c.execute("select ts, est_daily, bid, ask from snapshots where condition_id=? order by ts", (cid,)).fetchall()
            s = stats[cat(q.get(cid, ""))]
            for (t, est, bid, ask), (nxt, *_) in zip(rows, rows[1:]):
                if bid is not None or ask is not None:
                    dt = min(nxt - t, 30.0); s[0] += dt / 3600; s[1] += (est or 0) * dt / 86400
        for ts, cid, outcome, side, price, size in c.execute("select ts, condition_id, outcome, side, price, size from fills").fetchall():
            later = c.execute("select mid from snapshots where condition_id=? and ts >= ? order by ts limit 1", (cid, ts + 600)).fetchone() or c.execute("select mid from snapshots where condition_id=? order by ts desc limit 1", (cid,)).fetchone()
            if not later or later[0] is None: continue
            v = later[0] if outcome == "YES" else 1 - later[0]
            s = stats[cat(q.get(cid, ""))]; s[2] += 1; s[3] += (v - price) * size if side == "BUY" else (price - v) * size
    except sqlite3.Error:
        continue
print(f"{len(runs)} journals (all paper arms, overlapping arms each counted)\n")
print(f"{'category':42} {'mkt-hours':>9} {'rewards':>8} {'$/mkt-h':>8} {'fills':>5} {'fill P&L':>9} {'P&L/fill':>9} {'net $/mkt-h':>11}")
for name, (h, rew, n, pnl) in sorted(stats.items(), key=lambda x: -(x[1][1] + x[1][3]) / max(x[1][0], 0.1)):
    print(f"{name:42} {h:9.1f} {rew:8.2f} {rew / max(h, .01):8.3f} {n:5} {pnl:+9.2f} {pnl / max(n, 1):+9.2f} {(rew + pnl) / max(h, .01):+11.3f}")
