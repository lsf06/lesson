# 第12周 提交说明：让用户纠错影响后续提醒

> 目录：`week12_feedback_preferences/` ｜ 版本：`v1.0-final` ｜ 文档更新：2026-11-27
> 证据等级：**C（偏好模型与回退完整，样本是开发者自测的 3–9 行，无真人纠错）**

## 1. 本周解决什么问题

用户说"这次不用提醒"，系统要**记住当前选择**，还要能**恢复默认**。
注意：保存偏好 ≠ 在线训练，不能宣称"模型学会了"。

## 2. 运行方式

```bash
cd week12_feedback_preferences/server
pip install -r requirements.txt
cp .env.example .env
python app.py                # 0.0.0.0:5000
```

## 3. 偏好的存储与生效

| 接口 | 作用 |
| :--- | :--- |
| `GET /api/preferences` | 列出当前偏好与 `config_version` |
| `POST /api/preference` | 写入一条偏好（键 + 值 + 版本递增） |
| `GET /api/check_preference` | 提醒前查询：该事件是否被关闭/冷却中 |
| `POST /api/preferences/reset` | 恢复默认（写 `_RESET_` 记录，版本再递增） |

表：`user_preferences`。五类有限反馈：确认 / 纠正 / 忽略 / 稍后 / 恢复默认。

## 4. 当堂验证怎么做

1. 对同一事件连续触发两次 → 第二次不应重复提醒（去重 + 冷却）；
2. 关闭该类提醒 → 再触发，**不再打扰**；
3. 查看并清除本轮偏好 → 恢复默认后再触发，应恢复提醒；
4. 对比修改前后：提醒次数、`config_version` 变化，均可在库里逐条核对。

## 5. 证据在哪

| 结论 | 位置 |
| :--- | :--- |
| 偏好模型、注入钩子、版本回退 | 根 `README.md` §12「偏好的存储模型」「偏好写入钩子」「配置版本变更记录」 |
| `user_preferences` 3–9 行，含 `config_version` 递增与 `_RESET_` | `week18_final_acceptance/README.md` §2 第 6 条 |

## 6. 与大纲的差距（不隐瞒）

- **没有真人纠错样本**：3–9 行全部是开发者自测数据，大纲要求"至少 1 名真实用户纠错 3 轮并留存版本号"未做到。
- ~~"前后对照"只有代码逻辑推演，缺真实重复提醒次数统计。~~
  **2026-12-15 更正：这条已过时。** 2026-12-14 已补真实重放实测：
  同一 `event_key` 重放 5 次 → 无偏好 5 次弹、忽略后 0 次、恢复默认后 5 次。
  见 `evidence/week12/REPEAT_COUNT_20261214.md`（含临时库、`app.py` SHA256 校验、
  原始 JSON 与日志），工具 `tools/ui_evidence/repeat_count_week12.mjs` 可复跑。
  口径仍需说清：提醒是脚本主动调用 `showProactiveInquiry()` 触发的，
  **不是低置信度推理自动触发**（该链路没接真模型）。
- 自动个性化不在基础要求内，本次也未做（符合大纲"不列为必做"）。

---
**复现所需**：Python 环境。
