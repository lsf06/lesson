"""Week14 evidence: snapshot /api/sensor_history (the endpoint the web table uses).

Saves the raw JSON next to this script and prints a compact delay table so the
`recovered` (delay > 30 s) rows are visible without opening the dashboard.
"""
import json
import os
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
URL = "http://127.0.0.1:5000/api/sensor_history?count=60"
RAW = os.path.join(HERE, "sensor_history_week14.json")
TXT = os.path.join(HERE, "sensor_history_week14.txt")

with urllib.request.urlopen(URL, timeout=10) as resp:
    payload = json.loads(resp.read().decode("utf-8"))

with open(RAW, "w", encoding="utf-8") as fh:
    json.dump(payload, fh, ensure_ascii=False, indent=2)

rows = payload.get("data") if isinstance(payload, dict) else payload
if rows is None:
    rows = []
if isinstance(payload, dict) and "history" in payload:
    rows = payload["history"]

lines = ["GET %s" % URL, "rows: %d" % len(rows), ""]
lines.append("%-4s %-20s %-12s %-12s %-8s %-10s %s" %
             ("id", "device_time", "original_ts", "retransmit_ts", "delay", "status", "origin"))
recovered = 0
for r in rows:
    o, t = r.get("original_ts"), r.get("retransmit_ts")
    delay = (t - o) if (o and t) else None
    if r.get("delivery_status") == "recovered":
        recovered += 1
    lines.append("%-4s %-20s %-12s %-12s %-8s %-10s %s" % (
        r.get("id"), r.get("device_time"), o, t,
        ("%ss" % delay) if delay is not None else "-",
        r.get("delivery_status"), r.get("data_origin")))
lines.append("")
lines.append("recovered rows in this page: %d" % recovered)

report = "\n".join(lines)
with open(TXT, "w", encoding="utf-8") as fh:
    fh.write(report + "\n")
print(report)