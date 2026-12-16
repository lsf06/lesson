# 用例证据：第9周 主动询问：弹窗三选一 / 忽略后冷却 / 误判可纠正

- 用例 ID：`week09_proactive_modal`
- 结论：**PASS**（断言 17 条，失败 0 条）
- 运行开始：2026-12-16T01:27:30.759Z（耗时 3.5 s）
- 被测地址：http://127.0.0.1:5009/
- 服务进程：python -u -c "import app; app.app.run(...port=5009)" (PID 8072)
- 浏览器：Chrome/154.0.8037.58 (headless=new, CDP)
- 窗口：1440x1000
- 弹窗来源：调用页面自身 renderProactiveInquiry(resultId) 渲染（三按钮真实点击）；未跑真实低置信度推理触发
- 会改库：会写 vision_results.user_action / human_corrected_label，并设置服务端冷却；用例结束无条件还原
- 冷却实现：服务端 /api/proactive_state 为唯一裁决（换浏览器/清 localStorage 仍生效）

## 断言结果

| # | 断言 | 结果 | 证据 / 详情 |
| :-- | :-- | :-- | :-- |
| 1 | 库内存在 vision_results 记录（弹窗载体） | PASS | 条数=5 样例=[{"id":47,"event_key":"evt_804d5dcd9e5f52ef","model_label":"画面不可用","model_score":0.99,"user_action":"ignore","human_corrected_label":"画面可用（人工纠正）"},{"id":46,"event_key":"evt_804d5dcd9e5f52ef","model_label":"画面不可用","model_score":0.99,"user_action":"ignore","human_corrected_label":"画面可用（人工纠正）"}] |
| 2 | 页面真实渲染（含聊天区） | PASS | #chat-log 存在 |
| 3 | 弹窗出现并说明「画面不可用/无法确定」 | PASS | ⚠️ 画面不可用/无法确定 置信度过低，模型无法确定画面内容。 是否重新拍照？ 🔄 重拍 ✏️ 纠正 ❌ 忽略 |
| 4 | 弹窗问「是否重新拍照」 | PASS | ⚠️ 画面不可用/无法确定 置信度过低，模型无法确定画面内容。 是否重新拍照？ 🔄 重拍 ✏️ 纠正 ❌ 忽略 |
| 5 | 三个按钮齐全：重拍 / 纠正 / 忽略 | PASS | retake=true correct=true ignore=true |
| 6 | 点击「忽略」后弹窗关闭 | PASS | overlay 已移除 |
| 7 | 页面显示冷却倒计时提示 | PASS | 已忽略本次询问，冷却中（剩余 60 秒） |
| 8 | 服务端判定进入冷却（cooling=true 且 remaining_s>0） | PASS | cooling=true remaining_s=59 |
| 9 | 冷却期内同一事件不再弹窗（不反复打扰） | PASS | ✅ 未弹窗 |
| 10 | 库内该记录的 user_action 落库为 ignore | PASS | user_action=ignore action_at=2026-12-16T09:27:32.234242 |
| 11 | /api/correct_label 返回成功 | PASS | status=200 {"message":"label corrected","result_id":47,"success":true} |
| 12 | 库内同时保留「模型原始判定」与「人工纠正」三方对应 | PASS | {"model_label":"画面不可用","model_score":0.99,"human":"画面可用（人工纠正）","at":"2026-12-16T09:27:33.826044"} |
| 13 | 人工纠正是独立字段，没有覆盖模型原判（model_label 未被改写） | PASS | model_label=画面不可用 vs human=画面可用（人工纠正） |
| 14 | 点「✏️ 纠正」并输入标签后，页面显式呈现「模型说 vs 人工纠正为」对比 | PASS | {"shown":true,"model":"--","human":"画面可用（人工纠正）","btnText":"✏️ 已纠正 ✓"} |
| 15 | 页面人工结论与库内模型原判并存且不同（误判可纠正且可追溯） | PASS | 页面人工=画面可用（人工纠正） \| 库内模型原判=画面不可用 \| 页面模型列=-- |
| 16 | 页面有「运行位置」说明（模型/设备/服务跑在哪） | PASS | ✅ 页面文案含运行位置说明 |
| 17 | 全程无 JS 控制台错误 | PASS | 0 条 |

## 截图

- `evidence/week09/01_proactive_modal.png`（58757 B）
- `evidence/week09/02_cooldown_hint.png`（70169 B）
- `evidence/week09/03_correction_entry.png`（70167 B）

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +3 ms | 2026-12-16T01:27:30.762Z | /api/proactive_state（初始） | {"cooldown_s":60,"cooling":false,"event_key":null,"event_remaining_s":0,"event_window_s":300,"remaining_s":0,"success":true} |
| +1321 ms | 2026-12-16T01:27:32.080Z | 打开主动询问弹窗 | result_id=47 文案=⚠️ 画面不可用/无法确定 置信度过低，模型无法确定画面内容。 是否重新拍照？ 🔄 重拍 ✏️ 纠正 ❌ 忽略 |
| +1475 ms | 2026-12-16T01:27:32.234Z | 忽略后的冷却提示 | 已忽略本次询问，冷却中（剩余 60 秒） |
| +1646 ms | 2026-12-16T01:27:32.405Z | /api/proactive_state（忽略后） | {"cooldown_s":60,"cooling":true,"event_key":null,"event_remaining_s":0,"event_window_s":300,"remaining_s":59,"success":true} |
| +3072 ms | 2026-12-16T01:27:33.831Z | 调用 /api/correct_label 做人工纠正 | status=200 body={"message":"label corrected","result_id":47,"success":true} |
| +3293 ms | 2026-12-16T01:27:34.052Z | 原生 prompt 应答记录 | [{"type":"prompt","message":"✏️ 输入纠正后的标签：\n（可选：环境正常、人员走动、物体移动、光照变化、异常闯入、设备异常、画面模糊）","defaultPrompt":"","t":1797384453943,"accepted":true,"promptText":"画面可用（人工纠正）"}] |

## 说明 / 数据来源标注

- 已把 vision_results id=47 的 user_action / human_corrected_label 还原为 NULL（用例前快照状态）。
- 弹窗是用页面自身 renderProactiveInquiry() 渲染的，三按钮是真实点击；**没有**跑一次真实低置信度推理去触发它。
- 冷却裁决在服务端 /api/proactive_state（换浏览器仍生效），断言以接口返回为准，不只信前端倒计时。
- vision_results 的模型标签/分数来自库内既有记录，不是本用例新跑的推理；纠正只改人工字段，不覆盖模型原判。
