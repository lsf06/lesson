# 第6周 提交说明：语音任务可澄清、可停止

> 目录：`week6_voice_interaction/` ｜ 版本：`v1.0-final` ｜ 文档更新：2026-11-27
> 证据等级：**C（状态机与隔离有 test_client 用例，缺真实语音与时延实测）**

## 1. 本周解决什么问题

听错了、改主意了、回答来晚了——系统不能乱掉：
取消后的迟到结果**不得**重新播报或触发动作，新任务**不得**被旧结果覆盖。

## 2. 运行方式

```bash
cd week6_voice_interaction/server
pip install -r requirements.txt
cp .env.example .env
python app.py             # 0.0.0.0:5000
```

`app.py` 顶部有 `ENABLE_SLOW_INJECTION` 开关（默认 `False`），置 `True` 可注入 10 s 慢响应，
用于复现"迟到结果"场景。

## 3. 机制

| 机制 | 实现要点 |
| :--- | :--- |
| 任务上下文 | `active_task = {request_id, task_state, start_time}` + 锁 |
| 取消 | `POST /api/cancel_nlp`：置 `cancelled`，记录取消时刻 |
| 迟到隔离 | 结果回来先比对 `request_id` 与 `task_state`，不一致直接丢弃并记日志 |
| 澄清 | 意图置信度不足时不执行，回问一句（有限轮次） |

接口新增：`POST /api/cancel_nlp`（其余沿用第5周）。

## 4. 当堂验证怎么做

1. 发起一次查询 → 中途点"停止" → 等慢响应回来，**页面不得再播报或落地该结果**；
2. 连续发两次查询（第二次覆盖第一次），先返回的旧结果不得覆盖新任务；
3. 看服务端日志里两条 `request_id` 各自的归宿，不能互相串。

## 5. 证据在哪

| 结论 | 位置 |
| :--- | :--- |
| 取消状态机 + 结果隔离 | 根 `README.md` §6.2、§6.3；`app.py` 中 `active_task` 与 `task_lock` |
| 测试方式 | `test_client` 用例（无真实语音参与） |

## 6. 与大纲的差距（不隐瞒）

- **没有任何时延数据**。大纲要求"测量输入结束→首次反馈、以及任务完成的时间"，
  仓库内**既无埋点也无记录**，这是纯代码工作量，不受硬件限制，属未完成项。
- 取消流程**未用真实语音走完**一次（都是 test_client 模拟）。
- 补证方式：前端加三处 `performance.now()` 时间戳（松手 / 首次反馈 / 完成）→
  上报 `/api/latency`，跑 10 次取中位数，归档到 `evidence/`。

---
**复现所需**：Python 环境即可复现状态机；真实语音复现需浏览器 + 麦克风。
