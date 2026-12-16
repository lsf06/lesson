# 用例证据：第18周 §8.3 按需采样空闲口径：在线空闲 ≠ 过期/失联（API + 页面）

- 用例 ID：`week13_idle_age`
- 结论：**PASS**（断言 16 条，失败 0 条）
- 运行开始：2026-12-16T06:07:52.861Z（耗时 5.1 s）
- 被测地址：http://127.0.0.1:5014/
- 服务进程：python -u -c "import app; app.app.run(...port=5014)" (PID 23772)
- 浏览器：Chrome/154.0.8037.58 (headless=new, CDP)
- 窗口：1440x1000
- 被测能力：第18周 §8.3 空闲时数据年龄语义（第13-15周主服务 /api/source_states + 页面卡片 + 顶部 DEVICE 年龄）
- 数据来源：合成 source_states 状态注入（验证渲染/判定链路），finally 还原；非真机新观测
- 真机观察：≥10 分钟在线空闲观察需板子在线，用 tools/observe_week13_idle_gap.py；本次未完成
- 端口选择：5018，避开 5000 与其他用例端口

## 断言结果

| # | 断言 | 结果 | 证据 / 详情 |
| :-- | :-- | :-- | :-- |
| 1 | A API：network 新鲜 → device_online=true | PASS | device_online=true poll_age=1.1 |
| 2 | A API：sensor 旧观测 + 设备在线 → is_idle=true / stale_reason=idle_online / status=stale（兼容旧消费方） | PASS | {"status":"stale","is_idle":true,"stale_reason":"idle_online"} |
| 3 | A API：device_cache 新鲜 → is_idle=false / success（对照） | PASS | {"status":"success","is_idle":false} |
| 4 | A 页面传感器卡片显示「💤 空闲（设备在线）」且用 idle 样式 | PASS | 💤 空闲（设备在线） \| source-card idle |
| 5 | A 年龄文案改为「上次观测 X 前（设备在线，空闲未采样）」，不出现 [已过期] | PASS | 上次观测 10分1秒前（设备在线，空闲未采样） |
| 6 | A 卡片说明「按需采样，空闲时不产生新观测（不是故障）」 | PASS | 📡 加速度传感器 💤 空闲（设备在线） 📊 值: ax=0.01 ay=-0.02 az=1 ⏱ 上次观测 10分1秒前（设备在线，空闲未采样） ✅ 已接收（实时） 设备轮询在线；该源按需采样，空闲时不产生新观测（不是故障） 来源: ESP32-S3-EYE QMA6100P @ COM4 |
| 7 | A 对照：新鲜源仍显示「✅ 正常」，不被误标为空闲 | PASS | [["📷 摄像头","💤 空闲（设备在线）"],["❓ device_cache","✅ 正常"],["🧮 设备端加速度规则推理","✅ 正常"],["🧠 设备端视觉推理（ESP-DL）","💤 空闲（设备在线）"],["📍 位置（GPS）","🔵 无有效解（非故障）"],["🌐 网络连接","✅ 正常"],["📡 加速度传感器","💤 空闲（设备在线）"]] |
| 8 | A 顶部连接态是 READY（在线待命）而非 STALE | PASS | ● READY |
| 9 | A 顶部 DEVICE 年龄带「· 空闲」且提示说明按需采样（不暗示失联） | PASS | 14:30:14 (23 小时前) · 空闲 \| 设备最近一次观测：2026-12-15 14:30:14（23 小时前）。开发板仍在轮询（在线），当前为按需采样，没有采集请求时不会产生新数据；点「采集一次最新数据」可立即采样。 |
| 10 | A devSilentHint 在线空闲时解释「轮询正常/按需采样」，不再误报「没通电/没连上 Wi-Fi」 | PASS | 开发板在线（轮询正常），已 3 小时 没有新观测：本周固件按需采样，没有待办请求时不读取传感器。点「采集一次最新数据」可让它立即采一条。 |
| 11 | A devSilentHint 掉线时才给出失联原因（离线分支保留） | PASS | 开发板最后一次上报在 3 小时前，现在没有新的上报——它没连到这个服务器（或没通电／没连上 Wi-Fi）。 |
| 12 | B API：network 5 分钟未刷新 → device_online=false | PASS | device_online=false |
| 13 | B API：sensor 不再标 idle，stale_reason=device_offline | PASS | {"status":"stale","is_idle":false,"stale_reason":"device_offline"} |
| 14 | B 掉线后传感器卡片显示「🟡 过期」+「[已过期]」（真陈旧才告警） | PASS | 🟡 过期 \| 10分5秒前 [已过期] |
| 15 | B 顶部连接态变为 STALE，DEVICE 年龄不再标「空闲」 | PASS | {"conn":"● STALE","devTime":"14:30:14 (23 小时前)"} |
| 16 | 全过程无 JS 控制台错误 | PASS | 0 条 |

## 截图

- `evidence/week18/idle_age_01_online_idle.png`（99465 B）
- `evidence/week18/idle_age_02_offline_stale.png`（93767 B）

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +60 ms | 2026-12-16T06:07:52.921Z | 备份 source_states 行 | ["camera","device_cache","network","sensor"] |
| +247 ms | 2026-12-16T06:07:53.108Z | A /api/source_states（在线空闲） | {"device_online":true,"sensor":{"status":"stale","is_idle":true,"stale_reason":"idle_online"}} |
| +459 ms | 2026-12-16T06:07:53.320Z | A 页面传感器卡片 | {"name":"📡 加速度传感器","badge":"💤 空闲（设备在线）","age":"上次观测 10分1秒前（设备在线，空闲未采样）","ageClass":"sc-age idle","cls":"source-card idle","text":"📡 加速度传感器 💤 空闲（设备在线） 📊 值: ax=0.01 ay=-0.02 az=1 ⏱ 上次观测 10分1秒前（设备在线，空闲未采样） ✅ 已接收（实时） 设备轮询在线；该源按需采样，空闲时不产生新观测（不是故障） 来源: ESP32-S3-EYE QMA6100P @ COM4"} |
| +3393 ms | 2026-12-16T06:07:56.254Z | A 顶部状态 | {"conn":"● READY","devTime":"14:30:14 (23 小时前) · 空闲","devTitle":"设备最近一次观测：2026-12-15 14:30:14（23 小时前）。开发板仍在轮询（在线），当前为按需采样，没有采集请求时不会产生新数据；点「采集一次最新数据」可立即采样。"} |
| +4781 ms | 2026-12-16T06:07:57.642Z | B /api/source_states（掉线） | {"device_online":false,"sensor":{"status":"stale","is_idle":false,"stale_reason":"device_offline"}} |
| +4783 ms | 2026-12-16T06:07:57.644Z | B 页面传感器卡片 | {"name":"📡 加速度传感器","badge":"🟡 过期","age":"10分5秒前 [已过期]","ageClass":"sc-age stale","cls":"source-card stale","text":"📡 加速度传感器 🟡 过期 📊 值: ax=0.01 ay=-0.02 az=1 ⏱ 10分5秒前 [已过期] ✅ 已接收（实时） 来源: ESP32-S3-EYE QMA6100P @ COM4"} |
| +5100 ms | 2026-12-16T06:07:57.961Z | 还原 source_states | 已恢复 4 行 |

## 说明 / 数据来源标注

- 本用例注入的是 source_states 状态，用于验证「在线空闲 vs 掉线过期」判定与渲染；不是一次真机 ≥10 分钟观察（板子当前不在线）。真机观察在板子在线时运行 tools/observe_week13_idle_gap.py。
- status 字段仍保留 API 的 stale（不破坏第17周用例对投递行与 API 一致性的校验），空闲语义由新增 is_idle/stale_reason 驱动页面显示。
