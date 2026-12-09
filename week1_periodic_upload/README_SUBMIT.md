# 第1周 提交说明：周期性传感采集与 Web 展示

> 目录：`week1_periodic_upload/` ｜ 版本：`v1.0-final` ｜ 文档更新：2026-11-30
> 证据等级：**A（代码 + 实机链路）**。本周固件已于 **2026-11-30 单独烧录并连续运行 233 s**
> （`WHO_AM_I=0x90`、`STATS: ok=223 fail=0`、DB 544 行），四源对照见
> `evidence/week01/REAL_DEVICE_20261130.md`。

## 1. 本周解决什么问题

把开发板上一个**真实**传感源（QMA6100P 三轴加速度）采集出来，经 Wi-Fi 送到服务端入库，
并在浏览器页面上看到带时间的数值。

## 2. 运行方式

```bash
cd week1_periodic_upload/server
pip install -r requirements.txt
python app.py            # 监听 0.0.0.0:5000
```

板端：`esp32_firmware/main/main.c` 顶部改 Wi-Fi SSID/密码与 `SERVER_URL`，然后
`idf.py build flash monitor`。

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

1. 起服务，浏览器开 `http://<PC_IP>:5000`；
2. 板子复位，页面数值应每 200 ms 变一次；
3. 拔掉板子电源 → **数值停住但旧时间保留**，页面不能继续刷成"当前值"；
4. 对照库里最新一条 `server_time` 与板子串口打印的 `device_time`。

## 5. 证据在哪

| 结论 | 位置 |
| :--- | :--- |
| **本周固件单独烧录 + 5 Hz 连续上传 233 s**：`WHO_AM_I: 0x90`、`STATS: ok=223 fail=0 sensor_err=0`、DB 544 行、4 次 `STATS` 递增 | `evidence/week01/REAL_DEVICE_20261130.md`（附 `flash.log` / `serial_week01.log` / `flask.log` / `dashboard_20261130.png`） |
| VPS 数据面真实上云：板端 5 Hz → 本地 Flask → 平台 `POST /api/data` 201、`/api/me rows=290` | `evidence/week01/VPS_REAL_20261130.md`（附 `vps_flask_20261130.log` / `serial_vps_20261130.log` / `vps_page_live_20261130.png` / `vps_page_stale_20261130.png`） |
| VPS 数据面 39 条 201 | `week1_vps_upload/README_SUBMIT.md` §0.7 |
| 上传落库、`POST /api/upload` 200（更早一轮，2026-11-02） | 根 `README.md` §1「实机复验（2026-11-02）」 |

## 6. 与大纲的差距（不隐瞒）

- **Web 页面未上公网**：页面仍是局域网地址（`http://10.1.41.43:5000`），无域名 / TLS / 反代。
  已上公网的是**数据面**（板端 → 本地 Flask → VPS 平台 `/api/data`），不是网页本身。
  平台侧边界已实测：该账号只提供 `/api/login`、`/api/data`、`/api/me` 三个 JSON 接口，
  `/`、`/dashboard`、`/static`、`/docs` 全 404，22 端口是 OpenSSH 但非该账号可登录
  →「把网页部署到这台 VPS」在本套平台账号下无法完成，需另给 SSH 或改用其它宿主。
- **无域名/证书/备案**：因此没有 HTTPS，页面为明文 HTTP。

> 已补齐（原「本周固件本轮未单独烧录」一条已于 2026-11-30 消除）：
> 直接烧 `week1_periodic_upload/esp32_firmware`（工程名 `qma6100_wifi_upload`，产物 925,568 B），
> 连续运行 233 s，`STATS: ok=223 fail=0`，四源（串口 / Flask 日志 / SQLite / 浏览器截图）逐条对照一致，
> 见 `evidence/week01/REAL_DEVICE_20261130.md`。

---
**复现所需**：ESP32-S3-EYE（OV2640 + QMA6100P）、同网段 PC、ESP-IDF v5.4.4。
