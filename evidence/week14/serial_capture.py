"""Read-only serial capture for ESP32-S3 native USB CDC (COM4).

Why not `idf.py monitor`: on the S3 USB-Serial-JTAG, asserting DTR/RTS at port open
triggers a chip reset, the CDC handle dies with ClearCommError(PermissionError 13),
and idf_monitor keeps reconnecting -> the board reboots in a loop.

This script opens the port with DTR/RTS cleared *before* open() so the chip is not
reset, and appends decoded lines to a UTF-8 log file.

Usage:
    python serial_capture.py COM4 evidence/week14/serial_week14.log
"""
import sys
import time

import serial

port = sys.argv[1] if len(sys.argv) > 1 else "COM4"
out_path = sys.argv[2] if len(sys.argv) > 2 else "serial.log"


def open_port():
    s = serial.Serial()
    s.port = port
    s.baudrate = 115200
    s.timeout = 0.5
    s.dtr = False   # apply before open(): avoids the USB-JTAG reset sequence
    s.rts = False
    s.open()
    return s


ser = None
with open(out_path, "a", encoding="utf-8", errors="replace") as f:
    f.write("\n=== capture start %s ===\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
    f.flush()
    while True:
        try:
            if ser is None:
                ser = open_port()
                f.write("=== port %s opened ===\n" % port)
                f.flush()
            chunk = ser.readline()
            if not chunk:
                continue
            text = chunk.decode("utf-8", "replace").rstrip("\r\n")
            ts = time.strftime("%H:%M:%S")
            print("%s %s" % (ts, text), flush=True)
            f.write("%s %s\n" % (ts, text))
            f.flush()
        except KeyboardInterrupt:
            break
        except Exception as exc:  # port vanished / handle died -> reconnect
            f.write("=== %s: %r ===\n" % (time.strftime("%H:%M:%S"), exc))
            f.flush()
            try:
                if ser is not None:
                    ser.close()
            except Exception:
                pass
            ser = None
            time.sleep(1.0)

try:
    if ser is not None:
        ser.close()
except Exception:
    pass