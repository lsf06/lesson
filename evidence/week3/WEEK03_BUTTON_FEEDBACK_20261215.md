# 第3周 收尾归档 —— 按键本地反馈与「无远端证据不得冒充已收到」

- 日期：2026-12-15
- 环境：ESP32-S3-EYE（`192.168.31.137`，MAC `94:a9:90:1c:6f:88`，COM4），本机 `192.168.31.214`
- 结论：**大纲第3周当堂验证两段均达成**，并顺手修掉一个真实的、可直接被判失分的产品缺陷。

---

## 一、大纲要求（原文）

> 断开外网后，本地仍能确认按键已触发；**无远端接收证据时不得显示"对方已收到"**

拆成两条可验证的能力：

| # | 能力 | 本仓库如何证明 |
|---|------|----------------|
| 1 | 按键在**本地**被确认（不依赖远端） | 板端 LCD 立即变红 + 串口 `LOCAL_TRIGGERED`，与 HTTP 结果无关 |
| 2 | 无远端证据时**不得**显示"对方已收到" | 页面 `#trigger-text` 实测只显示「待机（无远端证据）」 |

---

## 二、第一段：局域网通、远端 ACK（已达成）

真按键，真板子，真 Flask。

```
按下前页面: 按键: 已取消        事件: 20261102_140447_F991
按下后页面: 按键: 远端已确认    事件: 20261215_190451_3C91  REMOTE_ACKED
verdict: pressed_detected=true  remote_acked=true  valid=true
```

证据：`evidence/week3/facts_wan_only_20261215110439.json`、
`01_before_press_wan_only_*.png`、`02_after_press_wan_only_*.png`。

**这条同时排除了一个陷阱**：脚本一开始只要页面"有变化"就判成功，导致**没按键也报成功**。
已改成三判据（`event_id` 变新 / `server_received` 增长 / 页面文案变化，三者取或，并额外要求
`pressed_detected` 为真），否则前面几轮"成功"全是假的。

---

## 三、第二段：本地触发、远端未收到（本次核心）

### 3.1 怎么造出"远端收不到"这个条件

不是断网，而是让 **5000 端口**上跑一个「只收不 ack」的替身 `tools/_week3_noack_server.py`：
TCP 能连、HTTP 一律回 **503**。这样板子有网络、能发出去，但永远拿不到成功证据。

> 为什么不用"5000 空置"：试过，板子会 `E task_wdt: Task watchdog got triggered` +
> `ESP_ERR_HTTP_CONNECT` 循环，`button_task` 排不上 CPU，按键直接没反应。
> 用 503 替身才对：板子进 `W MAIN: Poll: HTTP 503` 循环，按键照常响应。

5001 上跑的是**同一个**第3周 Flask（`tools/_week3_serve_5001.py`，只换端口，产品代码一行不改），
提供页面和库。

### 3.2 实测结果（真按键）

串口（`tools/_week3_dual_watch.py` 同时抓串口 + 轮询 5001）：

```
[   0.6s][HTTP ] 基线事件 = 20261215_190451_3C91 (REMOTE_ACKED)
[  30.1s][串口] I (38581) MAIN: BUTTON: TRIGGER event_id=20261215_191850_97AC LCD=TRIGGERED
[  30.1s][串口] LOCAL_TRIGGERED event_id=20261215_191850_97AC
[  32.0s][串口] W (40401) MAIN: TRIGGER HTTP 503
=== 汇总 ===
串口按键事件: 3 条
远端新事件  : 0 个
```

库内核对：

```
5001 /api/trigger_status → event_id = 20261215_190451_3C91 (旧事件), REMOTE_ACKED
trigger_events 中 20261215_191850_97AC 条数 = 0
```

**这就是要的场景**：本地确实触发了（LCD 红 + 串口日志），远端确实没收到（库里 0 条、新事件 0 个）。

### 3.3 抓到的真实缺陷

在这个状态下打开网页，页面显示的是：

```
按键: 远端已确认      ← 错。
```

而这句文案来自 **19:04:52 的旧事件**，板子 19:18:50 那次按键根本没进库。
**这正是大纲明令禁止的情形**：拿旧证据冒充"对方已收到"。

根因（`week3_key_feedback/server/app.py` 原 `trigger_status()`）：

```python
SELECT ... FROM trigger_events ORDER BY created_at DESC LIMIT 1
```

无条件返回全表最新一条，**不区分"这条是不是本次触发的"**。
再叠加固件侧行为：`trigger_http_task` 在 POST 失败后只打一行 `TRIGGER HTTP 503`，
**不重试、也不上报"本地已触发"**，服务端根本不知道设备按了键——
页面只能拿旧事件来填，于是把历史当成了本次。

---

## 四、修复（已提交，含回归用例）

### 4.1 服务端：给 `/api/trigger_status` 加会话水位线

- 首轮（不带 `since`）返回 `server_now`，前端拿它当**会话起点**；
- 此后每轮带 `since=<水位线>`，服务端只返回 `created_at > since` 的事件（**严格大于**）；
- 另回 `is_history` 标识"页面打开前就存在的旧事件"。

> 关键取舍：水位线起点必须用 `server_now`，**不能**用"最新事件的 `created_at`"。
> 我第一版就是用了后者，结果历史事件永远"晚于"水位线，被反复当成新事件——
> 回归用例当场打出 2 个 FAIL，及时改掉了。

### 4.2 页面：把「检测新事件」和「持续展示当前状态」拆开

第一版修改把两者混在一个 `if(!has_event) → 显示待机` 里，导致新事件只闪 500ms
就退回待机（回归 B/C 段双 FAIL）。改成两个变量：

- `triggerSince`：只负责"有没有新事件"；
- `triggerCurrent`：本会话已确认到的结果，**没有新事件时不清空**。

已确认过的事实，不会因为"暂时没有新事件"而变成没发生。

文案同时明确化：无证据时显示 **「待机（无远端证据）」**，历史记录降级成
`上次: 远端已确认 19:04:52` 小字，与"本次"物理分离，不会被误读。

### 4.3 新增回归用例（固化成永久断言）

`tools/ui_evidence/cases/week03_trigger_feedback.mjs`，11 条断言，已注册进 `run.mjs`。
关键点：**A 段在修复前必然 FAIL**，所以这个缺陷以后不会再悄悄回来。

```bash
node tools/ui_evidence/run.mjs week03_trigger_feedback
# PASS week03_trigger_feedback (0/11 失败)
```

全量回归：**15 用例 / 15 PASS / 0 FAIL**（原 14 条 + 新增第3周这条）。

### 4.4 修复后同一场景的页面实测

```
页面 #trigger-text : 按键: 待机（无远端证据）
dot class          : trigger-dot idle
API 最新事件       : 20261215_190451_3C91 (REMOTE_ACKED)   ← 旧事件仍存在
页面宣称已收到?    : 否
判定: 页面显示待机/其它状态，未宣称远端已收。
页面全文: ... 按键: 待机（无远端证据） 上次: 远端已确认 19:29:03 ...
```

历史事件仍在库里、页面上也看得到，但**被明确标成"上次"**，主状态不再冒充。

---

## 五、证据等级判定：**A**

| 判据 | 是否满足 |
|------|----------|
| 真机闭环 | 是，真板子真按键真串口，可复跑 |
| 本地确认不依赖远端 | 是，HTTP 503 时 LCD 与串口照常 |
| 无证据时不冒充 | 是，页面实测「待机（无远端证据）」 |
| 有证据时能宣称 | 是，局域网通时显示「远端已确认」 |

---

## 六、未做 / 做不到的部分（如实列出）

1. **物理按键只能人按**。所有"按键"证据都注明是谁按的，脚本不代按。
2. **网页侧看不到"本地已触发"**。固件在 HTTP 失败后不发第二次请求，网页也读不到串口，
   所以网页只能说"无远端证据"，**不能**说"本地已触发"——后者由板端 LCD 变红和串口日志承担。
   这一点在代码注释和用例 `meta` 里都写明了，没有编造。
3. **同一缺陷还存在于第10/11/12/13周**（`week10_multi_source_state`、`week11_context_engine`、
   `week12_feedback_preferences`、`week13_14_15_edge_inference` 的 `app.py` 与 `index.html`
   是同一套代码）。本次**只修第3周**：因为只有第3周有大纲明确条款 + 真机证据能验证修复。
   其余四周记为遗留问题，不盲改（改了没有对应验收手段，属于假改）。
4. **跨重启的历史事件归属**未处理：刷新页面会重新建立会话水位线，刷新前的历史一律算"上次"。
   这是当前设计，符合"本次"的直觉，但没有做跨会话持久化。

---

## 七、复跑方式

```bash
# 1) 造"远端收不到"的条件
python tools/_week3_noack_server.py            # 5000，一律 503
python tools/_week3_serve_5001.py 5001         # 5001，第3周真实服务

# 2) 人按键，同时抓串口 + 轮询（另一窗口）
python tools/_week3_dual_watch.py

# 3) 网页取证
node tools/ui_evidence/week03_linkdown_evidence.mjs --base http://127.0.0.1:5001

# 4) 渲染逻辑回归（不需要人按键）
node tools/ui_evidence/run.mjs week03_trigger_feedback
```

原始数据：`facts_linkdown_20261215112932.json`、`facts_watermark_regression_20261215112900.json`、
`evidence/week03_ui/assertions.json`、`evidence/week03_ui/trigger_waveform.json`。