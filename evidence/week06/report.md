# 用例证据：第6周 文字入口时延实测（>=5 次）+ 取消后迟到结果隔离

- 用例 ID：`week06_voice_latency`
- 结论：**PASS**（断言 22 条，失败 0 条）
- 运行开始：2026-12-14T02:33:13.852Z（耗时 75.2 s）
- 被测地址：http://127.0.0.1:5006/
- 服务进程：python -u -c "import app; app.app.run(...port=5006)" (PID 40596)
- 浏览器：Chrome/154.0.8037.58 (headless=new, CDP)
- 窗口：1440x1000
- 被测路径：文字输入框 #nlp-input -> 回车 -> POST /api/nlp（页面自身状态机，未改业务逻辑）
- 页面埋点：模板新增 15 行 uiPerfMark 埋点（performance.now 时间轴），业务逻辑 0 改动
- TTS：headless 无声卡。真实链路是 POST /api/tts → new Audio(url).play()，shim 包一层 Audio 统计「真正播放次数」，同时统计 speechSynthesis 回退路径（2026-12-09 修正：原 shim 只统计 speechSynthesis，导致次数恒为 0）
- 设备条件：本机没有 ESP32，采集类意图会走满服务端 10s 轮询后返回「设备无响应」

## 断言结果

| # | 断言 | 结果 | 证据 / 详情 |
| :-- | :-- | :-- | :-- |
| 1 | 页面真实渲染（文字输入框 / 语音按钮 / 聊天区齐全） | PASS | innerText 长度=480 |
| 2 | 快速意图（查询）6 次都拿到「首次反馈 + 任务完成」两个测点 | PASS | [[1410.9,1410.9],[544.5,544.5],[1523.2,1523.2],[426.1,426.2],[1408.5,1408.5],[565.3,565.3]] |
| 3 | 慢意图（采集）3 次都记录到完整测点 | PASS | [11812.9,11120.4,12448.4] |
| 4 | 无设备时采集类回复是「设备无响应」而不是伪造成功 | PASS | ["chat-msg error \| ⏰ 设备无响应，采集失败。\n　request_","chat-msg error \| ⏰ 设备无响应，采集失败。\n　request_","chat-msg error \| ⏰ 设备无响应，采集失败。\n　request_"] |
| 5 | (a) 首次反馈：快速意图 6 次样本中位数 < 1000ms（本机 localhost） | PASS | 中位=986.9ms |
| 6 | (b) 任务完成：慢意图 3 次样本中位数 >= 9000ms（服务端 10s 轮询未连设备） | PASS | 中位=11812.9ms |
| 7 | 取消后页面出现「已取消」提示 | PASS | chat-msg user \| 🙋 帮我采集一次 \| chat-msg error \| ⏹ 已取消 — 回到空闲状态 |
| 8 | 取消后本轮没有被渲染出「采集成功」 | PASS | 本轮新增消息=chat-msg user \| 🙋 帮我采集一次 chat-msg error \| ⏹ 已取消 — 回到空闲状态 |
| 9 | 取消后 TTS 没有被迟到结果触发（speak 调用数未增加） | PASS | cancel 前 0 次，13s 后 0 次 |
| 10 | 取消后 #stop-btn 回到 disabled（前端状态机回到空闲） | PASS | stop-btn.disabled=true |
| 11 | 取消路径下没有 task_complete 埋点（任务没有被当成完成） | PASS | ["submit","cancel_click","late_cancelled"] |
| 12 | 取消场景无 JS 控制台错误 | PASS | [] |
| 13 | 取消后服务端 /api/nlp 仍可用（未死锁） | PASS | 正常返回 |
| 14 | 「迟到结果到达后被丢弃」端到端可验证（需要服务端把迟到结果正常返回） | PASS | 埋点 ["submit","cancel_click","late_cancelled"] |
| 15 | 被后发任务顶替的旧任务返回 stale 并被忽略（埋点 stale_ignored） | PASS | ["submit","submit","first_response","task_complete","stale_ignored"] |
| 16 | 旧任务的迟到结果没有出现在聊天区（只看第二个任务之后新增的消息） | PASS | 新增消息=chat-msg user \| 🙋 查看最新数据 chat-msg bot \| 📭 设备 group01_esp32s3eye 暂无数据。 |
| 17 | 新任务的回复正常渲染 | PASS | 待 10 秒，设备 group01_esp32s3eye 未上报新数据。请确认硬件在线。 chat-msg user \| 🙋 帮我采集一次 chat-msg error \| ⏹ 已取消 — 回到空闲状态 chat-msg user \| 🙋 帮我采集一次 chat-msg user \| 🙋 查看最新数据 chat-msg bot \| 📭 设备 group01_esp32s3eye 暂无数据。 |
| 18 | 整个 stale 场景只播放了 1 次 TTS（只播新任务回复） | PASS | speak 次数=1（服务端 /api/tts 调用 1 次，真正播放 1 次，回退 speechSynthesis 0 次） |
| 19 | 语音路径已注入 SpeechRecognition shim（headless 无麦克风） | PASS | SpeechRecognition 是注入的 shim（headless 无麦克风），本段时延只代表前端状态机 |
| 20 | 语音入口能走完 识别->提交->完成 状态机 | PASS | ["submit","first_response","task_complete"] |
| 21 | 语音识别结果进入聊天区（用户消息） | PASS | ["chat-msg bot \| 👋 你好！可以试试：\n• \"查看最新数据\"\n• \"重新采集一次\"","chat-msg user \| 🙋 查看最新数据","chat-msg bot \| 📭 设备 group01_esp32s3eye 暂无数据。"] |
| 22 | 真实 HTTP 往返能取到 200 + completed 响应 | PASS | [{"s":200,"ts":"completed","ms":153.49},{"s":200,"ts":"completed","ms":348.69},{"s":200,"ts":"completed","ms":138.78}] |

## 指标 / 时延

| 指标 | 值 | 备注 |
| :-- | :-- | :-- |
| (a) 首次反馈 · 快速意图 | n=6 中位 986.9 / 最小 426.1 / 最大 1523.2 ms | 样本=[426.1,544.5,565.3,1408.5,1410.9,1523.2] |
| (b) 任务完成 · 快速意图 | n=6 中位 986.9 / 最小 426.2 / 最大 1523.2 ms | 样本=[426.2,544.5,565.3,1408.5,1410.9,1523.2] |
| (a) 首次反馈 · 慢意图(采集) | n=3 中位 11812.9 / 最小 11120.4 / 最大 12448.4 ms | 样本=[11120.4,11812.9,12448.4] |
| (b) 任务完成 · 慢意图(采集) | n=3 中位 11812.9 / 最小 11120.4 / 最大 12448.4 ms | 样本=[11120.4,11812.9,12448.4] |
| 浏览器侧 HTTP 往返 /api/nlp（Network.loadingFinished） | n=6 中位 985.6 / 最小 425.2 / 最大 1522.1 ms | 样本=[425.2,543.7,563.8,1407.3,1408.7,1522.1] |
| (语音 shim) 提交->首次反馈 | 341.1 ms | 识别器为 shim，仅代表前端状态机 |
| (语音 shim) 提交->任务完成 | 341.1 ms | 识别器为 shim，仅代表前端状态机 |
| 真实 HTTP 往返 /api/nlp（Python 客户端，含服务端处理） | n=3 中位 153.5 / 最小 138.8 / 最大 348.7 ms | ["📭 设备 group01_esp32s3eye 暂无数据。","📭 设备 group01_esp32s3eye 暂无数据。","📭 设备 group01_esp32s3eye 暂无数据。"] |

## 截图

- `evidence/week06/01_text_latency_chat.png`（65483 B）
- `evidence/week06/02_cancel_state.png`（59366 B）
- `evidence/week06/03_voice_path_shim.png`（60924 B）

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +1691 ms | 2026-12-14T02:33:15.543Z | 文字查询 #1 | 首次反馈=1410.9ms 完成=1410.9ms HTTP=1408.7ms |
| +2308 ms | 2026-12-14T02:33:16.160Z | 文字查询 #2 | 首次反馈=544.5ms 完成=544.5ms HTTP=543.7ms |
| +3881 ms | 2026-12-14T02:33:17.733Z | 文字查询 #3 | 首次反馈=1523.2ms 完成=1523.2ms HTTP=1522.1ms |
| +4365 ms | 2026-12-14T02:33:18.217Z | 文字查询 #4 | 首次反馈=426.1ms 完成=426.2ms HTTP=425.2ms |
| +5844 ms | 2026-12-14T02:33:19.696Z | 文字查询 #5 | 首次反馈=1408.5ms 完成=1408.5ms HTTP=1407.3ms |
| +6482 ms | 2026-12-14T02:33:20.334Z | 文字查询 #6 | 首次反馈=565.3ms 完成=565.3ms HTTP=563.8ms |
| +18387 ms | 2026-12-14T02:33:32.239Z | 文字采集 #1 | 首次反馈=11812.9ms 完成=11812.9ms |
| +29542 ms | 2026-12-14T02:33:43.394Z | 文字采集 #2 | 首次反馈=11120.4ms 完成=11120.4ms |
| +42065 ms | 2026-12-14T02:33:55.917Z | 文字采集 #3 | 首次反馈=12448.4ms 完成=12448.4ms |
| +43575 ms | 2026-12-14T02:33:57.427Z | 点击 #stop-btn 取消 | +1241ms 后点击；页面出现取消文案 |
| +58429 ms | 2026-12-14T02:34:12.281Z | 取消后探测 /api/nlp | 6s 内正常返回 |
| +61627 ms | 2026-12-14T02:34:15.479Z | 长任务进行中提交第二个任务（查询） | 收到第二个任务的 task_complete 埋点；基线消息数=22 |
| +74349 ms | 2026-12-14T02:34:28.201Z | 语音入口（shim） | {"a_firstFeedbackMs":341.1,"b_taskCompleteMs":341.1,"marks":["submit","first_response","task_complete"],"chatText":["chat-msg bot \| 👋 你好！可以试试：\n• \"查看最新数据\"\n• \"重新采集一次\"","chat-msg user \| 🙋 查看最新数据","chat-msg bot \| 📭 设备 group01_esp32s3eye 暂无数据。"]} |

## 说明 / 数据来源标注

- 所有时延都用页面内 performance.now() 同一条时间轴计算；t_enter 由 document 捕获阶段 keydown 监听记录，早于页面内联 onkeydown 处理。
- (a) 首次反馈 = /api/nlp 响应到达（等价页面 firstFeedbackTime）；(b) 任务完成 = 回复已 addChatMsg 进聊天区、TTS 已发起（等价页面 taskCompleteTime）。
- 语音入口那段用的是注入的 SpeechRecognition shim（headless 无麦克风/无语音识别），所以那两个数字只代表**前端状态机**时延，不是语音识别时延。真实识别时延需人工在带麦克风的 Chrome 里复测（步骤见 tools/ui_evidence/README.md）。
- TTS 同样用 shim 记录（headless 无音频输出），只影响「正在播报」字样，不影响测点。
- 聊天区里的数据（AX/AY/AZ、设备时间）来自库内 2026-09-30 的历史批次，不是本次实测。
- 页面埋点仅为 15 行 uiPerfMark，diff 见 evidence/week06/page_instrumentation.diff。
