# 实机联调证据台账 — 2026-11-02（第 1 / 2 / 7 周）

> 采集人：用户（网页操作）+ Cline（日志与数据库核对）
> 设备：ESP32-S3-EYE（MAC `94:a9:90:1c:6f:88`），串口 COM4（USB-Serial-JTAG）
> 板端 IP：`10.1.41.149`（Wi-Fi SSID `431`）
> 服务端：Flask `0.0.0.0:5000`，本机 `10.1.41.43`，PID 32432，启动于 2026-10-29 18:35:38
> 固件：`week7_image_capture/esp32_firmware` @ `9aac639`，ESP-IDF v5.4.4，app 二进制 1,086,352 B

---

## 1. 结论速览

| 周次 | 验收项 | 结果 | 硬证据 |
|------|--------|------|--------|
| 第 1 周 | 传感器数据经 Wi-Fi HTTP 上传入库 | ✅ 通过 | `POST /api/upload` → **200**；`accelerometer` id=37 |
| 第 2 周 | 请求采集 + `request_id` 闭环 | ✅ 通过 | 请求 `20261102_093151_988A69` 状态 **COMPLETED**，`completed_at` 与 `device_time` 均为 09:31:51 |
| 第 7 周 | 网页拍照 → 板端 OV2640 实拍 → 回显 | ✅ 通过 | 请求 `20261102_093207_B693B2` → `Captured JPEG: 9434 bytes` → `CAPTURE: HTTP 200` → `capture_20261102_093209.jpg`（9434 B，JPEG 完整） |
| 链路 | Wi-Fi 连接 | ✅ 通过 | `WiFi connected!` @3.614 s；`Got IP: 10.1.41.149` @4.674 s，与服务端看到的源 IP 一致 |
| 稳定性 | 看门狗 / 错误计数 | ✅ 通过 | `STATS: ok=1 fail=0 sensor_err=0`；串口全程无 `E (...)` 错误行 |

> 口径说明：本周 `/api/upload` 成功码是 **200**（`app.py:191` 默认返回），固件也按 200 判定成功（`main.c:356-358`）。**不是 201**——若强行改成 201，固件会打印 `HTTP 201 (non-200)` 警告。

---

## 2. 时间线（板端上电 → 两次业务闭环）

| 板端时刻 (ms) | 事件 | 来源 |
|---|---|---|
| 0 | `rst:0x15 (USB_UART_CHIP_RESET)`，bootloader 起，`entry 0x403c8928` | 串口 |
| 888 | `W spi_flash: Detected size(8192k) larger than ... header(2048k)` | 串口（见 §7-P4） |
| 1114 | `Wi-Fi init done, connecting to 431...` | 串口 |
| 3614 | `WiFi connected!` | 串口 |
| 4674 | `Got IP: 10.1.41.149` / `WiFi CONNECTED!` | 串口 |
| 7674 | `camera_init() start` → `Detected OV2640 camera` | 串口 |
| 7834 | `Camera OV2640 initialized: QVGA JPEG PSRAM` | 串口 |
| 23824 | `Poll: received request_id=20261102_093151_988A69`（用户点「🔬 采集一次最新数据」） | 串口 |
| 23984 | `UPLOAD HTTP 200 OK`（**请求→上传仅 160 ms**） | 串口 |
| 38744 | `STATS: ok=1 fail=0 sensor_err=0 polls=28` | 串口 |
| 41234 | `Poll response (78 bytes): {"action":"capture","has_request":true,"request_id":"20261102_093207_B693B2"}`（用户点「📷 拍照」） | 串口 |
| 41244 | `Action = capture, taking photo...` → `Captured JPEG: 9434 bytes` | 串口 |
| 41444 | `CAPTURE: HTTP 200`（**拍照到上传完成 210 ms**） | 串口 |
| 69264 | `STATS: ok=1 fail=0 sensor_err=0 polls=55` | 串口 |

---

## 3. 串口证据（原文摘录，`serial_wifi_test.log`，UTF-16LE / 549 行 / 27,164 B）

```
I (1114) MAIN: Wi-Fi init done, connecting to 431...
I (3614) MAIN: WiFi connected!
I (4674) MAIN: Got IP: 10.1.41.149
I (4674) MAIN: WiFi CONNECTED!
I (7674) MAIN: camera_init() start
I (7684) camera: Camera PID=0x26 VER=0x42 MIDL=0x7f MIDH=0xa2
I (7684) camera: Detected OV2640 camera
I (7754) cam_hal: Allocating 15360 Byte frame buffer in PSRAM
I (7834) MAIN: Camera OV2640 initialized: QVGA JPEG PSRAM
I (23824) MAIN: Poll: received request_id=20261102_093151_988A69
I (23984) MAIN: UPLOAD HTTP 200 OK
I (38744) MAIN: STATS: ok=1 fail=0 sensor_err=0 polls=28
I (41234) MAIN: Poll response (78 bytes): {"action":"capture","has_request":true,"request_id":"20261102_093207_B693B2"}
I (41234) MAIN: Poll: received request_id=20261102_093207_B693B2
I (41244) MAIN: Action = capture, taking photo...
I (41244) MAIN: Captured JPEG: 9434 bytes
I (41444) MAIN: CAPTURE: HTTP 200
I (69264) MAIN: STATS: ok=1 fail=0 sensor_err=0 polls=55
```
- 全文件 `E (` 错误行：**0 条**；`W (` 警告行：**1 条**（仅 §7-P4 的 flash size 提示）。
- 文件 SHA256：`067071BC0366C1BDDB8A831475F8F3E8B2D130F66A7ABA7129F6988A8CEF13CE`

---

## 4. 服务端证据（`week7_image_capture/server/flask.log`）

```
[2026-11-02 09:31:51] INFO >>> POST /api/request_collection ?   from 127.0.0.1
[2026-11-02 09:31:51] INFO 127.0.0.1 - - "POST /api/request_collection HTTP/1.1" 200 -
[2026-11-02 09:31:51] INFO >>> POST /api/upload ?   from 10.1.41.149
[2026-11-02 09:31:51] INFO Upload: request_id=20261102_093151_988A69 COMPLETED
[2026-11-02 09:31:51] INFO Upload: device=group01_esp32s3eye ax=-0.800 ay=0.680 az=-1.030
[2026-11-02 09:31:51] INFO 10.1.41.149 - - "POST /api/upload HTTP/1.1" 200 -
[2026-11-02 09:32:07] INFO >>> POST /api/capture_image ?   from 127.0.0.1
[2026-11-02 09:32:07] INFO Capture pending request created: id=20261102_093207_B693B2
[2026-11-02 09:32:08] INFO Pending request delivered: id=20261102_093207_B693B2 device=group01_esp32s3eye action=capture
[2026-11-02 09:32:08] INFO >>> POST /api/capture_image ?   from 10.1.41.149
[2026-11-02 09:32:09] INFO Image saved from ESP32: capture_20261102_093209.jpg (9434 bytes)
[2026-11-02 09:32:09] INFO 10.1.41.149 - - "POST /api/capture_image HTTP/1.1" 200 -
[2026-11-02 09:32:09] INFO Capture: ESP32 image received after 0.4s (attempt 2)
[2026-11-02 09:32:09] INFO 127.0.0.1 - - "POST /api/capture_image HTTP/1.1" 200 -
```
- 板端轮询为 1 s 一次 `GET /api/pending_request?device_id=group01_esp32s3eye` → 200，无中断。
- `flask.log` 全库里 `" 201 ` 计数 = **0**（本周设计就是 200，见 §1 口径说明）。

---

## 5. 数据库前后对比（`week7_image_capture/server/sensor_data.db`）

| 表 | 联调前基线 | 联调后 | 本次新增 |
|---|---|---|---|
| `accelerometer` | max id = 36 | max id = **37** | **1 行** |
| `captured_images` | count = 20 | count = **22** | **1 张**（id=21 是 2026-10-29 18:41 上一轮留下的，不计入本次） |

新增行明细：
```
accelerometer id=37  device_id=group01_esp32s3eye
                     ax=-0.80  ay=0.68  az=-1.03
                     device_time=2026-11-02 09:31:51  server_time=2026-11-02 09:31:51
captured_images id=22  filename=capture_20261102_093209.jpg
                       source=esp32_camera  created_at=2026-11-02T09:32:09.077787
```
`collection_requests` 末 4 条：
```
20261102_093207_B693B2  RECEIVED   capture  09:32:07  completed_at=None   ← 见 §7-P3
20261102_093151_988A69  COMPLETED  data     09:31:51  completed_at=09:31:51
20261029_184104_B56743  RECEIVED   capture  2026-10-29 18:41:04
20261029_183724_3DDDC0  COMPLETED  data     2026-10-29 18:37:24
```

---

## 6. 图片文件校验（非占位图，非缓存旧图）

| 项 | 值 |
|---|---|
| 路径 | `week7_image_capture/server/static/captured/capture_20261102_093209.jpg` |
| 大小 | **9434 B**（与串口 `Captured JPEG: 9434 bytes`、服务端 `(9434 bytes)` 三处一致） |
| JPEG 结构 | SOI=`ffd8`、EOI=`ffd9` → **完整可解码** |
| SHA256 | `FA2DA623613AF95C86552AAECCFCA0339FB57402105A09E6C3BAD267B8790885` |
| 防作弊 | 前端发请求前已清空 `image-area` 并置 `lastCapturedImageUrl=null`；服务端 `Capture: ESP32 image received after 0.4s` 表明是本次新写入文件（mtime < 2 s），非旧图复用 |

---

## 7. 异常与观察（不影响本次验收，未改代码）

**P3｜拍照类请求状态停留在 `RECEIVED`**
- 现象：`20261102_093207_B693B2` 成功拿到图片，但 `collection_requests.status` 仍是 `RECEIVED`，`completed_at` 为 `None`。
- 原因：只有 `/api/upload`（`app.py:178-186`）会按 `request_id` 把请求置 `COMPLETED`；`/api/capture_image` 路径没有对应的状态更新语句。
- 连带风险：`_check_timeouts()`（`app.py:111-125`，`REQUEST_TIMEOUT_S = 5`）会在下一次 `/api/latest` 等调用时，把超过 5 s 的 `PENDING/RECEIVED` 一律改成 `TIMEOUT`——这条已成功的拍照请求事后可能显示为 `TIMEOUT`。
- 影响面：仅统计口径与历史页面展示，不影响图片采集本身与前端回显。
- 待办（需你确认后再改）：在 `/api/capture_image` 收到板端图片时按 `request_id` 置 `COMPLETED`。

**P4｜flash size 配置与实际模组不符**
- 现象：`W (888) spi_flash: Detected size(8192k) larger than the size in the binary image header(2048k). Using the size in the binary image header.`
- 原因：`sdkconfig` 中 `CONFIG_ESPTOOLPY_FLASHSIZE_2MB=y` / `CONFIG_ESPTOOLPY_FLASHSIZE="2MB"`，而模组为 8 MB flash（烧录日志确认）。
- 影响面：app 1.04 MB + 分区表均在 2 MB 内，**运行不受影响**，仅启动一条警告。
- 待办（可选）：切 `CONFIG_ESPTOOLPY_FLASHSIZE_8MB` 后重烧，或在报告中注明现状。

---

## 8. 复现步骤（本次实际执行）

```powershell
# 1) 服务端（已在 0.0.0.0:5000 运行）
cd 'd:\lesson\xiaolin\lesson-main (1)\lesson-main\week7_image_capture\server'
python app.py

# 2) 板端串口留证
cd 'd:\lesson\xiaolin\lesson-main (1)\lesson-main'
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
. .\env_setup.ps1
cd week7_image_capture\esp32_firmware
Invoke-IdfPy -p COM4 monitor | Tee-Object -FilePath '..\..\evidence\week07\serial_wifi_test.log'
#   Ctrl+] 退出

# 3) 浏览器 http://10.1.41.43:5000
#    📊 仪表盘 → 「🔬 采集一次最新数据」   → 第 1/2 周闭环
#    📷 图像采集 → 「📷 拍照」             → 第 7 周闭环
```

---

## 9. 本次证据文件清单

| 文件 | 大小 | 说明 |
|---|---|---|
| `evidence/week07/serial_wifi_test.log` | 27,164 B | 板端串口全程日志（UTF-16LE） |
| `evidence/week07/build_20261029.log` | 140,744 B | 固件构建日志（`Project build complete`） |
| `evidence/week07/flash_COM4_20261029.log` | 5,204 B | 烧录日志（三份镜像 `Hash of data verified`） |
| `week7_image_capture/server/static/captured/capture_20261102_093209.jpg` | 9,434 B | 本次实拍图片 |
| `week7_image_capture/server/flask.log` | 动态增长 | 服务端运行日志（`*.log` 已忽略，不入库） |
| `week7_image_capture/server/sensor_data.db` | 188 KB+ | SQLite 数据（`*.db` 已忽略，不入库） |