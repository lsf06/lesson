"""Remove the PCPROBE rows created by the endpoint probe."""
import os
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.abspath(os.path.join(HERE, "..", "..", "week3_key_feedback", "server", "sensor_data.db"))

con = sqlite3.connect(DB)
con.execute("DELETE FROM trigger_events WHERE event_id LIKE 'PCPROBE%'")
con.commit()
total = con.execute("SELECT COUNT(*) FROM trigger_events").fetchone()[0]
con.close()

msg = "deleted PCPROBE rows; trigger_events rows now: %d" % total
with open(os.path.join(HERE, "probe_cleanup.txt"), "w", encoding="utf-8") as fh:
    fh.write(msg + "\n")
print(msg)