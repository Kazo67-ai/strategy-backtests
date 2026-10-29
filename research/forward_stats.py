"""Uptime, fills and pulls of a paper forward test, from its journal.

python research/forward_stats.py research/logs/paper-forward.sqlite
"""

import sqlite3
import sys

for path in sys.argv[1:]:
    db = sqlite3.connect(path)
    steps, first, last = db.execute("SELECT COUNT(*), MIN(ts), MAX(ts) FROM equity").fetchone()
    print(f"{path}: {steps} passes over {(last - first) / 60:.1f} min")
    for cid, question in db.execute("SELECT condition_id, question FROM markets"):
        quoted = db.execute("SELECT COUNT(*) FROM snapshots WHERE condition_id = ?", (cid,)).fetchone()[0]
        fills = db.execute(
            "SELECT COUNT(*), COALESCE(SUM(size), 0) FROM fills WHERE condition_id = ?", (cid,)
        ).fetchone()
        events = dict(
            db.execute(
                "SELECT kind, COUNT(*) FROM events WHERE condition_id = ? GROUP BY kind", (cid,)
            ).fetchall()
        )
        print(
            f"  quoted {quoted}/{steps} passes ({quoted / max(steps, 1):.0%}), fills {fills[0]} ({fills[1]:.0f} shares), "
            f"events {events} | {question[:60]}"
        )
