# 用例证据：第13-15周 按键反馈（水位线禁冒充 + 查看者回应，C10 迁移自第3周）

- 用例 ID：`week13_trigger_feedback`
- 结论：**PASS**（断言 21 条，失败 0 条）
- 运行开始：2026-12-17T05:54:01.841Z（耗时 11.1 s）
- 被测地址：http://127.0.0.1:5014/
- 服务进程：python -u -c "import app; app.app.run(...port=5014)" (PID 39640)
- 浏览器：Chrome/154.0.8037.58 (headless=new, CDP)
- 窗口：1440x1000
- 被测能力：大纲第3周当堂验证「无远端接收证据时不得显示"对方已收到"」
- 被测入口：页面 #trigger-text 轮询 /api/trigger_status?since=...
- 按键：本用例不按物理键（只能人按）。用 HTTP POST /api/trigger 造事件验证渲染逻辑
- 真机证据：evidence/week3/facts_*.json + 串口 LOCAL_TRIGGERED / TRIGGER HTTP 503 日志
- 未覆盖：板子按键物理通路（需人操作）；跨重启的历史事件归属判定

## 断言结果

| # | 断言 | 结果 | 证据 / 详情 |
| :-- | :-- | :-- | :-- |
| 1 | A 页面打开时不显示「远端已确认」（历史事件不能冒充本次结果） | PASS | 按键: 待机（无远端证据） |
| 2 | A 页面显示「待机（无远端证据）」 | PASS | 按键: 待机（无远端证据） |
| 3 | A 历史事件被降级为「上次」小字，且带时间戳（能与本次区分） | PASS | 上次: 已取消 13:46:26 |
| 4 | B 新事件入库成功（POST /api/trigger 回了 ack） | PASS | {"ack":true,"event_id":"UITEST486844698"} |
| 5 | B 页面转为「远端已确认」（有证据时才宣称已收到） | PASS | 按键: 远端已确认 |
| 6 | B 标注改为「本次」并带时间戳 | PASS | 本次: 13:54:04 |
| 7 | C 静止后仍保持该事件的确认态（不因暂时无新事件而回退成待机） | PASS | 按键: 远端已确认 |
| 8 | D 页面显示的新事件确实在库中（不是前端凭空造的） | PASS | {"event_id":"UITEST486844698","status":"REMOTE_ACKED","created_at":"2026-12-17 13:54:04"} |
| 9 | E 首轮（不带 since）返回 server_now，供前端建立会话水位线 | PASS | server_now=2026-12-17 13:54:09 |
| 10 | E since 指向未来时 has_event=false（水位线生效，不会返回旧事件） | PASS | {"acknowledged_at":"","cancelled_at":"","created_at":"","device_id":"","event_id":"","has_event":false,"is_history":false,"responded_at":"","server_now":"2026-12-17 13:54:09","since":"2099-01-01 00:00:00","status":"IDLE","viewer_action":"","watermark":""} |
| 11 | E since 等于该事件自身时间时不再返回它（严格大于，避免同一条反复触发） | PASS | since=2026-12-17 13:54:04 has_event=false |
| 12 | F 有本次事件时查看者三个按钮都可用（我来处理/本次忽略/取消求助） | PASS | {"ack":{"disabled":false},"ignore":{"disabled":false},"cancel":{"disabled":false}} |
| 13 | F1 页面显示「对方已回应」（查看者的回应能回到佩戴者那一侧） | PASS | 按键: 对方已回应 13:54:09 |
| 14 | F1 库中状态变为 RESPONDED 且留了回应时间戳（不是只在页面上改字） | PASS | {"event_id":"UITEST486844698","status":"RESPONDED","responded_at":"2026-12-17 13:54:09","viewer_action":"viewer_acknowledged"} |
| 15 | F1 回应动作被记录（viewer_acknowledged） | PASS | viewer_acknowledged |
| 16 | F2 重复回应是幂等的（状态不变、时间戳不被刷新） | PASS | {"before":"2026-12-17 13:54:09","after":"2026-12-17 13:54:09"} |
| 17 | F3 查看者能取消这次求助（status→CANCELLED） | PASS | {"code":200,"body":{"changed":true,"event_id":"UITESTV86851254","ok":true,"prev_status":"REMOTE_ACKED","responded_at":"2026-12-17 13:54:12","status":"CANCELLED","viewer_action":"viewer_cancelled"}} |
| 18 | F3 已取消的事件不能被查看者复活（409 already_cancelled） | PASS | {"code":409,"body":{"cancelled_at":null,"error":"already_cancelled","event_id":"UITESTV86851254","ok":false,"status":"CANCELLED"}} |
| 19 | F4 非法动作返回 400 并列出允许值（便于前端/排错定位） | PASS | {"code":400,"body":{"allowed":["ACK_BY_VIEWER","CANCEL_BY_VIEWER","IGNORE"],"error":"unsupported action","ok":false}} |
| 20 | F4 不存在的事件返回 404 event_not_found（与状态冲突 409 区分开） | PASS | {"code":404,"body":{"error":"event_not_found","event_id":"definitely_not_exist_zzz","ok":false}} |
| 21 | F5 查看者历史列表能查到该事件及其回应时间（可核对，不是只靠页面文案） | PASS | {"acknowledged_at":"2026-12-17 13:54:04","cancelled_at":null,"created_at":"2026-12-17 13:54:04","device_id":"group01_esp32s3eye","event_id":"UITEST486844698","responded_at":"2026-12-17 13:54:09","status":"RESPONDED","viewer_action":"viewer_acknowledged"} |

## 截图

- `evidence/week13_trigger_ui/01_trigger_feedback.png`（83736 B）
- `evidence/week13_trigger_ui/02_viewer_respond.png`（84422 B）

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +2857 ms | 2026-12-17T05:54:04.698Z | A 页面初始状态 | {"text":"按键: 待机（无远端证据）","last":"上次: 已取消 13:46:26","db_latest":{"event_id":"UITESTV86386720","status":"CANCELLED","created_at":"2026-12-17 13:46:26"}} |
| +4876 ms | 2026-12-17T05:54:06.717Z | B 新事件到达 | {"eid":"UITEST486844698","post":{"ack":true,"event_id":"UITEST486844698"},"text":"按键: 远端已确认","last":"本次: 13:54:04"} |
| +7889 ms | 2026-12-17T05:54:09.730Z | C 静止 3s 后 | 按键: 远端已确认 |
| +9357 ms | 2026-12-17T05:54:11.198Z | F1 查看者点「我来处理」 | {"text":"按键: 对方已回应 13:54:09","note":"已处理：对方已回应 13:54:09","db":{"event_id":"UITEST486844698","status":"RESPONDED","responded_at":"2026-12-17 13:54:09","viewer_action":"viewer_acknowledged"}} |

## 说明 / 数据来源标注

- 本用例**不按物理按键**：按键只能人按。B/C 段用 HTTP POST /api/trigger 造事件，payload 与固件 main.c 的 trigger_http_task 一致，只验证渲染逻辑。
- 真按键证据（板子按下 → 串口 LOCAL_TRIGGERED → POST 503 → 库中无记录 → 页面不冒充）见 evidence/week3/facts_linkdown_*.json 与 WEEK03_*.md。
- 这条用例是为 2026-12-15 修的真实缺陷立的回归：修复前 A 段必然 FAIL（页面会拿旧事件的「远端已确认」冒充本次结果）。
- F 段是 2026-12-16 补的：大纲第3周要求四段链路「触发—本地反馈—远端显示—回应/取消」，此前缺最后一段。F 段验证查看者能回应、能取消、已取消不可复活、重复点击幂等。
