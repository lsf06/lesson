# -*- coding: utf-8 -*-
"""Scan docs for stale statements about the release tag not being pushed."""
import io

FILES = ["README.md", "Audit_Fix_Report.md", "week18_final_acceptance/README.md",
         "Audit_Evidence_Raw.md", "week17_migration_and_fix/README.md"]
NEEDLES = ["未 push", "不 push", "已补打本地 tag", "未推送"]

out = []
for f in FILES:
    try:
        lines = io.open(f, encoding="utf-8").read().splitlines()
    except OSError as exc:
        out.append("%s: <open failed %s>" % (f, exc))
        continue
    for i, line in enumerate(lines, 1):
        if any(n in line for n in NEEDLES):
            out.append("%s:%d: %s" % (f, i, line))

io.open("evidence/week3/stale2.txt", "w", encoding="utf-8").write("\n".join(out))
print("hits=%d" % len(out))