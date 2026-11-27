"""Week14 evidence: check retransmit rows in the Flask SQLite DB.

Writes a UTF-8 report next to this script (db_check.txt) and prints it.

Note: sensor rows live in the `accelerometer` table (not `sensor_data`).
"""
import os
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.abspath(os.path.join(
    HERE, "..", "..", "week13_14_15_edge_inference", "server", "sensor_data.db"))
OUT = os.path.join(HERE, "db_check.txt")

lines = []


def say(text=""):
    lines.append(str(text))


def _fmt(epoch):
    """Human-readable local time for an epoch-seconds value."""
    try:
        import datetime
        return datetime.datetime.fromtimestamp(int(epoch)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return "-"


say("db: %s" % DB)

con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
cur = con.cursor()

cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
say("tables: %s" % [r[0] for r in cur.fetchall()])

TABLE = "accelerometer"
cur.execute("PRAGMA table_info(%s)" % TABLE)
cols = [r[1] for r in cur.fetchall()]
say("%s columns: %s" % (TABLE, cols))

if "delivery_status" in cols:
    cur.execute("SELECT delivery_status, COUNT(*) FROM %s GROUP BY 1" % TABLE)
    say("delivery_status counts: %s" % [(r[0], r[1]) for r in cur.fetchall()])

if "retransmit_ts" in cols and "delivery_status" in cols:
    ts_col = "original_ts" if "original_ts" in cols else cols[1]
    cur.execute(
        """
        SELECT *, (retransmit_ts - {ts}) AS delay_s
        FROM {tbl}
        WHERE delivery_status = 'recovered'
        ORDER BY id
        """.format(ts=ts_col, tbl=TABLE)
    )
    rows = cur.fetchall()
    say("")
    say("recovered rows: %d  (delay = retransmit_ts - %s, in seconds)" % (len(rows), ts_col))
    delays = [r["delay_s"] for r in rows if r["delay_s"] is not None]
    if delays:
        say("delay range: min=%ss max=%ss" % (min(delays), max(delays)))
        say("rows with delay > 30s (the 'recovered' rule in app.py:359-363): %d"
            % len([d for d in delays if d > 30]))
    say("")
    for r in rows:
        say("id=%-4s device=%-20s original_ts=%s (%s)  retransmit_ts=%s (%s)  delay=%ss  status=%s origin=%s"
            % (r["id"], r["device_id"], r[ts_col], _fmt(r[ts_col]),
               r["retransmit_ts"], _fmt(r["retransmit_ts"]), r["delay_s"],
               r["delivery_status"],
               r["data_origin"] if "data_origin" in cols else "-"))

    cur.execute("SELECT COUNT(*) FROM %s WHERE delivery_status = 'live'" % TABLE)
    say("")
    say("live rows total: %s" % cur.fetchone()[0])

con.close()

report = "\n".join(lines)
with open(OUT, "w", encoding="utf-8") as fh:
    fh.write(report + "\n")
print(report)