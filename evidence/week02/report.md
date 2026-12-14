# 用例证据：第2周 采集请求状态链（已提交 / 设备接收 / 完成 或 超时）

- 用例 ID：`week02_request_collection`
- 结论：**PASS**（断言 11 条，失败 0 条）
- 运行开始：2026-12-14T08:55:40.289Z（耗时 5.6 s）
- 被测地址：http://127.0.0.1:5002/
- 服务进程：python -u -c "import app; app.app.run(...port=5002)" (PID 46008)
- 浏览器：Chrome/154.0.8037.58 (headless=new, CDP)
- 窗口：1440x1000
- 设备条件：本机没有连接 ESP32-S3-EYE，没有任何进程会 GET /api/pending_request，因此状态链预期停在「超时」
- 数据来源：请求行是本用例通过真实按钮点击新建的；页面其余数值来自库内既有数据（本次运行前库为空）

## 断言结果

| # | 断言 | 结果 | 证据 / 详情 |
| :-- | :-- | :-- | :-- |
| 1 | 页面真实渲染（canvas + 可见文本） | PASS | innerText 长度=335 |
| 2 | 状态文案出现「已提交: <request_id 后 13 位>」 | PASS | 已提交: 165540_A7FADE |
| 3 | 状态样式为 pending（等待板子） | PASS | class=req-status pending |
| 4 | 后端返回新 request_id（PENDING） | PASS | request_id=20261214_165540_A7FADE status=PENDING |
| 5 | 新 request_id 出现在 DOM 状态条里（后 13 位） | PASS | DOM=已提交: 165540_A7FADE \| 期望包含 165540_A7FADE |
| 6 | 状态链走到终态（完成 或 超时），没有卡在等待 | PASS | 终态=⏰ 超时 (5s) |
| 7 | 无设备时页面显示超时而非伪造成「完成」 | PASS | ⏰ 超时 (5s) (class=req-status timeout) |
| 8 | 轮询接口返回的也是 PENDING/TIMEOUT（没有假的 COMPLETED） | PASS | 最后一次 /api/request_status = {"ax":null,"ay":null,"az":null,"completed_at":null,"created_at":"2026-12-14 16:55:40","device_id":"group01_esp32s3eye","device_time":null,"request_id":"20261214_165540_A7FADE","status":"PENDING"} |
| 9 | 数据库里能查到本次请求行 | PASS | {"request_id":"20261214_165540_A7FADE","status":"PENDING","created_at":"2026-12-14 16:55:40","completed_at":null} |
| 10 | 该请求在库里没有 COMPLETED（本机无设备上报） | PASS | db.status=PENDING |
| 11 | 全程无 JS 控制台错误 | PASS | 0 条 |

## 指标 / 时延

| 指标 | 值 | 备注 |
| :-- | :-- | :-- |
| 点击→已提交 时延 | 178 ms |  |
| 点击→终态 总耗时 | 5382 ms | 终态=⏰ 超时 (5s) |

## 截图 / 状态图

- `evidence/week02/01_submitted.png`（55836 B）
- `evidence/week02/02_final_state.png`（61781 B）
- `evidence/week02/03_state_diagram.svg` — 状态机**成图**（2026-12-14 补，按 `app.py` 现有代码手绘）：
  PENDING → RECEIVED → COMPLETED，以及 CANCELLED / TIMEOUT / EXPIRED 三条旁支与"终态之后"的处理规则。
  说明：本用例被测的是 week2 独立服务（`REQUEST_TIMEOUT_S=5`），所以截图里是「⏰ 超时 (5s)」；
  第13–15周合并服务是 40 s，两者不是一个服务，别混用。

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +219 ms | 2026-12-14T08:55:40.508Z | 点击 #req-btn | 真实 Input.dispatchMouseEvent |
| +399 ms | 2026-12-14T08:55:40.688Z | 状态变为「已提交」 | 178 ms: 已提交: 165540_A7FADE [req-status pending] |
| +509 ms | 2026-12-14T08:55:40.798Z | POST /api/request_collection 返回 | {"created_at":"2026-12-14 16:55:40","device_id":"group01_esp32s3eye","request_id":"20261214_165540_A7FADE","status":"PENDING"} |
| +5402 ms | 2026-12-14T08:55:45.691Z | 状态终态 | ⏰ 超时 (5s) [req-status timeout] |

## 说明 / 数据来源标注

- 本机没有 ESP32 在轮询 /api/pending_request，所以「设备接收」「完成」两态无法在真机条件下出现；页面如实显示「⏰ 超时」，这不是界面缺陷。
- 数据库该行为 PENDING/TIMEOUT（见 db_snapshot.json），可以交叉证明页面没有伪造完成态。
