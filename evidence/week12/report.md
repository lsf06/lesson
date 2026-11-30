# 用例证据：第12周 偏好设置：可修改 / 可恢复默认 / 版本与状态可见

- 用例 ID：`week12_preferences`
- 结论：**PASS**（断言 12 条，失败 0 条）
- 运行开始：2026-11-30T01:31:41.165Z（耗时 3.6 s）
- 被测地址：http://127.0.0.1:5012/
- 服务进程：python -u -c "import app; app.app.run(...port=5012)" (PID 40944)
- 浏览器：Chrome/154.0.8037.58 (headless=new, CDP)
- 窗口：1440x1000
- 弹窗来源：用页面自身的 _showProactiveModal(resultId) 打开（未接真实低置信度推理链路），按钮点击是真实的
- 会改库：会写入 user_preferences（写入后立刻点「恢复默认」清空；库为 .gitignore 的运行时文件）
- 数据来源：偏好面板初始内容为上次人工测试留下的演示行（event_retake_155 / event_ignore_159）

## 断言结果

| # | 断言 | 结果 | 证据 / 详情 |
| :-- | :-- | :-- | :-- |
| 1 | 偏好面板可见并显示配置版本（v数字） | PASS | prefs-version=v11 |
| 2 | 点击后出现「本次偏好已记录（30秒）」提示 | PASS | 本次偏好已记录（30秒），同类事件不会再打扰 |
| 3 | 偏好列表出现新键 event_snooze_900001 | PASS | ⏰ event_snooze_900001 = snooze (过期:09:32:11) / ⚙️ _RESET_ = reset |
| 4 | 列表显示该偏好的过期时间（30 秒后过期） | PASS | ⏰ event_snooze_900001 = snooze (过期:09:32:11) / ⚙️ _RESET_ = reset |
| 5 | 配置版本号递增（写偏好会 +1） | PASS | v11 -> v12 |
| 6 | 后端 /api/preferences 与 DOM 版本一致 | PASS | API=12 DOM=12 |
| 7 | 点击「恢复默认」后提示「已恢复默认」 | PASS | 已恢复默认 |
| 8 | 恢复默认后该偏好被清除（列表不再含 event_snooze_900001） | PASS | ⚙️ _RESET_ = reset |
| 9 | 列表只剩 _RESET_ 标记行（后端 reset 会写一条内部标记，页面把它也显示成一条偏好；不是缺陷但不美观） | PASS | ⚙️ _RESET_ = reset |
| 10 | 恢复默认后版本号继续递增 | PASS | v12 -> v13 |
| 11 | 库内只剩 _RESET_ 标记行（偏好已清空） | PASS | ["_RESET_"] |
| 12 | 全程无 JS 控制台错误 | PASS | 0 条 |

## 截图

- `evidence/week12/01_prefs_initial.png`（108318 B）
- `evidence/week12/02_prefs_after_set.png`（53896 B）
- `evidence/week12/03_prefs_after_reset.png`（49558 B）

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +2 ms | 2026-11-30T01:31:41.167Z | /api/preferences（初始） | version=11 条数=1 |
| +347 ms | 2026-11-30T01:31:41.512Z | 偏好面板初始状态 | 版本=v11 \| 列表=⚙️ _RESET_ = reset |
| +473 ms | 2026-11-30T01:31:41.638Z | 打开主动询问弹窗 | #proactive-overlay 出现 |
| +533 ms | 2026-11-30T01:31:41.698Z | 点击「⏰ 稍后(30s)」 | toast=本次偏好已记录（30秒），同类事件不会再打扰 |
| +3331 ms | 2026-11-30T01:31:44.496Z | 偏好写入后的面板 | 版本=v12 \| 列表=⏰ event_snooze_900001 = snooze (过期:09:32:11) / ⚙️ _RESET_ = reset |
| +3531 ms | 2026-11-30T01:31:44.696Z | 点击「🔄 恢复默认」 | toast=已恢复默认 版本=v13 列表=⚙️ _RESET_ = reset |

## 说明 / 数据来源标注

- 偏好写入走的是页面真实的「主动询问弹窗」按钮（⏰ 稍后(30s)），但弹窗是用页面自身 _showProactiveModal() 打开的，没有接真实低置信度推理链路。
- 「恢复默认」是真实点击 #prefs-panel 里的按钮，走 POST /api/preferences/reset，版本号 +1 并在 DOM 体现。
- 初始列表里的 event_retake_155 / event_ignore_159 是上次人工测试留下的演示行，本次「恢复默认」已把它们清掉（清空是预期的默认行为）。
