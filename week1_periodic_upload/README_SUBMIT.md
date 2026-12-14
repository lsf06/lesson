# 第1周 提交说明：周期性传感采集与 Web 展示

> 目录：`week1_periodic_upload/` ｜ 版本：`v1.9.3` ｜ 文档更新：2026-12-10
> 证据等级：**A（代码 + 实机链路）**。本周固件已于 **2026-11-30 单独烧录并连续运行 233 s**
> （`WHO_AM_I=0x90`、`STATS: ok=223 fail=0`、DB 544 行），四源对照见
> `evidence/week01/REAL_DEVICE_20261130.md`。
> **2026-12-10 新增：网页已在课程 VPS 平台真上线** —— `http://123.58.43.162/groups/linsufan/`
> 返回 HTTP 200，数据入库、图表渲染均已实测（`evidence/week01/VPS_LIVE_20261210.md`）。

## 1. 本周解决什么问题

把开发板上一个**真实**传感源（QMA6100P 三轴加速度）采集出来，经 Wi-Fi 送到服务端入库，
并在浏览器页面上看到带时间的数值。

## 2. 运行方式

### 2.1 本地版（Flask，局域网）

```bash
cd week1_periodic_upload/server
pip install -r requirements.txt
python app.py            # 监听 0.0.0.0:5000
```

### 2.2 平台版（零依赖，公网，2026-12-10 已上线）

课程 VPS 平台**没有 flask、也不执行 `pip install`**，所以另写了纯标准库版本：

```bash
cd week1_periodic_upload/server_vps
python server.py         # 监听 0.0.0.0:$PORT（默认 8000）
```

- 接口与 Flask 版**逐条对应**（`upload/latest/history/count` + `/static/*`），另加 `/api/health` 自检；
- 数据目录自动挑 `/data`（平台容器内）→ 退化到脚本同级 `data/`（本机）；
- 前端已全部改成**相对路径**（平台在 `/groups/<账号>/` 子路径下，写 `/api/...` 会打到平台根而 404）；
- 部署：SFTP 传 `app/server.py` + `app/index.html` + `app/static/echarts.min.js`，
  `control/deploy.json` 写 `{"action":"start","runtime":"python","entry":"server.py"}`；
  更新必须 `stop` → 等停止 → 传文件 → **间隔 ≥60s** 再 `start`。

板端：`esp32_firmware/main/main.c` 顶部改 Wi-Fi SSID/密码与 `SERVER_URL`，然后
`idf.py build flash monitor`。若要走公网，把 `UPLOAD_TARGET` 改成 `UPLOAD_TARGET_VPS`
（平台 nginx 强制 Basic 认证，该分支已带 `Authorization` 头）。

固件关键参数（`main.c:32-33`）：

| 宏 | 值 | 含义 |
| :--- | :--- | :--- |
| `UPLOAD_INTERVAL_MS` | 200 | 5 Hz 采样并上传 |
| `HTTP_TIMEOUT_MS` | 3000 | 单次 HTTP 超时，超时重试带退避 |

## 3. 接口

| 方法 | 路径 | 作用 |
| :--- | :--- | :--- |
| POST | `/api/upload` | 板端上传一条观测（`device_id/ax/ay/az/device_time`） |
| GET | `/api/latest` | 最新一条 |
| GET | `/api/history` | 历史（分页） |
| GET | `/api/count` | 总数，页面用来判断"有没有在涨" |

数据表：`accelerometer(id, device_id, ax, ay, az, device_time, server_time)`。

## 4. 当堂验证怎么做

1. 起服务，浏览器开 `http://<PC_IP>:5000`（公网版：`http://123.58.43.162/groups/linsufan/`，需本组账号密码）；
2. 板子复位，页面数值应每 200 ms 变一次；
3. 拔掉板子电源 → **数值停住但旧时间保留**，页面不能继续刷成"当前值"；
4. 对照库里最新一条 `server_time` 与板子串口打印的 `device_time`。

> 第 3 条已在公网页面实测到：停发数据后状态变 **STALE**、DEVICE 时间停住
> （截图 `evidence/week01/vps_live_20261210.png` 右上角 `● STALE`）。

## 5. 证据在哪

| 结论 | 位置 |
| :--- | :--- |
| **网页公网真上线（2026-12-10）**：HTTP 200、`state: running`、12 次 `POST api/upload` 全 200、页面 ECharts 读到 32 点、无头 Chrome 12/12 PASS | `evidence/week01/VPS_LIVE_20261210.md`（附 `vps_live_20261210.png` / `vps_live_page_check_20261210.json` / `vps_status_20261210.json` / `vps_runtime_20261210.log`） |
| **本周固件单独烧录 + 5 Hz 连续上传 233 s**：`WHO_AM_I: 0x90`、`STATS: ok=223 fail=0 sensor_err=0`、DB 544 行、4 次 `STATS` 递增 | `evidence/week01/REAL_DEVICE_20261130.md`（附 `flash.log` / `serial_week01.log` / `flask.log` / `dashboard_20261130.png`） |
| VPS 数据面真实上云：板端 5 Hz → 本地 Flask → 平台 `POST /api/data` 201、`/api/me rows=290` | `evidence/week01/VPS_REAL_20261130.md`（附 `vps_flask_20261130.log` / `serial_vps_20261130.log` / `vps_page_live_20261130.png` / `vps_page_stale_20261130.png`） |
| VPS 数据面 39 条 201 | `week1_vps_upload/README_SUBMIT.md` §0.7 |
| 上传落库、`POST /api/upload` 200（更早一轮，2026-11-02） | 根 `README.md` §1「实机复验（2026-11-02）」 |

## 6. 与大纲的差距（不隐瞒）

- ~~**Web 页面未上公网**~~ → **已上线（2026-12-10）**：
  **`http://123.58.43.162/groups/linsufan/`** 返回 HTTP 200，页面能出图、能入库、能回溯。
  平台状态 `state: running`；`POST /groups/linsufan/api/upload` 12/12 全 200（`total:12`）；
  无头 Chrome 12/12 断言 PASS，ECharts 实例里读到 `AX/AY/AZ 各 32 点`。
  完整实录见 `evidence/week01/VPS_LIVE_20261210.md`。
- **上线但有三条边界（如实）**：
  1. **真机"直传"公网仍未实机复测**（路径改为经本机转发后已实测）：
     平台 nginx 强制 Basic 认证（不带认证 `POST /api/upload` 直接 401），固件 `UPLOAD_TARGET_VPS`
     分支虽已带 `Authorization: Basic` 头，但**当前固件上传目标是本机 Flask `192.168.31.214:5000`**
     （`main.c:47/48/57/58/78`），再由它 `vps_forward` 转发到公网，所以"板子直接打到 VPS"这条路没跑过。
     ~~但本机 ESP-IDF 只剩 `.git` 空目录、**没有 `idf.py`**，编译不了也刷不了。~~
     **该断言已作废（2026-12-14）**：IDF v5.4.4 在 `D:/lesson/Download/esp-idf/Espressif/frameworks/esp-idf-v5.4.4`，
     当日实改 SSID/5 个 URL 并烧 COM4，5.36 MB hash 校验通过，板子上线 `192.168.31.137`。
     协议一致性另有「与固件逐字段相同的请求」验证（同 `device_id`、同 `%.2f`、同 JSON 键、同 `Content-Type`）。
  2. ~~**容器时区是 UTC**：`server_time` 比北京时间慢 8 h~~ → **当前数据未见该偏移（2026-12-14 复核）**：
     公网 `GET /api/latest?origin=device` 返回 `device_time 16:41:44 / server_time 16:41:45`（差 1 s）。
     走转发链路时 `server_time` 由本机生成；若改走"板子直传"分支、由平台自算时间，仍需复测是否回落 UTC。
  3. **云端大模型用不了**：官方明确「应用不能主动访问外网」，与本周无关但影响第4/8/9/13 周。
- **无域名/证书/备案**：平台只给 `http://IP/groups/账号/` 明文 HTTP（官方注明「试运行 HTTP 不提供传输加密」）。
- **平台约束导致必须改造**（不是可选优化）：平台**没有 flask** 且**不执行 `pip install`**，
  所以原 Flask 版在平台上起不来，另写了零依赖版 `server_vps/server.py`（纯 `http.server` + `sqlite3`，
  接口一一对应，**原 Flask 版保留未动**）；前端 4 处改相对路径；数据目录改 `/data`。

> 已补齐（原「本周固件本轮未单独烧录」一条已于 2026-11-30 消除）：
> 直接烧 `week1_periodic_upload/esp32_firmware`（工程名 `qma6100_wifi_upload`，产物 925,568 B），
> 连续运行 233 s，`STATS: ok=223 fail=0`，四源（串口 / Flask 日志 / SQLite / 浏览器截图）逐条对照一致，
> 见 `evidence/week01/REAL_DEVICE_20261130.md`。

---
**复现所需**：ESP32-S3-EYE（OV2640 + QMA6100P）、同网段 PC、ESP-IDF v5.4.4。
