# 第12周：偏好开启前后的重复提醒次数对照（2026-12-14）

> 补的是大纲后 2 学时「比较修改前后的重复提醒次数与任务结果」。
> 工具：`tools/ui_evidence/repeat_count_week12.mjs`（可复跑，约 15 s）
> 原始数据：[REPEAT_COUNT_20261214.json](REPEAT_COUNT_20261214.json)、`repeat_count_db_20261214.sqlite`、`server_week12_repeat.log`

## 1. 口径（先看这里）

- 提醒由页面自身的 `showProactiveInquiry(resultId, eventKey)` 触发——这是**真实的偏好拦截路径**（前端查 `/api/check_preference` 再决定弹不弹）。
- **不是**低置信度推理自动触发：本链路没有接真模型，弹窗是脚本主动调用的。
- 每次试验前把 `proactiveCooldownUntil` 归零，避免 60 s 冷却与偏好效果混在一起。
- 服务跑在 `_local_scratch/week12_repeat_tmp` 的临时副本上；`app.py` SHA256 与源文件一致（`ca11730b…`），原库未改动。

## 2. 实验设计

同一 `event_key = evt_repeat_20261214`，三个阶段各重放 **5 次**：

| 阶段 | 条件 | 操作 |
|---|---|---|
| A | 无偏好 | `/api/preferences/reset` 后直接重放 |
| B | 已忽略 | `POST /api/preference {key: event_ignore_evt_repeat_20261214, value: ignore}` |
| C | 恢复默认 | `POST /api/preferences/reset` |

## 3. 结果

| 阶段 | 弹出次数 | 说明 |
|---|---|---|
| A 基线 | **5 / 5** | 每次 `#proactive-overlay` 出现 |
| B 忽略偏好 | **0 / 5** | 每次 toast「已忽略（偏好生效中）」 |
| C 恢复默认 | **5 / 5** | 弹窗恢复 |

`config_version`：写偏好 1 → 恢复默认 2。5 条断言全 PASS。

截图：`04_repeat_baseline_modal.png`（A 的弹窗）、`05_repeat_preference_toast.png`（B 的拦截提示）。

## 4. 能证明什么 / 不能证明什么

- 能证明：同一事件重放时，显式偏好能把重复提醒从 5 次压到 0 次，恢复默认后回到 5 次；版本号可追溯。
- 不能证明：真人是否会点「忽略」（本实验的点击是脚本）；也不能说明偏好对**不同**事件有泛化——键是按 `event_key` 精确匹配的。
- 结论不外推到「个性化学习」：这是显式规则，不是模型训练。

## 5. 复跑

```powershell
node tools/ui_evidence/repeat_count_week12.mjs
```

脚本会重建临时库、备份到 `repeat_count_db_20261214.sqlite`，并覆盖本目录两份 JSON/截图。
