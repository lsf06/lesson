# week14 断网补传实机证据（2026-11-02 10:37–10:39，COM4）

对应 README `第14周 → ### 5.1 实机验证记录`。本目录被 `.gitignore` 忽略，只作本地取证。

## 一句话结论

Flask 停机 89 s → 设备本地缓存 23 条（`queue=n/90`，峰值 23/90）→ 服务端恢复后
`RETRANSMIT 23/23` 在 15 s 内补完；DB `accelerometer` 落 19 条 `recovered`
（delay 31–92 s）+ 4 条 `live`（delay 17–27 s），与服务端 `delay > 30 s` 判定完全一致。

## 文件

| 文件 | 内容 |
|------|------|
| `serial_week14.log` | 完整串口原始日志（UTF-8，带抓取时间戳前缀） |
| `serial_retransmit_excerpt.txt` | 只保留 `Cached locally` / `Server unreachable` / `RETRANSMIT` / `UPLOAD OK (recovered)` 行 |
| `serial_brownout_before_fix.txt` | 修复前的 `E BOD: Brownout detector was triggered` 复位循环（10:34–10:35，共 7 次） |
| `flask_week14.log` | 服务端日志，含 `Upload: detected RECOVERED delivery (delay=51s)` |
| `db_check.txt` | `accelerometer` 全表 `delivery_status` 统计 + 28 条 `recovered` 明细（`delay = retransmit_ts - original_ts`） |
| `sensor_history_week14.txt` / `.json` | `GET /api/sensor_history?count=60` 原始返回（前端数据表用的就是这个接口） |
| `stats.txt` | 关键计数：23 条入队、23 条补传、峰值 23/90、修复后 BOD=0 |
| `com4_holders.txt` | 占用 COM4 的进程清单（上一轮 week3 `idf.py monitor`，10:01 起） |
| `flash_usb.log` / `flash_usb_ok1.log` | esptool 烧录成功记录（`Hash of data verified.` ×3 + `Hard resetting`） |
| `build_week14.log` | `idf.py build` 记录（`0x10a220` = 1,090,080 B） |
| `serial_capture.py` | 串口抓取脚本：`open()` 前设 `dtr=False/rts=False`，避免 S3 原生 USB 被复位 |
| `flash_usb.ps1` | 烧录重试脚本（`default_reset` → `no_reset` → `usb_reset`，共 30 轮） |
| `db_check.py` / `api_sensor_history.py` | 生成 `db_check.txt` / `sensor_history_week14.*` 的脚本 |

## 复现步骤

```powershell
# 1) 抓串口（不要用 idf.py monitor，S3 原生 USB 会被 DTR 复位成死循环）
python evidence\week14\serial_capture.py COM4 evidence\week14\serial_week14.log

# 2) 停 Flask（Ctrl-C），保持 45~60 s，观察串口 queue=n/90 递增
# 3) 起 Flask
cd week13_14_15_edge_inference\server; python app.py

# 4) 等串口出现 RETRANSMIT done: N/N ... 0 remain in queue，然后取证
python evidence\week14\db_check.py
python evidence\week14\api_sensor_history.py
```

## 两个现场坑（与续传逻辑无关）

1. **COM4 被旧 monitor 独占** → `esptool` 报 `PermissionError(13)`；
   用 `com4_holders.txt` 里的 PID 结束进程即可。
2. **Wi-Fi 发射瞬间 brownout**（换了后置口和粗线仍复现）→ 固件
   `esp_wifi_set_max_tx_power(32)`（8 dBm）后 7 分钟 0 条 BOD。
   若换回强供电，可把 32 调回 78（19.5 dBm）。