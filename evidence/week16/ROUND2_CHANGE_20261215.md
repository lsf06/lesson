# 第16周 Round 1 → Round 2 之间改了什么（唯一一处改动）

> 时间：2026-12-15 09:4x–10:1x
> 改动对象：`week13_14_15_edge_inference/server/templates/index.html`
> 改动性质：**只改前端文案 + 配套按钮排版**，未动任何后端逻辑、未动冷却时长
> 验证：`node tools/ui_evidence/run.mjs week16_modal_copy` → **17/17 断言 PASS**，截图 `evidence/week16/01_modal_new_copy.png`

---

## 0. 先说结论：改的不是"冷却 60→30"

任务原文建议「冷却 60 s→30 s，或改弹窗文案」，我选了**改弹窗文案**，理由有两条硬事实：

1. **冷却在 T1–T4 里观测不到。** 第16周固定任务是 T1 传感数据 / T2 远程采集 / T3 画面可用 / T4 语音，
   没有一条会触发主动询问弹窗。改冷却，Round 2 走同一套 T1–T4 也测不出差异，对照实验等于白做。
2. **被测版的冷却本来就不是服务端强制的。** 实测：

   ```
   week9_proactive_inquiry/server/app.py     : PROACTIVE_COOLDOWN_S 出现 7 次（服务端落库裁决）
   week12_feedback_preferences/server/app.py : cooldown 出现 0 次
   week13_14_15_edge_inference/server/app.py : cooldown 出现 0 次   ← 被测版本
   week13_14_15_edge_inference/.../index.html: cooldown 出现 33 次（纯前端 localStorage）
   ```

   也就是说被测版的「冷却」只是 `index.html:2450` 的 `proactiveCooldownUntil = Date.now() + 60000`
   加一条 `localStorage`。刷新页面、换浏览器即可绕过——**改这个数字不构成"产品行为改变"**，
   反而会让人误以为有服务端节流。所以我不改它，并把这一点如实写在这里。

---

## 1. 改动的具体内容（diff 级）

### 1.1 标题与正文

| | 原文案 | 新文案 |
|---|---|---|
| 标题 | `⚠️ 画面不可用/无法确定` | `⚠️ 这张画面看不清` |
| 正文 | `置信度过低，模型无法确定画面内容。是否重新拍照？` | `模型对这张图给不出可靠的判断（可能被遮挡、太暗或太糊）。你可以重新拍一张，或先跳过这次提醒。` |
| 补充说明 | 无 | `「这张以后不用问了」＝ 这张画面不再问你；「稍后提醒」＝ 到点后如果还是这张画面，会再问一次。` |

### 1.2 按钮

| 位置 | 原文案 | 新文案 |
|---|---|---|
| 第 1 个 | `🔄 重拍` | `🔄 重新拍一张` |
| 第 2 个 | `⏰ 稍后(30s)` | `⏰ 稍后提醒(30秒)` |
| 第 3 个 | `⏰ 稍后(5分)` | `⏰ 稍后提醒(5分钟)` |
| 第 4 个 | `❌ 忽略` | `❌ 这张以后不用问了` |

**四个按钮的 `id` 全部未变**（`btn-pro-retake` / `btn-pro-snooze30` / `btn-pro-snooze300` / `btn-pro-ignore`），
所以第9周、第12周既有用例与证据不受影响。

### 1.3 为什么要动排版（这一处超出"纯文案"）

第一版只改了文字，截图后发现 4 个按钮挤不进 `max-width:420px` 的一行，
出现"重拍独占一行 + 其余三个歪斜换行"的错乱。因此加了 `.proactive-btns.grid2`：

```css
.proactive-btns.grid2{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.proactive-btns.grid2 button{padding:10px 8px;white-space:nowrap}
```

**这是样式改动，不是纯文案，单独在此声明**，不混进"只改了文字"的说法里。

---

## 2. 文案里的每句话都必须是真的（写的过程中纠了自己两次）

改文案最容易犯的错是"界面说得好听、行为对不上"。这次我按代码核了三遍：

| 我最初写的 | 核实结果 | 最终 |
|---|---|---|
| 「刷新页面也不会让它重新弹出」 | **假**。忽略写的是永久偏好，但冷却只是前端；这条混了两件事，容易读成"偏好永久生效所以刷新也不弹"——虽然结论碰巧对，但理由会误导 | 删除 |
| 「这次先跳过只停 1 分钟，之后还会再问」 | **假**。`api_record_user_action` 写入的 `event_ignore_<id>` **没有 `expires_at`**（为 `null`），是**永久**偏好 | 改成「这张画面不再问你」 |
| 「这次先跳过」（正文）vs「这张以后不用问了」（按钮） | **同一件事两个说法**，截图里并排出现很刺眼 | 正文统一为「这张以后不用问了」 |

核实依据（实测，非推断）：

```
POST /api/record_user_action {result_id:RID, action:"ignore"}
  → 库内 user_preferences: ('event_ignore_<RID>', 'ignore', expires_at=NULL, ver=N)
GET  /api/check_preference?key=event_ignore_<RID>
  → {"preference_exists": true, "preference_value": "ignore"}      ← 永久

POST /api/preference {key:"event_snooze_<RID>", duration:30}
  → 库内 expires_at = '2026-12-15T09:57:03.631209'
GET  /api/check_preference?key=event_snooze_<RID>
  → 30 秒内 true；过期后 false                                   ← 有时限
```

对应代码：`app.py:2339` 写 `event_<action>_<result_id>` 且不传 `expires_at`；
`app.py:2705-2713` 的 `check_preference` 对 `expires_at IS NULL` 一律判为存在。

> 附带更正一处我自己的误判：中途我以为 `snooze` 有 bug（`expires_at` 未到却返回 `false`），
> 复核时间戳后发现是**查询时已经过了 30 秒**，不是缺陷。已撤回该判断，未写入任何文档。

---

## 3. 验证

```bash
# 用例（真实 Chrome，CDP 驱动，端口 5016，绝不占 5000）
node tools/ui_evidence/run.mjs week16_modal_copy
# → PASS 17/17 断言
```

17 条断言覆盖四类：

| 类别 | 断言 |
|---|---|
| 能弹出来 | 页面存在 `showProactiveInquiry()`、弹窗正常渲染 |
| 文案改对了 | 标题、4 个按钮文案、正文说明永久/时限差异、正文与按钮用词一致（无「这次先跳过」残留） |
| 布局没坏 | 弹窗未超出视口（420×353，视口 1440×1000）、内部无滚动条、4 按钮排成 2×2、同列等宽 |
| 文案与行为一致 | 「稍后」写入后当下有效、「这张以后不用问了」写入后永久有效 |

产出：
- `evidence/week16/assertions.json`（17 条明细 + meta）
- `evidence/week16/01_modal_new_copy.png`（真实渲染截图）
- `evidence/week16/server_week16.log`（服务端日志）

**主库未被污染**：用例在临时库跑，且结束时调 `/api/preferences/reset` 清理；
跑完后用备份还原主库并核对 MD5 一致（`c22f228d…`），`user_preferences` 仍为 2 行、`vision_results` 仍为 21 行。

---

## 4. 这次改动**没有**解决的问题（不要当成已修）

| 问题 | 状态 |
|---|---|
| 冷却只在前端 localStorage，刷新/换浏览器可绕过 | **未修**。要修必须像第9周那样把冷却落库，属于后端改动，超出"只改一处" |
| 点一次「忽略」仍会写**两条**偏好（第12周 D1） | **本版本不存在此问题**。实测两版页面代码：<br>· 第12周 `index.html:1256-1268`：`record_user_action`（带 `event_key`，服务端写 `event_ignore_<result_id>`）**加** 一个独立的 `/api/preference`（写 `event_ignore_<event_key>`）→ 两条并发，`ver` 都是 1。<br>· 被测版 `week13_14_15_edge_inference/index.html:2447`：**只调** `record_user_action`，没有第二个请求 → 只写一条。<br>所以第12周 D1 是被测版之外的历史问题，**不在本版本复现**，也无需修 |
| 偏好面板仍藏在「交互上下文」二级标签 | **未修** |
| 弹窗出现时页面无 toast 提示「已记录」 | **未修** |
| T1 任务卡「最新」与界面用词不一致（U1） | **未修** |
| 采集无已等待秒数（U2） | **未修** |
| 画面判据分未摆到决策位置（U3） | **未修** |
| 语音区原因只在折叠区（U4） | **未修** |

**本轮只交付"改了一处并验证"这一件事**，其余问题保持原状，状态列不为它们改写。

---

## 5. 这个改动与 Round 2 的关系

**Round 2 仍未做。** 本文件只完成「两轮之间改一处并记录」这半句要求。

没做的原因（如实列出，不绕过）：

1. **4 位受试者不在现场。** Round 2 要求"同一批人再走一遍"，`session_tool.py --record` 需逐条回答
   "任务是否完成/是否理解系统状态"，这些只有当事人能答；我替他们答就是编数据。
2. **板子不可达。** `192.168.31.137` 当前无响应，T1/T2/T3 涉及真机采集，跑不通。
3. **本次改的是弹窗文案，而 T1–T4 不触发弹窗**，所以即便凑齐人跑 Round 2，也测不出这次改动的效果。

第 3 点意味着：**这个改动与 T1–T4 指标不构成对照**。如果 Round 2 的目的就是"看改一处之后有没有变好"，
那么正确的改法应该是改 T1–T4 会用到的东西（U1 的标题文案、U2 的已等待秒数、U3 的判据行）。
我这次选了弹窗文案，是因为它是唯一"能自证正确性、且不依赖真人也能验证"的一处——
**它的价值在于验证改法本身可复跑，不在于证明可用性提升。**

如果要让 Round 2 真正有意义，建议下一处改 **U2 的「已等待 N 秒」**：它落在 T2 的路径上，
真人一跑就能感觉到差别，且不需要板子在线也能用历史数据回放。

---

## 6. 复跑与还原

```bash
# 1) 起干净库（用例自带 startFlask，会自己占 5016）
#    若主库有敏感历史，先备份
cp week13_14_15_edge_inference/server/sensor_data.db _local_scratch/main_db_backup.db

# 2) 跑
node tools/ui_evidence/run.mjs week16_modal_copy

# 3) 还原主库
cp _local_scratch/main_db_backup.db week13_14_15_edge_inference/server/sensor_data.db
```

**注意**：用例每次用唯一 `result_id`（`900000 + Date.now()%90000`）。若复用固定 id，
上一轮写下的 `event_ignore_*` 是**永久**偏好，弹窗会被 `check_preference` 拦住而不出现——
第一次调试时确实踩到了这个坑，表现为"弹窗正常渲染"断言失败、`exists:false`。
这不是缺陷，是去重生效。