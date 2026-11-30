# 拍照请求闭环缺陷（P3 回归）修复与验证（2026-11-30）

## 1. 现象

第 13–15 周合并工程里，浏览器点“采集”后 ESP32 成功回传 JPEG、图片也落盘了，但对应的 `collection_requests` 行**一直停在 `RECEIVED`**，5 s 后被 `_check_timeouts()` 刷成 `TIMEOUT` —— 请求状态图、完成率、超时统计全部失真。

实测证据（修复前）：

| 请求 | 图片 | 状态 |
|---|---|---|
| `20261130_091217_83657A` | `capture_20261130_091217.jpg`（8,721 B，09:12:17 落盘） | 09:18 仍为 `RECEIVED`，`completed_at=NULL` |

## 2. 根因

- 第 7 周服务端**已有**该修复（`week7_image_capture/server/app.py:869-895`：图片落盘后把该设备最新一条未完成 `capture` 请求置 `COMPLETED`）。
- 合并到 `week13_14_15_edge_inference/server/app.py` 时**漏带**了这个分支；`week8/9/10/11/12` 同源拷贝也都没有。
- 固件 `CAPTURE_SERVER_URL = http://10.1.41.43:5000/api/capture_image` 不带 `request_id`，所以必须用「该设备最新一条未完成 capture 请求」回退匹配。

## 3. 修复

在 6 个服务端的 `/api/capture_image` 二进制分支里，落盘后补上（与 week7 一致）：

```python
rid = (request.args.get('request_id') or request.headers.get('X-Request-Id') or '').strip()
dev = (request.args.get('device_id') or 'group01_esp32s3eye').strip()
now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
# 有 request_id 精确匹配；否则回退到该设备最新一条 PENDING/RECEIVED 的 capture 请求
UPDATE collection_requests SET status='COMPLETED', completed_at=?
 WHERE request_id = (SELECT request_id FROM collection_requests
                     WHERE device_id=? AND action='capture' AND status IN ('PENDING','RECEIVED')
                     ORDER BY created_at DESC, rowid DESC LIMIT 1)
```

改动文件：`week13_14_15_edge_inference` / `week8_vision_feedback` / `week9_proactive_inquiry` / `week10_multi_source_state` / `week11_context_engine` / `week12_feedback_preferences` 的 `server/app.py`。

## 4. 验证

### 4.1 第13周（**真机**）

修复后重启服务端，用真板再采一次：

| 项 | 实测 |
|---|---|
| 触发 | `POST /api/capture_image`（浏览器通道），**1.54 s** 返回 `success=true, source=esp32_camera` |
| 新请求 | `20261130_091831_986B53` |
| 6 s 后（已超 5 s 超时阈值） | `status=COMPLETED`，`completed_at=2026-11-30 09:18:32` —— **不再被误判 TIMEOUT** |
| 日志 | `Capture: collection_requests COMPLETED (request_id=auto:latest_pending_capture, matched=1, ...)`（`evidence/week07/flask_capture_fix_20261130.log`） |

### 4.2 第 8–12 周（模拟 ESP32 上传，非真机，已标注）

把同一张**真机拍的 8,721 B JPEG** 以 `Content-Type: image/jpeg` POST 给各周服务端（副本目录、独立端口，不动原 DB），6.5 s 后查库：

| 周 | JPEG POST | 6.5 s 后状态 | 判定 |
|---|---|---|---|
| week8 | 200 | `COMPLETED` @ 09:24:22 | PASS |
| week9 | 200 | `COMPLETED` @ 09:24:44 | PASS |
| week10 | 200 | `COMPLETED` @ 09:24:53 | PASS |
| week11 | 200 | `COMPLETED` @ 09:25:02 | PASS |
| week12 | 200 | `COMPLETED` @ 09:25:12 | PASS |

原始结果：`capture_fix_verify_weeks9to12.json`（8 周的见正文表格与上文单测）。

## 5. 同批修复：requirements 缺 Pillow（部署级缺陷）

- 现象：`week1_vps_upload`、`week8`、`week9`、`week10`、`week11`、`week12`、`week13_14_15` 的 `app.py` 都 `from PIL import Image`，但 `requirements.txt` 只写了 flask/openai/python-dotenv/requests/opencv-python。
- 后果：按 requirements 在干净机器安装后，`/api/capture_image`、`/api/infer_image` 直接 500。本机因为已装 Pillow 才没暴露。
- 修复：7 个 `requirements.txt` 补 `Pillow>=9.0`（附注释说明用途）。

## 6. 回归检查

- 6 个 `app.py` 均 `python -m py_compile` 通过。
- 第13周真机复跑采集 + 请求闭环正常；其余周副本运行正常。
- 未改动任何接口签名/字段，前端无需联动。
