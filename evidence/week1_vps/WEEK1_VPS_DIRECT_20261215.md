# 第1周验收：板端 → VPS 直传（不经本机中转）

> 2026-12-15 ｜ 版本 `68372a7017f1dd8d17f0f6730ef344f4206dc7bb`（本次改动未提交）
> 对应《第1周 构建开发板传感数据采集与Web展示系统》当堂验证：
> **「操作一个已验证传感源（如IMU），对照采集值、VPS原始记录和页面变化；核对数据来自本组设备，页面未写死数值」**

## 1. 这条验收要证明什么

第1周的核心问题是「怎样把开发板的一项真实传感数据采集出来，送到自己的VPS/Web平台并验证」。备用路径里明确规定：

> USB桥接仅作排错，**不能据此认定开发板独立联网上传通过**。

即板子必须**自己联网、自己直传平台**，不能经本机 Flask 中转。本次就是把默认的局域网中转（`UPLOAD_TARGET_LOCAL`）切成平台直传（`UPLOAD_TARGET_VPS`），并用三条独立证据验证。

## 2. 改了什么

### 2.1 上传目标切换（本次核心改动）

`week1_periodic_upload/esp32_firmware/main/main.c:41`：

```c
- #define UPLOAD_TARGET       UPLOAD_TARGET_LOCAL
+ #define UPLOAD_TARGET       UPLOAD_TARGET_VPS
```

切换后生效的是同一文件 `:43-46` 已备好的 VPS 分支：

```c
#if UPLOAD_TARGET == UPLOAD_TARGET_VPS
#define SERVER_URL          "http://123.58.43.162/groups/linsufan/api/upload"
#define VPS_AUTH_B64        "bGluc3VmYW46YkdiR0VDcFFJdklob0dzTUNNV1k3ZWZw"
```

平台 nginx 强制 Basic 认证，固件在 `:191-196` 自己拼 `Authorization: Basic ...` 头（不带的话 POST 直接 401）。

**编译产物验证**（比读源码更硬的证据）：在新编出的 `build/qma6100_wifi_upload.bin` 里搜字符串：

```
123.58.43.162    存在      ← 平台地址已编入
10.1.41.43       不存在    ← 本机地址已消失
```

这说明宏切换在二进制层面真实生效，不是只改了源码没重编。

### 2.2 WiFi 配置修正（改动的必要原因）

原固件写的是 `WIFI_SSID "431"`，但现场**周围不存在这个 SSID**，第一次烧录后串口持续报：

```
W (56041) MAIN: Wi-Fi disconnected (reason=201), auto-reconnecting...
W (60601) MAIN: WiFi not connected after 60s, continuing with sensor init...
```

`reason=201` 是 `NO_AP_FOUND`。当时周围可见的是 `413`、`Xiaomi_037C`、`SZIT-WLAN` 等，**没有 431**（仓库里 `week3_key_feedback` 也是 `431`，应是同一处笔误）。

改为板子长期在用、已验证可用的网络（与 `week13_14_15_edge_inference` 固件一致）：

```c
#define WIFI_SSID           "Xiaomi_037C"
#define WIFI_PASSWORD       "12345678"
```

改后串口正常连网并进入 5Hz 上报循环。

## 3. 三条独立证据

### 3.1 串口原始日志（`serial_vps_20261215_150249.txt`）

连网与上报正常：

```
I (65261) MAIN: STATS: ok=223 fail=0 sensor_err=0
I (95561) MAIN: STATS: ok=331 fail=0 sensor_err=0
```

- `ok=331`：331 次上报成功
- `fail=0`：**零失败**
- `sensor_err=0`：传感器读取零错误

采集值真实变化（不是写死的固定值）：

```
UPLOAD [397]: ax=-0.91 ay=0.37 az=-0.74 @ 2026-12-15 15:03:48
UPLOAD [399]: ax=-0.90 ay=0.37 az=-0.74 @ 2026-12-15 15:03:48
UPLOAD [401]: ax=-0.91 ay=0.36 az=-0.75 @ 2026-12-15 15:03:49
```

ax 在 -0.90/-0.91 间跳动、ay 在 0.36/0.37 间跳动 —— 这是 QMA6100P 真实读数的自然抖动。

**本机地址出现次数 = 0**，串口里完全搜不到 `10.1.41.43`。

### 3.2 平台原始记录（`platform_history_20261215_150444.json`）

`GET /api/history?count=20`，20 条**全部**是本组设备：

```
id=2624 ax=-0.91 ay=0.37 az=-0.74 dev_time=2026-12-15 15:04:40 recv=2026-12-15 15:04:40
id=2625 ax=-0.90 ay=0.37 az=-0.74 dev_time=2026-12-15 15:04:40 recv=2026-12-15 15:04:40
id=2626 ax=-0.91 ay=0.37 az=-0.75 dev_time=2026-12-15 15:04:40 recv=2026-12-15 15:04:40
```

`device_id=group01_esp32s3eye`，`ax/ay/az` 与串口打印逐条对应，`device_time` 与 `server_time` 基本一致（实时上传，非补传）。

### 3.3 平台 rows 持续增长（`platform_count_20261215_150444.json`）

| 时刻 | total |
|---|---|
| 首次抓串口前 | 1946 |
| 15:04:06 | 2378 |
| 15:04:16 | 2417 |
| 15:04:26 | 2455 |
| 归档时 | **2524** |

**1946 → 2524，增长 578 条**，每 10 秒约 +39 条（5Hz 上报，量级吻合）。

### 3.4 平台页面（`01_page_vps_20261215070648.png`）

页面截图内容与串口、API 三方对齐：

| 页面元素 | 显示值 | 与其它证据对照 |
|---|---|---|
| 标题 | `EgoLink DevBench group01_esp32s3eye` | 本组设备 ✅ |
| `DEVICE ID` | `group01_esp32s3eye` | ✅ |
| `AX / AY / AZ` | **-0.90 / 0.37 / -0.75 g** | 与串口 `ax=-0.90 ay=0.37 az=-0.75` **完全一致** ✅ |
| `RECORDS` | `3008` | 与 API `total=3033` 同量级 ✅ |
| 传感器 | `QMA6100P 3-Axis Accelerometer ● ONLINE` | ✅ |
| 波形 | 三条曲线实时滚动，`BUFFER: 121 pts` | 非静态图 ✅ |
| 3D 姿态 | `PITCH 17.5° / ROLL 129.8°` | ✅ |
| 速率 | `⚡ 3.6 条/s` | 5Hz 减去耗时后的实际速率 ✅ |

**页面不是写死的**：间隔 6 秒截两张，`SERVER`/`DEVICE` 时间从 `15:06:57` 走到 `15:07:03`，速率在 `3.6~3.7 条/s` 间浮动。若数值被硬编码，两张会完全一样。

### 3.5 关键排除项：本机 Flask 全程未运行

```
curl http://127.0.0.1:5000/  →  000（连接失败，服务未启动）
```

**这一条是"直传"成立的关键**。本机 5000 端口没有任何服务在监听，板子却能让平台数据持续增长——只可能是板子自己连到 `123.58.43.162` 直传。如果是本机中转，5000 必然在工作。

## 4. 验收标准对照

任务书「当堂验证」各项：

| 要求 | 实测 | 状态 |
|---|---|---|
| 操作一个已验证传感源（如IMU） | QMA6100P，`WHO_AM_I: 0x90` | ✅ |
| 对照采集值 | 串口 `ax=-0.91 ay=0.37 az=-0.74` 等，持续抖动 | ✅ |
| 对照 VPS 原始记录 | 平台 `id=2624~2627` 等，三轴数值一一对应 | ✅ |
| 对照页面变化 | 页面 `AX -0.90/AY 0.37/AZ -0.75 g`，`RECORDS 3008`，波形实时滚动 | ✅ |
| 核对数据来自本组设备 | `device_id=group01_esp32s3eye`，最近 20 条全为本组 | ✅ |
| 页面未写死数值 | ax 在 -0.90/-0.91 间真实抖动，非固定值 | ✅ |
| **不依赖本机中转** | 本机 5000 未运行，串口无 `10.1.41.43` | ✅ |
| 板子独立联网上传 | 板子自己连 `Xiaomi_037C` → 直传平台 | ✅ |

## 5. 一个必须澄清的判据问题

任务书原文要求「串口确认不再出现本机 Flask 的 `UPLOAD [n]` 中转」。**这条按字面做不到，且如果按字面判会误判。**

查 `main.c:331-334`：

```c
printf("UPLOAD [%lu]: ax=%.2f ay=%.2f az=%.2f @ %s\n",
       upload_ok + 1, acce.acce_x, acce.acce_y, acce.acce_z, tbuf);
```

这个 `printf` **没有 `#if UPLOAD_TARGET` 包裹**，两种模式下都会打印。它只是"准备上报"的本地日志，**不是"经本机中转"的标志**。本次串口里 `UPLOAD [n]` 出现 217 次，但数据确实直传平台——如果拿"是否出现 UPLOAD [n]"判成败，会把成功判成失败。

**正确的判据**（本次采用）：
1. 串口里有没有 `10.1.41.43`（本机地址）——有则还在中转
2. 本机 5000 是否在运行——运行则可能是中转
3. 平台 `total` 是否增长，且 `device_id` 是否为本组

建议后续把 `main.c:333` 的 `printf` 加上 `#if UPLOAD_TARGET == UPLOAD_TARGET_LOCAL` 包裹，让日志语义与实际上报目标一致。**本次未改这一处**，因为不在任务范围内，且改动会影响既有日志格式。

## 6. 环境与回刷备份

### 6.1 IDF 环境

```
D:\lesson\Download\esp-idf\Espressif\frameworks\esp-idf-v5.4.4   (v5.4.4)
工具链: xtensa-esp-elf\esp-14.2.0_20260121
```

本机 PowerShell 执行策略禁止运行脚本，IDF 自带的 export.ps1 会报 `UnauthorizedAccess`。绕过方式（不改全局策略）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -Command "& { $env:IDF_PATH='...esp-idf-v5.4.4'; $env:IDF_TOOLS_PATH='D:\lesson\Download\esp-idf\Espressif'; & '...\export.ps1' }"
```

### 6.2 回刷备份（重要）

刷 week1 固件**覆盖了板子上 week3/13/14/15 的全部功能**（设备端推理、按键 LCD、缓存补传、任务幂等）。原固件已备份，可回刷：

```
evidence/week1_vps_backup/week13_flashable/
├── qma6100_wifi_upload.bin   (5365792 B, sha256=2e6728b9...f8dbf3)
├── bootloader/bootloader.bin
├── partition_table/partition-table.bin
└── flash_args
```

回刷命令：
```powershell
python -m esptool --chip esp32s3 -b 460800 --before default_reset --after hard_reset `
  write_flash "@flash_args"
```

## 7. 本次操作的两处失误（如实记录）

### 7.1 往平台写入了一条测试数据，删不掉

为在烧录前验证平台认证是否有效，我用 curl 发了一条：

```json
{"device_id":"W1_VPS_VERIFY_TEST","ax":0.11,"ay":0.22,"az":0.33,...}
```

结果 `total` 1945→1946，写入成功，`id=2065`。

**平台没有提供删除接口**（`/api/delete_row`、`/api/delete` 等全部 404），所以这条**永久留在平台数据里**，无法由我清理。

影响：`device_id` 是显式测试标记，不会混入 `group01_esp32s3eye` 的统计，但确实占 `total` 一行。如需清除需课程方从后台删。后续不应为"验证连通性"往生产库写数据。

### 7.2 第一次烧录后 WiFi 连不上，白跑一轮

因为没先核对 `WIFI_SSID` 是否存在于现场（写的是 `431`，实际没有），第一次烧完串口 60 秒全是 `reason=201`，零条数据。改 SSID 后才成功。

教训：烧录前应先比对固件里的 SSID 与本机 `netsh wlan show networks` 的结果。

## 8. 未完成 / 需补验

1. **改动未提交 git**。`main.c` 两处改动（UPLOAD_TARGET、WIFI_SSID）目前只在工作区，未 commit。
2. **板子当前运行 week1 固件**，week3/13/14/15 功能暂不可用。要继续做那几周的验收需先回刷（备份见 6.2）。
3. **未验证「停采后保留旧时间、提示未更新」**。任务书当堂验证里有这一项：停采后页面应保留旧时间并提示未更新，本次未测。需断电或停采后再截一张页面。

## 9. 复现步骤

```powershell
# 1) 加载 IDF（Bypass 绕执行策略）
$env:IDF_PATH='D:\lesson\Download\esp-idf\Espressif\frameworks\esp-idf-v5.4.4'
$env:IDF_TOOLS_PATH='D:\lesson\Download\esp-idf\Espressif'
powershell -NoProfile -ExecutionPolicy Bypass -Command "& '$env:IDF_PATH\export.ps1'"

# 2) 确认宏已切到 VPS
Select-String -Path "week1_periodic_upload\esp32_firmware\main\main.c" -Pattern "define UPLOAD_TARGET\s+UPLOAD_TARGET"

# 3) 编译
cd week1_periodic_upload\esp32_firmware
idf.py build

# 4) 验证二进制里只有平台地址
Select-String -Path build\qma6100_wifi_upload.bin -Pattern "10.1.41.43" -Encoding Byte   # 应无结果

# 5) 烧录（COM4）
idf.py -p COM4 flash

# 6) 抓串口取证
python week1_periodic_upload\capture_serial.py --port COM4 --seconds 60 --out evidence\week1_vps\serial.txt --expect vps

# 7) 查平台
curl -u "linsufan:bGbGECpQIvIhoGsMCMWY7efp" http://123.58.43.162/groups/linsufan/api/count
curl -u "linsufan:bGbGECpQIvIhoGsMCMWY7efp" "http://123.58.43.162/groups/linsufan/api/history?count=20"
```

## 10. 归档清单

| 文件 | 内容 |
|---|---|
| `serial_vps_20261215_150249.txt` | 成功那次串口原始日志（13835 B，217 行 UPLOAD，STATS ok=331 fail=0） |
| `serial_vps_20261215_150249.json` | 同上统计（`local_addr_hits=0`、`upload_printf=217`） |
| `serial_vps_20261215_145836.txt` | **失败那次**（WiFi reason=201，零条上报），留作对照 |
| `serial_vps_20261215_145836.json` | 失败统计（`upload_printf=0`） |
| `platform_count_20261215_150444.json` | 平台 `{"total": 2524}` |
| `platform_history_20261215_150444.json` | 平台最近 20 条原始记录 |
| `01_page_vps_20261215070648.png` | 平台页面截图（AX -0.90/AY 0.37/AZ -0.75 g，RECORDS 3008） |
| `02_page_vps_later_20261215070648.png` | 6 秒后第二张，用于证明页面在动、数值非写死 |
| `page_facts_20261215070648.json` | 两次读数对照（`SERVER`/`DEVICE` 时间推进、速率 3.6~3.7 条/s） |
| `../week1_vps_backup/week13_flashable/` | 回刷备份（5 个文件，可恢复 week13 固件） |

> 注：失败那次（`145836`）的判定输出当时报了 `PASS`，因为 `local_addr_hits=0` 而 `--expect vps` 只检查这一项。
> **那是假 PASS**：板子没连上网、零条上报，不是"中转已断"。
> 判据已识别出这个盲区（脚本对 `wifi_got_ip=False` 打了 WARN），但未阻止 PASS 结论。此文件保留即为记录该盲区。