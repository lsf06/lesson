# 用例证据：第16周 改动验证：弹窗文案改版后渲染正常、与后端行为一致

- 用例 ID：`week16_modal_copy`
- 结论：**PASS**（断言 17 条，失败 0 条）
- 运行开始：2026-12-16T06:13:59.568Z（耗时 3.3 s）
- 被测地址：http://127.0.0.1:5016/
- 服务进程：python -u -c "import app; app.app.run(...port=5016)" (PID 44496)
- 浏览器：Chrome/154.0.8037.58 (headless=new, CDP)
- 窗口：1440x1000
- 改动内容：_showProactiveModal() 的标题/正文/按钮文案；未改逻辑、未改冷却时长
- 弹窗来源：调用页面 showProactiveInquiry(resultId) 渲染，非真实低置信度推理触发
- 会改库：会写 user_preferences 与 vision_results.user_action（仅临时库）

## 断言结果

| # | 断言 | 结果 | 证据 / 详情 |
| :-- | :-- | :-- | :-- |
| 1 | 页面存在 showProactiveInquiry() | PASS | [object Object] |
| 2 | 弹窗正常渲染 | PASS | [object Object] |
| 3 | 标题改为「这张画面看不清」 | PASS | [object Object] |
| 4 | 4 个按钮 id 未变（未破坏既有选择器） | PASS | [object Object] |
| 5 | 「重拍」改为「重新拍一张」 | PASS | [object Object] |
| 6 | 「忽略」改为「这张以后不用问了」 | PASS | [object Object] |
| 7 | 两个「稍后」写明时长 | PASS | [object Object] |
| 8 | 说明了「这张以后不用问了」是永久、 「稍后」有时限 | PASS | [object Object] |
| 9 | 正文按钮用词一致（无「这次先跳过」残留） | PASS | [object Object] |
| 10 | 弹窗未超出视口 | PASS | [object Object] |
| 11 | 弹窗内部无滚动条（文案未撑破容器） | PASS | [object Object] |
| 12 | 4 个按钮排成整齐两行（2×2） | PASS | [object Object] |
| 13 | 同列按钮等宽（未出现长短不齐） | PASS | [object Object] |
| 14 | 已截图留证（弹窗仍打开时） | PASS | [object Object] |
| 15 | 「稍后」写入后当下有效（有期限） | PASS | [object Object] |
| 16 | 点「这张以后不用问了」后写入永久偏好且弹窗关闭 | PASS | [object Object] |
| 17 | 已清理本次写入的偏好（不污染主库历史） | PASS | [object Object] |

## 截图

- `evidence/week16/01_modal_new_copy.png`（84202 B）

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +1 ms | 2026-12-16T06:13:59.569Z | 本次使用的 result_id（每次唯一） | 929569 |
| +3297 ms | 2026-12-16T06:14:02.865Z | /api/preferences（含 expires_at） | [{"config_version":45,"created_at":"2026-12-16T14:14:02.046425","expires_at":null,"key":"event_ignore_929569","value":"ignore"},{"config_version":44,"created_at":"2026-12-16T14:14:02.033919","expires_at":"2026-12-16T14:14:32.032919","key":"event_snooze_929569","value":"snooze"},{"config_version":43,"created_at":"2026-12-16T14:07:19.711973","expires_at":null,"key":"_RESET_","value":"reset"}] |

## 说明 / 数据来源标注

- 本次只改前端弹窗文案；未改后端逻辑、未改冷却时长（仍是前端 localStorage 60s）
