"""Hardened read-only serial capture for ESP32-S3 native USB CDC (COM4).

Differences from evidence/week14/serial_capture.py:
  * bulk reads (read(in_waiting)) instead of readline(), so a burst of log
    output cannot be split/lost by a 0.5 s readline timeout;
  * every chunk is timestamped on arrival and written immediately;
  * a "@GAP" marker is written whenever the port stays silent for more than
    IDLE_MARK_S, which makes reader-side stalls (or a second process stealing
    the same COM port) visible instead of looking like lost lines;
  * DTR/RTS are cleared *before* open() so the chip is not reset.

IMPORTANT: run exactly ONE instance per COM port. Two processes opening the
same port do not fail on Windows; they split the byte stream instead, which
produces multi-minute holes plus a storm of ClearCommError/FileNotFoundError.

Usage:
    python serial_capture2.py COM4 evidence/week3/serial_key_cancel3.log
"""
import sys
import time

import serial

port = sys.argv[1] if len(sys.argv) > 1 else "COM4"
out_path = sys.argv[2] if len(sys.argv) > 2 else "serial.log"

IDLE_MARK_S = 5.0   # device polls every 2 s, so < 5 s silence is normal


def open_port():
    s = serial.Serial()
    s.port = port
    s.baudrate = 115200
    s.timeout = 0.05          # short: read() returns fast, loop stays responsive
    s.dtr = False             # apply before open(): avoids the USB-JTAG reset
    s.rts = False
    s.open()
    return s


def main():
    ser = None
    buf = b""
    last_rx = time.time()
    gap_reported = False

    with open(out_path, "a", encoding="utf-8", errors="replace") as f:
        f.write("\n=== capture2 start %s ===\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
        f.flush()
        while True:
            try:
                if ser is None:
                    ser = open_port()
                    f.write("=== port %s opened ===\n" % port)
                    f.flush()
                    last_rx = time.time()

                waiting = ser.in_waiting
                chunk = ser.read(waiting if waiting else 1)
                if not chunk:
                    if not gap_reported and (time.time() - last_rx) > IDLE_MARK_S:
                        f.write("%s @GAP no serial data for %.1fs\n"
                                % (time.strftime("%H:%M:%S"), time.time() - last_rx))
                        f.flush()
                        gap_reported = True
                    continue

                last_rx = time.time()
                gap_reported = False
                buf += chunk
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    text = raw.decode("utf-8", "replace").rstrip("\r")
                    if not text:
                        continue
                    f.write("%s %s\n" % (time.strftime("%H:%M:%S"), text))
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
                buf = b""
                time.sleep(1.0)

    try:
        if ser is not None:
            ser.close()
    except Exception:
        pass


if __name__ == "__main__":
    main()