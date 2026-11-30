# 浏览器渲染证据汇总（headless Chrome + CDP）

- 汇总时间：2026-11-30T01:42:00.173Z
- 用例：7，PASS 6，FAIL 1，ERROR 0

| 用例 | 结论 | 断言(通过/总) | 耗时 | 证据目录 | 截图数 |
| :-- | :-- | :-- | :-- | :-- | :-- |
| week02_request_collection | PASS | 11/11 | 6.5 s | evidence/week02/ | 2 |
| week06_voice_latency | **FAIL** | 21/22 | 59.7 s | evidence/week06/ | 3 |
| week07_image_capture | PASS | 16/16 | 98.1 s | evidence/week07/ | 5 |
| week10_multi_source_states | PASS | 12/12 | 1.5 s | evidence/week10/ | 1 |
| week12_preferences | PASS | 12/12 | 3.6 s | evidence/week12/ | 3 |
| week13_dashboard | PASS | 13/13 | 0.6 s | evidence/week13/ | 1 |
| week14_offline | PASS | 17/17 | 1.4 s | evidence/week14/ | 4 |

## 失败断言

- **undefined** — 旧任务的迟到结果没有出现在聊天区：3644_9C713A
　已等待 10 秒，设备 group01_esp32s3eye 未上报新数据。请确认硬件在线。
chat-msg user | 🙋 帮我采集一次
chat-msg error | ⏹ 已取消 — 回到空闲状态
chat-msg user | 🙋 帮我采集一次
chat-msg user | 🙋 查看最新数据
chat-msg bot | 📡 设备 group01_esp32s3eye 最新数据：
　AX=-0.75　AY=0.38　AZ=-1.05
　📅 设备时间：2026-11-30 09:35:19
　⏱ 服务器时间：2026-11-30 09:35:31

> 数据来源：所有截图与 DOM 断言都来自真实 Chrome 渲染。页面里的数值来自各周 SQLite 库内既有历史/演示数据，
> 或由测试接口 / CDP 注入的故障态（逐条在各自 report.md 标注），不是本工具运行期间从真机采集的。
