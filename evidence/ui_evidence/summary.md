# 浏览器渲染证据汇总（headless Chrome + CDP）

- 生成时间：2026-12-11T02:59:46.816Z
- 浏览器：Chrome/154.0.8037.58（headless=new，CDP 驱动；无 playwright / selenium / jsdom）
- Node：v22.23.4
- 用例：12，PASS 12，FAIL 0，ERROR 0

| 用例 | 结论 | 断言 | 耗时 | 证据目录 |
| :-- | :-- | :-- | :-- | :-- |
| week13_dashboard | PASS | 13/13 | 0.6 s | `evidence/week13/` |
| week13_dev_infer_capability | PASS | 14/14 | 0.7 s | `evidence/week13/` |
| week14_offline | PASS | 18/18 | 1.4 s | `evidence/week14/` |
| week02_request_collection | PASS | 11/11 | 5.6 s | `evidence/week02/` |
| week06_voice_latency | PASS | 22/22 | 62.0 s | `evidence/week06/` |
| week06_clarify | PASS | 18/18 | 36.7 s | `evidence/week06/` |
| week07_image_capture | PASS | 16/16 | 97.3 s | `evidence/week07/` |
| week08_correction | PASS | 18/18 | 108.4 s | `evidence/week08/` |
| week09_proactive_modal | PASS | 17/17 | 2.5 s | `evidence/week09/` |
| week10_multi_source_states | PASS | 12/12 | 0.5 s | `evidence/week10/` |
| week11_context_layers | PASS | 25/25 | 0.5 s | `evidence/week11/` |
| week12_preferences | PASS | 12/12 | 3.6 s | `evidence/week12/` |

> 数据来源说明：本目录所有截图与 DOM 断言均来自真实 Chrome 渲染；页面展示的数值来自各周 SQLite 库中
> 既有的历史/演示数据（或注入的故障态），**不是本次真机实测**。逐用例的来源标注见各周 report.md。
