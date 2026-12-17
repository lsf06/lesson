# 用例证据：第14周断网态：离线横幅 + 本地缓存后补传的双状态渲染

- 用例 ID：`week14_offline`
- 结论：**PASS**（断言 18 条，失败 0 条）
- 运行开始：2026-12-17T05:48:03.718Z（耗时 1.3 s）
- 被测地址：http://127.0.0.1:5014/
- 服务进程：python -u -c "import app; app.app.run(...port=5014)" (PID 27004)
- 浏览器：Chrome/154.0.8037.58 (headless=new, CDP)
- 窗口：1440x1000
- 断网态注入方式：启动服务时 ENABLE_CLOUD_INFER=false（app.py:1915-1931 的既有开关，等价于无可用云端），非拔网线
- 补传数据：用仓库自带 tools/backfill_fixture.py 通过真实 POST /api/upload 注入，data_origin=simulated，页面打「🧪 注入样例」
- 实时对照：再 POST 一条 original_ts≈now 的上行，服务端判 delivery_status=live，用于对照“实时”分支

## 断言结果

| # | 断言 | 结果 | 证据 / 详情 |
| :-- | :-- | :-- | :-- |
| 1 | /api/offline_status 报告 offline_mode=true | PASS | {"banner_text":"云端大模型不可用：已切换至本地安全推理 \| ⚠️ 设备缓存已满：已丢弃 37 条最旧观测（本地缓存 0/90）","cloud_available":false,"device_cache":{"capacity":90,"count":0,"device_id":"group01_esp32s3eye","drops":37,"full":false,"receive_time":"2026-12-17T13:46:09.046004"},"dual_state":{"capacity":90,"count":0,"drops":37,"state":"synced","text":"本地已保存记录均已送达：远端累计接收 2205 条（设备本地缓存 0/90）"},"offline_mode":true,"server_received":2205,"unknown_delivery_count":0} |
| 2 | cloud_available=false 且 banner_text 非空 | PASS | banner_text="云端大模型不可用：已切换至本地安全推理 \| ⚠️ 设备缓存已满：已丢弃 37 条最旧观测（本地缓存 0/90）" |
| 3 | 离线横幅 class 含 visible | PASS | class=offline-banner visible |
| 4 | 横幅在视口中真实可见（宽高 > 0 且 display 非 none） | PASS | {"w":1420,"h":34,"display":"block"} |
| 5 | 横幅文案说明已切到本地推理 | PASS | 云端大模型不可用：已切换至本地安全推理 \| ⚠️ 设备缓存已满：已丢弃 37 条最旧观测（本地缓存 0/90） |
| 6 | 补传注入工具返回 PASS（recovered + simulated） | PASS | PASS: 2 行均为 delivery_status=recovered + data_origin=simulated |
| 7 | /api/history 中存在 data_origin=simulated + delivery_status=recovered 的行 | PASS | 行数=4，延迟(s)=[45,46,45,46] |
| 8 | 补传行的「原始观测时刻」与「补传接收时刻」相差 >= 30s（本地缓存后才送达） | PASS | delays=[45,46,45,46] |
| 9 | 多源卡片显示「📦 已接收（补传）+ 原始时间」（= 本地缓存时的观测时刻） | PASS | 📦 已接收（补传） 原始时间：2026-12-17T13:48:04 |
| 10 | 多源卡片同时显示数据年龄（⏱ x秒前 / x分x秒前） | PASS | ["上次观测 11分13秒前（设备在线，空闲未采样）","1分55秒前 [已过期]","上次观测 10分29秒前（设备在线，空闲未采样）","上次观测 11分14秒前（设备在线，空闲未采样）","70541分28秒前 [已过期]","刚刚","上次观测 46秒前（设备在线，空闲未采样）"] |
| 11 | 历史表出现「📦 补传」徽章 | PASS | [{"cls":"origin-badge rec","text":"📦 补传"},{"cls":"origin-badge rec","text":"📦 补传"},{"cls":"origin-badge rec","text":"📦 补传"}] |
| 12 | 补传行同时标注「🧪 注入样例」（诚实标注，未冒充真机） | PASS | sim 徽章数=64；含注入样例的行数=64 |
| 13 | 表格按时间正序展示（最新一行为刚注入的样例，在表末） | PASS | 末行=2220 0.11 -0.21 9.82 2026-12-17 13:48:04 🧪 注入样例 📦 补传 |
| 14 | [注入] 实时上行被服务端判为 delivery_status=live 并返回 ok | PASS | {"kept_row_id":null,"replay":false,"server_time":"2026-12-17 13:48:04","status":"ok"} |
| 15 | /api/history 同时存在 live 与 recovered 两种投递状态的注入行（双状态数据源） | PASS | live=2 / recovered=4 |
| 16 | 收到实时上行后卡片显示「✅ 已接收（实时）」（与补传态互斥切换） | PASS | 📷 摄像头 💤 空闲（设备在线） 📊 值: bytes=5769 filename=capture_20261217_133650.jpg ⏱ 上次观测 11分14秒前（设备在线，空闲未采样） ✅ 已接收（实时） 设备轮询在线；该源按需采样，空闲时不产生新观测（不是故障） 来源: ESP32-S3-EYE OV2640 @ COM4 |
| 17 | 同一页面既呈现过「补传」也呈现过「实时」两种投递状态（双状态渲染已验证） | PASS | {"补传":true,"实时":true} |
| 18 | 整个过程无 JS 控制台错误 | PASS | 0 条 |

## 指标 / 时延

| 指标 | 值 | 备注 |
| :-- | :-- | :-- |
| 资源加载 error 日志数（含 favicon 404，仅记录） | 3 条 |  |

## 截图

- `evidence/week14/01_offline_banner.png`（70824 B）
- `evidence/week14/02_sources_backfill_card.png`（186062 B）
- `evidence/week14/03_history_backfill_badges.png`（276128 B）
- `evidence/week14/04_sources_live_card.png`（179744 B）

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +5 ms | 2026-12-17T05:48:03.723Z | /api/offline_status | {"banner_text":"云端大模型不可用：已切换至本地安全推理 \| ⚠️ 设备缓存已满：已丢弃 37 条最旧观测（本地缓存 0/90）","cloud_available":false,"device_cache":{"capacity":90,"count":0,"device_id":"group01_esp32s3eye","drops":37,"full":false,"receive_time":"2026-12-17T13:46:09.046004"},"dual_state":{"capacity":90,"count":0,"drops":37,"state":"synced","text":"本地已保存记录均已送达：远端累计接收 2205 条（设备本地缓存 0/90）"},"offline_mode":true,"server_received":2205,"unknown_delivery_count":0} |
| +160 ms | 2026-12-17T05:48:03.878Z | 读取离线横幅 | offline-banner visible \| 云端大模型不可用：已切换至本地安全推理 \| ⚠️ 设备缓存已满：已丢弃 37 条最旧观测（本地缓存 0/90） \| {"w":1420,"h":34,"display":"block"} |
| +399 ms | 2026-12-17T05:48:04.117Z | 运行 tools/backfill_fixture.py |  \| PASS: 2 行均为 delivery_status=recovered + data_origin=simulated \| 注意：这是状态注入结果，前端会显示「🧪 注入样例」标记；实物断网补传仍未验证。 \|  |
| +760 ms | 2026-12-17T05:48:04.478Z | 历史表行数 | 200 行；首行=2021 -0.92 0.37 -0.74 2026-12-15 14:35:27 📡 真实设备 📦 补传；末行=2220 0.11 -0.21 9.82 2026-12-17 13:48:04 🧪 注入样例 📦 补传 |
| +938 ms | 2026-12-17T05:48:04.656Z | [注入] 实时上行 | status=200 {"kept_row_id":null,"replay":false,"server_time":"2026-12-17 13:48:04","status":"ok"} |

## 说明 / 数据来源标注

- 「断网」是用 app.py 既有开关 ENABLE_CLOUD_INFER=false 构造的配置级离线（OFFLINE_REASON=no_api_key），不是真的拔网线；横幅文案因此是「云端大模型不可用：已切换至本地安全推理」。
- 页面里不存在「本地已保存、远端待接收」这句字面文案：服务端只收到已补传成功的数据，没有「待接收」这个状态。等价语义由「📦 已接收（补传）+ 原始时间」「✅ 已接收（实时）」两种卡片状态承担（本用例已断言两者互斥切换）。真机断网环形队列本身需实物复测，不在本证据范围内。
- 补传行与实时行都用 data_origin=simulated 注入，页面打了「🧪 注入样例」标记；不能当成真机断网补传。
- 注意：该库同时被主代理会话的真机联调写入（accelerometer 里有真实设备行），本用例的注入行已用 data_origin=simulated 区分。
