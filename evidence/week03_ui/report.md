# 用例证据：第3周 按键反馈（无远端证据不得宣称已收到 + 有证据才显示已确认）

- 用例 ID：`week03_trigger_feedback`
- 结论：**PASS**（断言 11 条，失败 0 条）
- 运行开始：2026-12-15T12:09:47.056Z（耗时 7.9 s）
- 被测地址：http://127.0.0.1:5003/
- 服务进程：python -u -c "import app; app.app.run(...port=5003)" (PID 32756)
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
| 3 | A 历史事件被降级为「上次」小字，且带时间戳（能与本次区分） | PASS | 上次: 远端已确认 19:39:12 |
| 4 | B 新事件入库成功（POST /api/trigger 回了 ack） | PASS | {"ack":true,"event_id":"UITEST336589811"} |
| 5 | B 页面转为「远端已确认」（有证据时才宣称已收到） | PASS | 按键: 远端已确认 |
| 6 | B 标注改为「本次」并带时间戳 | PASS | 本次: 20:09:49 |
| 7 | C 静止后仍保持该事件的确认态（不因暂时无新事件而回退成待机） | PASS | 按键: 远端已确认 |
| 8 | D 页面显示的新事件确实在库中（不是前端凭空造的） | PASS | {"event_id":"UITEST336589811","status":"REMOTE_ACKED","created_at":"2026-12-15 20:09:49"} |
| 9 | E 首轮（不带 since）返回 server_now，供前端建立会话水位线 | PASS | server_now=2026-12-15 20:09:54 |
| 10 | E since 指向未来时 has_event=false（水位线生效，不会返回旧事件） | PASS | {"acknowledged_at":"","cancelled_at":"","created_at":"","device_id":"","event_id":"","has_event":false,"server_now":"2026-12-15 20:09:54","since":"2099-01-01 00:00:00","status":"IDLE","watermark":""} |
| 11 | E since 等于该事件自身时间时不再返回它（严格大于，避免同一条反复触发） | PASS | since=2026-12-15 20:09:49 has_event=false |

## 截图

- `evidence/week03_ui/01_trigger_feedback.png`（60960 B）

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +2755 ms | 2026-12-15T12:09:49.811Z | A 页面初始状态 | {"text":"按键: 待机（无远端证据）","last":"上次: 远端已确认 19:39:12","db_latest":{"event_id":"UITEST334752877","status":"REMOTE_ACKED","created_at":"2026-12-15 19:39:12"}} |
| +4769 ms | 2026-12-15T12:09:51.825Z | B 新事件到达 | {"eid":"UITEST336589811","post":{"ack":true,"event_id":"UITEST336589811"},"text":"按键: 远端已确认","last":"本次: 20:09:49"} |
| +7775 ms | 2026-12-15T12:09:54.831Z | C 静止 3s 后 | 按键: 远端已确认 |

## 说明 / 数据来源标注

- 本用例**不按物理按键**：按键只能人按。B/C 段用 HTTP POST /api/trigger 造事件，payload 与固件 main.c 的 trigger_http_task 一致，只验证渲染逻辑。
- 真按键证据（板子按下 → 串口 LOCAL_TRIGGERED → POST 503 → 库中无记录 → 页面不冒充）见 evidence/week3/facts_linkdown_*.json 与 WEEK03_*.md。
- 这条用例是为 2026-12-15 修的真实缺陷立的回归：修复前 A 段必然 FAIL（页面会拿旧事件的「远端已确认」冒充本次结果）。
