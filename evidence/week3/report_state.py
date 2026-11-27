"""One-shot state report for the Week3 key/cancel test.

Prints, in one place:
  * latest trigger_events rows (DB = ground truth)
  * trigger/cancel lines from the Flask logs (app log + detached access log)
  * button/HTTP lines from the hardened serial capture

Usage:  python report_state.py
Output: evidence/week3/state_report.txt (and stdout)
"""
import os
import re
import sqlite3
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.abspath(os.path.join(HERE, "..", "..", "week3_key_feedback", "server", "sensor_data.db"))
APP_LOG = os.path.abspath(os.path.join(HERE, "..", "..", "week3_key_feedback", "server", "flask.log"))
ACCESS_LOG = os.path.join(HERE, "flask_stderr.log")
SERIAL_LOG = os.path.join(HERE, "serial_key_cancel3.log")

OUT = os.path.join(HERE, "state_report.txt")


def tail_matching(path, pattern, limit, max_bytes=400000):
    if not os.path.exists(path):
        return ["(missing: %s)" % path]
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        fh.seek(max(0, size - max_bytes))
        text = fh.read().decode("utf-8", "replace")
    rx = re.compile(pattern)
    hits = [ln.strip() for ln in text.splitlines() if rx.search(ln)]
    return hits[-limit:] if hits else ["(no match for %r)" % pattern]


def main():
    lines = []
    lines.append("=== state report %s ===" % time.strftime("%Y-%m-%d %H:%M:%S"))

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT event_id, status, created_at, acknowledged_at, cancelled_at "
        "FROM trigger_events ORDER BY created_at DESC, rowid DESC LIMIT 5"
    ).fetchall()
    total = con.execute("SELECT COUNT(*) FROM trigger_events").fetchone()[0]
    con.close()

    lines.append("")
    lines.append("-- trigger_events (newest 5 of %d) --" % total)
    for r in rows:
        lines.append("  %s  status=%-12s created=%s acked=%s cancelled=%s"
                     % (r["event_id"], r["status"], r["created_at"],
                        r["acknowledged_at"], r["cancelled_at"]))

    lines.append("")
    lines.append("-- server app log: Trigger ACK / Cancel (last 6) --")
    lines.extend("  " + x for x in tail_matching(APP_LOG, r"Trigger ACK|Cancel:", 6))

    lines.append("")
    lines.append("-- server access log: POST /api/trigger|cancel|upload (last 8) --")
    lines.extend("  " + x for x in tail_matching(
        ACCESS_LOG, r'POST /api/(trigger|cancel|upload|request_collection)', 8))

    lines.append("")
    lines.append("-- serial: BUTTON / HTTP / Sending (last 12) --")
    lines.extend("  " + x for x in tail_matching(
        SERIAL_LOG, r"BUTTON:|HTTP: |Sending |REMOTE_ACKED|LOCAL_TRIGGERED|CANCEL HTTP|@GAP", 12))

    text = "\n".join(lines)
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()