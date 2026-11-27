"""Collect the Week3 "cancel persisted" evidence for the 14:01-14:05 run.

Pulls the same window out of the three independent sources:
  1. serial   evidence/week3/serial_key_cancel3.log
  2. server   week3_key_feedback/server/flask.log          (app logger, FileHandler)
              evidence/week3/flask_stderr.log               (detached Flask stdout/stderr)
  3. sqlite   week3_key_feedback/server/sensor_data.db -> trigger_events

Usage:  python collect_cancel_evidence.py
Output: evidence/week3/cancel_evidence_1404.txt
"""
import os
import re
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))

SERIAL = os.path.join(HERE, "serial_key_cancel3.log")
ACCESS = os.path.join(HERE, "flask_stderr.log")
APPLOG = os.path.join(ROOT, "week3_key_feedback", "server", "flask.log")
DB = os.path.join(ROOT, "week3_key_feedback", "server", "sensor_data.db")
OUT = os.path.join(HERE, "cancel_evidence_1404.txt")

WINDOWS = [("14:01:00", "14:01:10"), ("14:04:44", "14:04:52")]


def in_windows(ts):
    for lo, hi in WINDOWS:
        if lo <= ts <= hi:
            return True
    return False


def grep_window(path, ts_re, max_bytes=2000000):
    if not os.path.exists(path):
        return ["(missing: %s)" % path]
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        fh.seek(max(0, size - max_bytes))
        text = fh.read().decode("utf-8", "replace")
    rx = re.compile(ts_re)
    out = []
    for line in text.splitlines():
        m = rx.search(line)
        if m and in_windows(m.group(1)):
            out.append(line.strip())
    return out or ["(no lines in window)"]


def main():
    lines = []
    lines.append("=== Week3 cancel-persistence evidence (2026-11-02) ===")
    lines.append("serial : %s" % SERIAL)
    lines.append("access : %s" % ACCESS)
    lines.append("app log: %s" % APPLOG)
    lines.append("db     : %s" % DB)

    lines.append("")
    lines.append("--- 1) serial (COM4, device side) ---")
    serial = grep_window(SERIAL, r"^(\d\d:\d\d:\d\d)\s")
    for x in serial:
        if re.search(r"BUTTON|HTTP|trigger|cancel|TRIGGER|CANCEL|REMOTE_ACKED|LOCAL_TRIGGERED", x):
            lines.append("  " + x)

    lines.append("")
    lines.append("--- 2a) server access log (werkzeug, detached flask) ---")
    for x in grep_window(ACCESS, r"^\[2026-11-02 (\d\d:\d\d:\d\d)\]"):
        if "POST /api" in x or "GET /api/pending_request" in x:
            lines.append("  " + x)

    lines.append("")
    lines.append("--- 2b) server app log (flask.log) ---")
    for x in grep_window(APPLOG, r"^\[2026-11-02 (\d\d:\d\d:\d\d)\]"):
        if "Trigger ACK" in x or "Cancel:" in x or "POST /api" in x:
            lines.append("  " + x)

    lines.append("")
    lines.append("--- 3) sqlite trigger_events ---")
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    ids = ["20261102_140102_366A", "20261102_140447_F991"]
    for eid in ids:
        row = con.execute(
            "SELECT event_id, device_id, status, created_at, acknowledged_at, cancelled_at "
            "FROM trigger_events WHERE event_id=?", (eid,)).fetchone()
        if row:
            lines.append("  event_id=%s device=%s status=%s created=%s acked=%s cancelled=%s"
                         % (row["event_id"], row["device_id"], row["status"],
                            row["created_at"], row["acknowledged_at"], row["cancelled_at"]))
        else:
            lines.append("  event_id=%s NOT FOUND" % eid)

    n_cancel = con.execute(
        "SELECT COUNT(*) FROM trigger_events WHERE status='CANCELLED' AND cancelled_at IS NOT NULL"
    ).fetchone()[0]
    n_rows = con.execute("SELECT COUNT(*) FROM trigger_events").fetchone()[0]
    con.close()
    lines.append("  totals: trigger_events=%d, CANCELLED with cancelled_at=%d" % (n_rows, n_cancel))

    text = "\n".join(lines)
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()