"""第14周补传数据复核脚本（2026-11-27 新增，只读）。

用途：`db_check.txt` 是 2026-11-02 当时的快照；之后数据库仍在增长，
因此复核者无法判断"19 条/23 条"这类数字是否仍然成立。本脚本对同一个库
重新做一次分组统计，并把结果写成带日期的报告，避免覆盖历史快照。

关键区分：`data_origin='simulated'` 的行是取证脚本注入的（用于验证
`recovered` 判定链路），`data_origin='device'` 才是真实设备产生。
两者必须分开计数，不能合并宣称实机成果。

用法：python db_recheck.py [输出文件名]
"""
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.abspath(os.path.join(
    HERE, "..", "..", "week13_14_15_edge_inference", "server", "sensor_data.db"))
OUT = os.path.join(HERE, sys.argv[1] if len(sys.argv) > 1 else "db_recheck.txt")

lines = []


def say(text=""):
    lines.append(str(text))


def main():
    if not os.path.exists(DB):
        say("DB NOT FOUND: %s" % DB)
        return
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    c = con.cursor()

    say("db: %s" % DB)
    say("db_mtime: %s" % __import__("datetime").datetime.fromtimestamp(
        os.path.getmtime(DB)).strftime("%Y-%m-%d %H:%M:%S"))
    say()

    total = c.execute("select count(*) from accelerometer").fetchone()[0]
    say("total rows: %d" % total)
    say("server_time range: %s .. %s" % c.execute(
        "select min(server_time), max(server_time) from accelerometer").fetchone())
    say()

    say("by delivery_status x data_origin:")
    for row in c.execute(
            "select delivery_status, data_origin, count(*) from accelerometer "
            "group by 1,2 order by 1,2"):
        say("  %-10s %-10s %d" % row)
    say()

    say("recovered delay (retransmit_ts - original_ts), grouped by origin:")
    for row in c.execute(
            "select data_origin, count(*), min(retransmit_ts-original_ts), "
            "max(retransmit_ts-original_ts) from accelerometer "
            "where delivery_status='recovered' group by 1"):
        say("  %-10s n=%-3d min=%ds max=%ds" % row)
    say()

    say("device-origin recovered rows (真实设备补传，逐条):")
    say("  %-4s %-20s %-20s %6s" % ("id", "original_ts", "retransmit_ts", "delay"))
    for r in c.execute(
            "select id, datetime(original_ts,'unixepoch','localtime'), "
            "datetime(retransmit_ts,'unixepoch','localtime'), "
            "retransmit_ts-original_ts from accelerometer "
            "where delivery_status='recovered' and data_origin='device' order by id"):
        say("  %-4d %-20s %-20s %5ds" % r)
    say()

    n_sim = c.execute("select count(*) from accelerometer where data_origin='simulated'").fetchone()[0]
    say("NOTE: 上表只含 data_origin='device'；另有 %d 行 data_origin='simulated'，"
        "为取证脚本注入，不得计入实机成果。" % n_sim)
    con.close()


if __name__ == "__main__":
    main()
    text = "\n".join(lines)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    print(text)
