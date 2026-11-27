149: │   🔴 已取消 / ⚪ 待机    │
159: | **3** | 再次按下 GPIO0 (BOOT) 键 | `POST /api/cancel` | `IDLE` | **白** `0xFFFF`（按下立即） | 🔴 红点「按键: 已取消」 |
160: | **4** | 服务端不可达，ACK 超时（5 s） | 无（TCP 连接失败） | `CANCELLED` | **黄** `0xFFE0`（超时后） | 不变（服务端无记录，页面无从刷新） |
165: > 2. **黄色 ≠ 用户取消**：用户主动取消时固件立刻变白（`IDLE`）并 POST `/api/cancel`；`CANCELLED` 状态只出现在 **ACK 超时**（`main.c:688-693`）。此时服务端根本没收到这次事件，`trigger_events` 里**不会**有这条记录，`cancelled_at` 也不会被写。
171: | `IDLE` | 无事件 | **白** `0xFFFF` | 上电默认 / 用户取消后 |
174: | `CANCELLED` | ACK 超时（5 s 无响应） | **黄** `0xFFE0` | 仅"断网/服务端不可达"；用户主动取消**不会**进入此状态 |
176: > 网页上的角标颜色是另一套语义（`index.html` CSS）：`IDLE` 灰 `#8b949e`、`LOCAL_TRIGGERED` 橙 `#d2991d` 闪烁、`REMOTE_ACKED` 绿 `#3fb950` 发光、`CANCELLED` 红 `#f85149`。因服务端在同一请求内就 ACK，橙色几乎不可能在网页上被看到。
188: | 10:03:07 | 124.7 s | `CANCEL: HTTP open failed: ESP_ERR_HTTP_CONNECT (0x7002)` | 白 | 取消请求**未到达**服务端 |
194: | event_id | status | created_at | acknowledged_at | cancelled_at | 判定 |
196: | `20261102_100240_8E4C` | `REMOTE_ACKED` | 10:02:40 | 10:02:40 | `NULL` | ✅ 正确：取消请求因服务端已停未到达，`cancelled_at` 本就不该有值 |
199: > **取消路径的取证需要服务端在线**：再跑一次 30 秒即可——按 BOOT（白→红→绿）→ 立刻再按（→白）→ `flask.log` 出现 `Cancel: event_id=... rows_affected=1`，DB 该行变为 `CANCELLED` 且 `cancelled_at` 非空（与 2026-09-30 的历史记录一致）。
210: | `POST` | `/api/cancel` | ESP32 按键取消 | `{"event_id":"..."}` |
345: | 🔊 TTS 播报 | 后端回复自动朗读，支持中途取消 |
381: ## 第6周：任务取消与结果隔离 (Voice Interaction)
390: | **任务取消** | /api/cancel_nlp 端点 + active_task 状态机 | 停止按钮 + 语音取消关键词 | 用户可随时中断正在执行的任务 |
391: | **结果隔离** | _build_resp() 检查 task_state | stale/cancelled 处理分支 | 旧请求的结果不会覆盖新请求的展示 |
392: | **延迟注入开关** | ENABLE_SLOW_INJECTION 硬编码开关 | - | 用于测试中途取消，模拟10秒慢采集 |
395: ### 2. 取消机制状态机
411: |cancelled | |completed | |  idle    |
421: | 中途取消 | 发送采集请求 → 点击停止 | 任务被取消 |
423: | 语音取消 | 请求采集 → 说"停止" | 任务被取消 |
431: | POST | /api/cancel_nlp | 取消当前任务 |
785: | 网络连接 | network | 🌐 | 30s | WiFi connected |
1117: | ⏰ 稍后(30s) | 写入 `event_snooze_<rid>` 偏好，30 秒过期 |
1183: #### 场景 3：稍后 30s / 5min
1187: | ⏰ 稍后(30s) | `event_snooze_<id> = snooze`，`expires_at` = now + 30s | 30 秒后自动过期 |
1354: | **环形缓冲区** | `CACHE_QUEUE_SIZE=90`，`cache_record_t` 结构体存储 ax/ay/az/device_time；90 条 @1 Hz ≈ 90~100 s 离线窗口（约 8 KB RAM）。**必须大于服务端 `recovered` 判定阈值 30 s**，否则记录会被环形覆盖、补传时 `delay` 全部 < 30 s，被误标为 `live` |
1380: - [x] 环形缓冲区缓存最多 90 条离线数据（≈90 s，覆盖服务端 30 s 的 `recovered` 判定阈值）
1416: | 34 | 10:38:17 | 10:38:48 | **31 s** | `recovered` | 刚好越过 30 s 阈值 |
1417: | 35 | 10:38:21 | 10:38:48 | 27 s | `live` | ≤30 s，按 `app.py:359-363` 仍算 `live` |
1420: **结论**：23 条缓存 = **19 条 `recovered`（delay 31–92 s）+ 4 条 `live`（delay 17–27 s）**，与服务端"`delay > 30 s` 才判 recovered"的规则完全吻合（不是丢数据）；`/api/sensor_history?count=60` 返回同样的 `delivery_status / original_ts / retransmit_ts`，前端数据表可直接标出「📦 补传」。修复发射功率后未再出现 BOD，入队 23 条、出队 23 条，无丢失。