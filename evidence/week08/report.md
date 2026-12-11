# 用例证据：第8周 人工纠正入口（浏览器真实点击 + 原生 prompt 应答 + 库内三方对应）

- 用例 ID：`week08_correction`
- 结论：**PASS**（断言 18 条，失败 0 条）
- 运行开始：2026-12-11T02:57:45.376Z（耗时 108.4 s）
- 被测地址：http://127.0.0.1:5008/
- 服务进程：python -u -c "import app; app.app.run(...port=5008)" (PID 43016)
- 浏览器：Chrome/154.0.8037.58 (headless=new, CDP)
- 窗口：1440x1000
- 被测能力：大纲第8周「人工纠正」+「保留输入、结果和反馈三者对应」
- 被测入口：页面 #infer-btn 真实点击 → 云端 VLM 推理 → #correct-btn 真实点击 → 原生 prompt 应答
- 图片：server/static/captured/latest.jpg（2026-11-30 板子真实抓拍，不是伪造图）
- 模型：qwen3.8-max（真实云端调用，非 mock；mock 时页面会显示橙色 MOCK 横幅，用例会断言横幅不出现）
- 纠正标签：用例指定「画面模糊」，仅代表人的更正，不代表模型判错
- 拍照前置：未接板子：拍照响应由 CDP Fetch 注入（source=precaptured）仅为渲染出推理按钮；注入图 = 推理真实读取的 latest.jpg，不宣称本次是实时拍摄
- 未覆盖：模型判断本身的对错（需人工标注基准，本仓库没有）；纠正后重新推理的对照

## 断言结果

| # | 断言 | 结果 | 证据 / 详情 |
| :-- | :-- | :-- | :-- |
| 1 | [注入] 拍照成功分支把推理按钮放出来了（否则无法进入纠正流程） | PASS | injected=true |
| 2 | 页面把注入的回放图明确标为「预存图片（回放）」而不是实时拍摄（不拿回放冒充实时） | PASS | {"badge":"📁 预存图片（回放）","status":"⚠️ 摄像头不可用，使用预存图片","hasImg":true} |
| 3 | 推理结果区渲染出来了（标签/分数/版本/状态都有值） | PASS | {"visible":true,"label":"设备异常","score":"65.0%","version":"qwen3.8-max","status":"⚠️ 不确定 (uncertain)","mockBanner":"none","compareShown":false} |
| 4 | 走的是**真实模型**而不是 mock（MOCK 横幅必须不出现） | PASS | banner=none \| version=qwen3.8-max |
| 5 | 纠正前不显示「模型 vs 人工」对比区（还没有人工结论） | PASS | compareShown=false |
| 6 | 库内新增一条真实推理记录（推理确实落库，不是只改页面） | PASS | 38 -> 39 |
| 7 | 库内记录含模型原判（标签+分数+版本+状态） | PASS | {"label":"设备异常","score":0.65,"ver":"qwen3.8-max","status":"uncertain"} |
| 8 | 推理用的图片路径真实存在（输入可追溯） | PASS | D:\lesson\xiaolin\lesson-main (1)\lesson-main\week8_vision_feedback\server\static\captured\latest.jpg |
| 9 | 纠正用了原生 prompt，且被工具正确应答（页面没被弹窗阻塞） | PASS | [{"type":"prompt","accepted":true,"text":"画面模糊"}] |
| 10 | 应答内容就是纠正标签（不是空串被当成取消） | PASS | promptText="画面模糊" |
| 11 | 反馈落库：human_corrected_label 与输入一致 | PASS | db="画面模糊" |
| 12 | 反馈带时间戳 corrected_at（可追溯何时改的） | PASS | corrected_at=2026-12-11T10:59:33.477037 |
| 13 | **模型原判未被覆盖**（model_label/model_score 与纠正前一致，误判才能被追溯） | PASS | before=设备异常/0.65 after=设备异常/0.65 |
| 14 | 输入（图片路径）在同一条记录里没变——三方仍对应同一张图 | PASS | D:\lesson\xiaolin\lesson-main (1)\lesson-main\week8_vision_feedback\server\static\captured\latest.jpg |
| 15 | 页面把「模型说」和「人工纠正为」并列展示（用户能看出这是纠正过的） | PASS | {"shown":true,"model":"设备异常","score":"65.0%","human":"画面模糊","btnText":"✏️ 已纠正 ✓"} |
| 16 | 页面上的人工结论与库内模型原判不同（确实是纠正，不是原样复制） | PASS | model=设备异常 human=画面模糊 |
| 17 | 纠正后按钮置为「已纠正 ✓」且禁用（防重复提交） | PASS | btn=✏️ 已纠正 ✓ |
| 18 | /api/vision_history 能读回这条纠正（纠正不是只停留在前端） | PASS | {"id":39,"model":"设备异常","human":"画面模糊"} |

## 截图

- `evidence/week08/05_correction_compare.png`（138731 B）

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +549 ms | 2026-12-11T02:57:45.925Z | 拍照前置（[注入] 成功响应） | {"badge":"📁 预存图片（回放）","status":"⚠️ 摄像头不可用，使用预存图片","hasImg":true} injected=true |
| +108045 ms | 2026-12-11T02:59:33.421Z | 推理（真实云端 VLM） | {"label":"设备异常","score":"65.0%","version":"qwen3.8-max","status":"⚠️ 不确定 (uncertain)","result_id":39} |

## 说明 / 数据来源标注

- 推理是**真实云端 VLM**（qwen3.8-max）+ 仓库内真实抓拍图 latest.jpg，不是 mock、不是伪造图。
- 纠正标签「画面模糊」由用例指定，只代表人的更正；用例不判断模型对错（那需要人工标注基准）。
- 原生 prompt 能跑通，依赖 page.mjs 2026-12-09 修的 Page.javascriptDialogOpening 自动应答；否则页面会卡死。
- 模型原判字段保持不变是本用例的关键断言：如果纠正覆盖了 model_label，误判就再也无法追溯。
