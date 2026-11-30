# 第6周：取消/迟到隔离修复与浏览器实测（2026-11-30）

> 本轮用无头 Chrome（CDP，无 playwright）在真实页面上跑「文字入口时延 ×6 + 慢意图 ×3 + 取消 + 被新任务顶替 + 语音 shim」用例。
> 过程中暴露并修复了 **3 个真缺陷**；以下所有数字都来自修复后的复跑（`evidence/week06/report.md` 为最新一次）。

## 1. 修掉的三个缺陷

### 1.1 服务端死锁（最严重）

- 现象：点“停止”取消后，`/api/nlp` **永久不返回**（实测取消后 6 s 超时），后续任何自然语言请求都挂起。
- 根因：`_cancel_collection()` 的调用点在 `with task_lock:` 内直接 `return`，而该函数内部又 `with task_lock:`；
  `tasking.Lock` 不可重入 → 请求线程自我死锁并**永久持锁**。
- 修复：`week6_voice_interaction/server/app.py` 与 `week13_14_15_edge_inference/server/app.py` 的
  `task_lock = threading.Lock()` → `threading.RLock()`（同线程可重入，语义不变）。
- 复验：断言「取消后 /api/nlp 仍可用」由 BLOCKED 变 **PASS**（正常返回）。

### 1.2 前端迟到结果泄漏

- 现象：取消后 10 s，服务端的“设备无响应/采集失败”仍被渲染进聊天区并改状态（取消本该隔离）。
- 根因：`sendNlp()` 的 `fetch('/api/nlp').then(...)` 没有“代次”判断，只认服务端返回的 `task_state==='cancelled'`。
- 修复：`week6.../templates/index.html` 增加 `taskGeneration` 令牌——提交时取 `myGen`，取消或新任务开始时递增；
  迟到响应一律丢弃并记 `late_cancelled` / `stale_ignored` 埋点（区分“用户取消”与“被新任务顶替”）。
- 复验：断言「取消后没有渲染采集成功 / 没触发 TTS / 没 task_complete 埋点 / 迟到结果被丢弃」全 **PASS**。

### 1.3 dev server 单线程导致页面假离线

- 现象：慢意图 10 s 期间，页面每 200 ms 的 `/api/latest` 轮询报 `Fetch error: Failed to fetch`，状态灯闪 OFFLINE。
- 根因：`app.run(...)` 未开 `threaded=True`，Flask dev server 单线程被 10 s 的 `/api/nlp` 独占。
- 修复：`app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)`。
- 复验：取消场景 JS 控制台错误由 FAIL 变 **PASS（0 条）**。

## 2. 修复后的复跑结果（21/22 断言 PASS）

| 指标 | n | 中位 | 最小 | 最大 |
|---|---|---|---|---|
| 回车→首次反馈（快速意图，真实 HTTP） | 6 | **8 ms** | 4.5 | 14.4 |
| 回车→任务完成（快速意图） | 6 | 8 ms | 4.5 | 14.4 |
| 回车→首次反馈（慢意图/采集，服务端 10 s 轮询，无设备） | 3 | **10154.5 ms** | 10135 | 10173.9 |
| 回车→任务完成（慢意图） | 3 | 10154.5 ms | 10135 | 10173.9 |
| 浏览器侧 HTTP 往返 `/api/nlp` | 6 | 2.5 ms | 2.1 | 2.8 |
| 语音入口（**SpeechRecognition 为注入 shim**，仅前端状态机） | 1 | 5 ms | — | — |

> 口径：全部用页面内 `performance.now()` 同一时间轴；`t_enter` 由 document 捕获阶段 keydown 记录。
> 慢意图 10.15 s = 服务端轮询 20×0.5 s 后返回“设备无响应”，**不是**页面卡顿。
> 语音入口那一行**不能**当语音识别时延：headless 无麦克风，识别器是注入的 shim，已在断言与报告里标注。

截图：`01_text_latency_chat.png`（时延面板 + 聊天区）、`02_cancel_state.png`（取消后状态）、`03_voice_path_shim.png`（语音 shim 路径）。
埋点 diff：`page_instrumentation.diff`（15 行 `uiPerfMark` + 本次 generation token 修复）。

## 3. 剩下 1 条 FAIL 是**用例断言**的问题，不是产品问题（如实记录）

- 失败断言：「旧任务的迟到结果没有出现在聊天区」。
- 原因：该断言在**整段聊天记录**里搜 `已等待 10 秒` 字样，把**更早的、合法的**慢意图超时消息（`..._9C713A`，取消之前就正常返回了）也当成“迟到结果”。
- 事实：被后发任务顶替的那个采集任务**没有**渲染任何结果；新任务的回复正常显示；`stale_ignored` 埋点已出现。
- 结论：**不修改产品代码去迎合断言**；断言需要改成“比较取消/顶替前后的消息增量”，属测试工具改进项。

## 4. 仍未验证（外部条件）

- 真实语音识别时延：需要带麦克风的真实 Chrome 会话（headless 只能跑 shim）。
- 真机下“取消后立刻重新采集”的端到端：需要板子在线且服务端跑在 5000（本轮板子在跑第13/15周固件，可用；只是没有把第6周页面与真机联调）。
- 第16周“用户是否看得懂取消/超时”的可用性结论：需真人测试。
