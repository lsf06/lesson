# 第1周 提交说明：周期性传感采集与 Web 展示

> 目录：`week1_periodic_upload/` ｜ 版本：`v1.0-final` ｜ 文档更新：2026-11-27
> 证据等级：**A（代码 + 实机链路）**，但**本周固件本轮未单独烧录**，实机数据来自
> `week1_vps_upload/` 同款板子与后续周的固件，口径差异见 §6。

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
| 上传落库、`POST /api/upload` 200、`accelerometer id=37` | 根 `README.md` §1「实机复验（2026-11-02）」 |
| VPS 数据面 39 条 201 | `week1_vps_upload/README_SUBMIT.md` §0.7 |

## 6. 与大纲的差距（不隐瞒）

- **本周固件本轮未单独烧录**：2026-11-02 的实机验证跑的是第7周固件的"请求触发上传"，
  不是本目录的 5 Hz 周期固件。补证方式：烧本目录固件跑 60 s，看串口 `STATS: ok/fail` 计数。
- **Web 未上公网**：页面仍是局域网地址，无域名/TLS/反代；只有数据面上过 VPS。

---
**复现所需**：ESP32-S3-EYE（OV2640 + QMA6100P）、同网段 PC、ESP-IDF v5.4.4。
