# 用例证据：第12周 偏好设置：可修改 / 可恢复默认 / 版本与状态可见

- 用例 ID：`week12_preferences`
- 结论：**PASS**（断言 12 条，失败 0 条）
- 运行开始：2026-12-10T07:10:25.258Z（耗时 4.6 s）
- 被测地址：http://127.0.0.1:5012/
- 服务进程：python -u -c "import app; app.app.run(...port=5012)" (PID 45236)
- 浏览器：Chrome/154.0.8037.58 (headless=new, CDP)
- 窗口：1440x1000
- 弹窗来源：用页面自身的 _showProactiveModal(resultId, eventId) 打开（未接真实低置信度推理链路），按钮点击是真实的
- 会改库：会写入 user_preferences（写入后立刻点「恢复默认」清空；库为 .gitignore 的运行时文件）
- 数据来源：偏好面板初始内容为上次运行残留的偏好行（键名随上次操作而变，不固定）
- 已修用例缺陷：2026-12-09：原调用 _showProactiveModal(900001) 少传第二个参数 eventId，导致真实写入的键是 event_snooze_undefined，而断言去找 event_snooze_900001，必然超时。已改为传两个参数。

## 断言结果

| # | 断言 | 结果 | 证据 / 详情 |
| :-- | :-- | :-- | :-- |
| 1 | 偏好面板可见并显示配置版本（v数字） | PASS | prefs-version=v26 |
| 2 | 点击后出现「本次偏好已记录（30秒）」提示 | PASS | 本次偏好已记录（30秒），同类事件不会再打扰 |
| 3 | 偏好列表出现新键 event_snooze_900001 | PASS | ⏰ event_snooze_900001 = snooze (过期:15:10:56) / ⚙️ _RESET_ = reset |
| 4 | 列表显示该偏好的过期时间（30 秒后过期） | PASS | ⏰ event_snooze_900001 = snooze (过期:15:10:56) / ⚙️ _RESET_ = reset |
| 5 | 配置版本号递增（写偏好会 +1） | PASS | v26 -> v27 |
| 6 | 后端 /api/preferences 与 DOM 版本一致 | PASS | API=27 DOM=27 |
| 7 | 点击「恢复默认」后提示「已恢复默认」 | PASS | 已恢复默认 |
| 8 | 恢复默认后该偏好被清除（列表不再含 event_snooze_900001） | PASS | ⚙️ _RESET_ = reset |
| 9 | 列表只剩 _RESET_ 标记行（后端 reset 会写一条内部标记，页面把它也显示成一条偏好；不是缺陷但不美观） | PASS | ⚙️ _RESET_ = reset |
| 10 | 恢复默认后版本号继续递增 | PASS | v27 -> v28 |
| 11 | 库内只剩 _RESET_ 标记行（偏好已清空） | PASS | ["_RESET_"] |
| 12 | 全程无 JS 控制台错误 | PASS | 0 条 |

## 截图

- `evidence/week12/01_prefs_initial.png`（105909 B）
- `evidence/week12/02_prefs_after_set.png`（53864 B）
- `evidence/week12/03_prefs_after_reset.png`（49625 B）

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +3 ms | 2026-12-10T07:10:25.261Z | /api/preferences（初始） | version=26 条数=1 |
| +1233 ms | 2026-12-10T07:10:26.491Z | 偏好面板初始状态 | 版本=v26 \| 列表=⚙️ _RESET_ = reset |
| +1359 ms | 2026-12-10T07:10:26.617Z | 打开主动询问弹窗 | #proactive-overlay 出现 |
| +1405 ms | 2026-12-10T07:10:26.663Z | 点击「⏰ 稍后(30s)」 | toast=本次偏好已记录（30秒），同类事件不会再打扰 |
| +4260 ms | 2026-12-10T07:10:29.518Z | 偏好写入后的面板 | 版本=v27 \| 列表=⏰ event_snooze_900001 = snooze (过期:15:10:56) / ⚙️ _RESET_ = reset |
| +4468 ms | 2026-12-10T07:10:29.726Z | 点击「🔄 恢复默认」 | toast=已恢复默认 版本=v28 列表=⚙️ _RESET_ = reset |

## 说明 / 数据来源标注

- 偏好写入走的是页面真实的「主动询问弹窗」按钮（⏰ 稍后(30s)），但弹窗是用页面自身 _showProactiveModal() 打开的，没有接真实低置信度推理链路。
- 「恢复默认」是真实点击 #prefs-panel 里的按钮，走 POST /api/preferences/reset，版本号 +1 并在 DOM 体现。
- 初始列表里的历史偏好行是之前运行留下的（键名随运行而变，不写死），本次「恢复默认」会把它们清掉（清空是预期的默认行为）。
- 2026-12-09 用例修正：原用例调用 _showProactiveModal(900001) 时漏传 eventId，页面真实写入的键是 event_snooze_undefined（服务端日志可证），断言却在找 event_snooze_900001，属用例调用错误而非产品缺陷；改为 _showProactiveModal(900001, 900001) 后键名与断言一致。
