"""Week3 evidence: inspect trigger_events in the week3 server DB.

Writes a UTF-8 report next to this script (trigger_events_check.txt).
"""
import os
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.abspath(os.path.join(HERE, "..", "..", "week3_key_feedback", "server", "sensor_data.db"))
OUT = os.path.join(HERE, "trigger_events_check.txt")

lines = []


def say(text=""):
    lines.append(str(text))


say("db: %s" % DB)

con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
cur = con.cursor()

cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
say("tables: %s" % [r[0] for r in cur.fetchall()])

cur.execute("PRAGMA table_info(trigger_events)")
cols = [r[1] for r in cur.fetchall()]
say("trigger_events columns: %s" % cols)

cur.execute("SELECT status, COUNT(*) FROM trigger_events GROUP BY 1")
say("status counts: %s" % [(r[0], r[1]) for r in cur.fetchall()])

cur.execute("SELECT * FROM trigger_events ORDER BY rowid DESC LIMIT 8")
rows = cur.fetchall()
say("")
say("last %d rows:" % len(rows))
for r in rows:
    parts = []
    for c in cols:
        parts.append("%s=%s" % (c, r[c]))
    say("  " + "  ".join(parts))

cur.execute(
    "SELECT COUNT(*) FROM trigger_events WHERE status='CANCELLED' AND cancelled_at IS NOT NULL"
)
say("")
say("CANCELLED with cancelled_at: %s" % cur.fetchone()[0])

con.close()

report = "\n".join(lines)
with open(OUT, "w", encoding="utf-8") as fh:
    fh.write(report + "\n")
print(report)