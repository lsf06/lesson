# 第4周 提交说明：用自然语言查询与请求采集

> 目录：`week4_nlp_agent/` ｜ 版本：`v1.0-final` ｜ 文档更新：2026-11-27
> 证据等级：**B（代码 + 9/9 用例通过，但云路径 0 次执行）**

## 1. 本周解决什么问题

把"查看上次数据"和"重新采集一次"两句自然语言，映射成**两种不同**的任务：
前者读已有记录，后者发起一次新采集。混淆这两者就是本周要防的错误。

## 2. 运行方式

```bash
cd week4_nlp_agent/server
pip install -r requirements.txt
cp .env.example .env      # 填 DEEPSEEK_API_KEY（留空则全程走本地规则引擎）
python app.py             # 0.0.0.0:5000
```

## 3. 设计：双路径

```
用户输入 → /api/nlp
          ├─ 有 Key：调用 DeepSeek，要求结构化输出 {intent, params}
          └─ 无 Key：本地正则/关键词规则引擎（同一输出结构）
        → intent=query_last  → 读 DB 最新一条，回复带原始时间
        → intent=collect_now → 创建 request_id，等板端回执，超时不说"成功"
```

接口：`POST /api/nlp`；工具封装沿用第2周已建接口，密钥只在服务端。

## 4. 当堂验证怎么做

1. 对同一条旧数据分别说"查看上次数据"和"重新采集一次"；
2. 前者回复的时间戳 = 库里的旧时间，**不刷新**；
3. 后者必须出现新的 `request_id`，且要等板端回执才说完成；
4. 含糊输入（"看看情况"）应追问，不猜；越界输入（"打开门"）应拒绝。

## 5. 证据在哪

| 结论 | 位置 |
| :--- | :--- |
| 5 个场景用例 | 根 `README.md` §4.3 |
| 9/9 单元测试通过 | 根 `README.md` §4.4；`tools/test_nlp.py`、`tools/test_parser_unit.py` |
| 云路径 0 次执行 | `evidence/batch1/week11_flask_tail200_batch1_20261029.log` 等日志中只有 `DEEPSEEK_API_KEY is empty`，**无一条** `OpenAI client initialized` |

## 6. 与大纲的差距（不隐瞒）

- **真实大模型从未调用过**：`DEEPSEEK_API_KEY` 为空，9/9 用例全部跑在本地规则引擎上。
  因此"意图识别能力"只能算规则引擎水平，不能宣称接入了语言模型。
- 补证条件：一个可用 Key，跑 5 条用例并归档响应原文（约 30 分钟）。

---
**复现所需**：Python 3 + `requirements.txt`；（可选）DeepSeek API Key。
