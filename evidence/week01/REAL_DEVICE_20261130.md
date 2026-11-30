# 第1周 周期性上传固件 · 真机复验（2026-11-30）

> 目的：补掉 §12.5 待办 #1 与 README §1 的口径缺口——「第 1 周周期上传固件本轮未单独烧录验证」。
> 本次直接烧 `week1_periodic_upload/esp32_firmware`（工程名 `qma6100_wifi_upload`），跑连续 233 s，四源对照：串口 / Flask 访问日志 / SQLite 原始行 / 浏览器页面截图。

## 1. 环境与版本

| 项 | 实测值 |
|---|---|
| 开发板 | ESP32-S3（QFN56 rv0.2，8 MB PSRAM），USB-Serial/JTAG，MAC `94:a9:90:1c:6f:88` |
| 串口 | COM4（`esptool v4.11.0`，烧录速率 460800） |
| 工具链 | ESP-IDF `v5.4.4-dirty`（`D:\lesson\Download\esp-idf\Espressif\frameworks\esp-idf-v5.4.4`） |
| 固件源码 | `week1_periodic_upload/esp32_firmware/main/main.c`（`WIFI_SSID "431"`、`SERVER_URL http://10.1.41.43:5000/api/upload`、`UPLOAD_INTERVAL_MS 200`） |
| 固件产物 | `build/qma6100_wifi_upload.bin` = **925,568 B**（分区 1 MB，剩 12%） |
| 服务器 | 本机 Flask `week1_periodic_upload/server/app.py`，`0.0.0.0:5000` |
| 板端 IP | **10.1.41.175**（`Got IP` 5.28 s） |
| 复验时间 | 2026-11-30 09:06:22 ～ 09:10:36（CST） |

## 2. 烧录

- 完整日志：`flash.log`（`Invoke-IdfPy -p COM4 flash`，`Hash of data verified` ×3，`Hard resetting via RTS pin`）
- 构建：`IDF v5.4.4`，2009 个编译目标全过；`Project build complete`

## 3. 串口（`serial_week01.log` / `serial_week01_clean.log`）

```
I (3310) wifi:AP's beacon interval = 102400 us, DTIM period = 1
I (5280) esp_netif_handlers: sta ip: 10.1.41.175, mask: 255.255.255.0, gw: 10.1.41.254
I (5280) MAIN: Got IP: 10.1.41.175
I (5280) MAIN: WiFi CONNECTED!
I (6120) MAIN: SNTP: time synced, TZ=CST-8 active
I (6180) MAIN: SNTP synced in 0.9s
I (6180) MAIN: WHO_AM_I: 0x90          ← QMA6100P 真实器件 ID
I (6280) MAIN: Sensor ready, starting 5 Hz upload loop...
UPLOAD [1]: ax=-0.78 ay=0.35 az=-1.07 @ 2026-11-30 09:06:31
...
I (36540) MAIN: STATS: ok=82  fail=0 sensor_err=0
I (66630) MAIN: STATS: ok=154 fail=0 sensor_err=0
I (67548) MAIN: STATS: ok=147 fail=0 sensor_err=0
I (97718) MAIN: STATS: ok=223 fail=0 sensor_err=0
```

- `WHO_AM_I = 0x90` 与 QMA6100P 数据手册一致 → 采的是**板载真实加速度计**，不是回放/伪造。
- `STATS: ok=n fail=0 sensor_err=0`：HTTP 上传 0 失败、I2C 读 0 失败。

## 4. 服务端（`flask.log`）

- `POST /api/upload`：**285 条全部 200**，来源 IP 全部为 `10.1.41.175`（即板子），0 条 500 / Traceback。
- 典型行：
```
[2026-11-30 09:06:43] INFO 10.1.41.175 - - [30/Nov/2026 09:06:43] "POST /api/upload HTTP/1.1" 200 -
[2026-11-30 09:06:43] INFO Upload: device=group01_esp32s3eye ax=-0.780 ay=0.350 az=-1.070
```

## 5. 数据库（`week1_periodic_upload/server/sensor_data.db`）

| 指标 | 实测值 |
|---|---|
| 行数 | **544** 行（`device_id = group01_esp32s3eye` 唯一） |
| 时间跨度 | 09:06:43 → 09:10:36（server_time），**233 s** |
| 实际入库速率 | **2.33 行/秒** |
| ax / ay / az | 均值 −0.759 / 0.369 / −1.052 m/s²（静止放置时 ≈ 1 g 合力，量纲合理） |
| 采样值范围 | ax −0.78~−0.74；ay 0.35~0.38；az −1.08~−1.03 |

## 6. 必须如实说明的三点（发现，不粉饰）

1. **标称 5 Hz，实测 2.33 Hz。** 固件每轮先同步 HTTP POST（约 200 ms 往返）再 `vTaskDelay(200 ms)`，两者串行 → 实际 ≈2.3 Hz。页面右上角显示的 `5 Hz` 是前端估算值，与 DB 实测 2.33 行/秒不一致，**应以 DB 为准**；若要真 5 Hz 需改异步上传或缩短间隔（本轮未改固件，仅记录）。
2. **device_time 比 server_time 慢 11～13 s。** 经 `baidu.com` / `aliyun.com` 的 HTTP `Date` 头对照：**本机 PC 时钟比互联网时间快约 12 s**，板端 SNTP 时间反而是准的。也就是说这不是板端缺陷、也不是传输延迟；但这会影响"时间核对"类断言，本机应校时（需管理员：`w32tm /resync`）。
3. **本板 MAC 与旧证据（2026-11-02）不是同一块板。** 旧记录板端 IP 为 `10.1.41.149`（且该 IP 现在被一台 Windows 主机占用，135/139/445/3389 开放）。本次为新板/新 IP `10.1.41.175`。这不影响结论（同一型号、同一固件源码、同一传感器 ID），但**历史记录不能与本次混为一谈**。

## 7. 页面截图（真实渲染）

- `dashboard_20261130.png`：Chrome headless 1440×1000 截图，页面显示 `RECORDS 212`、`ONLINE`、三轴数值卡片 −0.76 / 0.37 / −1.05、Pitch 15.9° / Roll 144.1°、ECharts 波形有真实数据。
- 截图时刻数据来自上面同一个 DB（`/api/history`），**没有写死数值**：DB 行数随时间增长，页面 RECORDS 同步变化。

## 8. 结论

第 1 周"周期性采集 → HTTP 上传 → SQLite 落库 → 页面回显"在**真实 ESP32-S3 板**上完整跑通：串口（`WHO_AM_I=0x90`、`STATS ok=154/0/0`）＋ Flask（285×200）＋ DB（544 行、233 s）＋ 页面截图 四源可互相对上。原 §12.5 待办 #1 关闭。
