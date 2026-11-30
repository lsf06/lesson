# 用例证据：第10周 多源卡片：数据年龄/陈旧态 + no_fix 不写成故障

- 用例 ID：`week10_multi_source_states`
- 结论：**PASS**（断言 12 条，失败 0 条）
- 运行开始：2026-11-30T01:30:18.421Z（耗时 1.5 s）
- 被测地址：http://127.0.0.1:5010/
- 服务进程：python -u -c "import app; app.app.run(...port=5010)" (PID 36960)
- 浏览器：Chrome/154.0.8037.58 (headless=new, CDP)
- 窗口：1440x1000
- 数据来源：库内既有 source_states（sensor/camera/network 为 2026-10-09 批次；gps 为演示态 no_fix + 回放坐标）
- 是否改库：否（本用例只读；未调用 /api/simulate_no_fix）

## 断言结果

| # | 断言 | 结果 | 证据 / 详情 |
| :-- | :-- | :-- | :-- |
| 1 | /api/source_states 返回 4 个数据源 | PASS | 源=["camera","gps","network","sensor"] |
| 2 | 后端把 gps 标为 no_fix（不是 failed） | PASS | status=no_fix |
| 3 | 4 张数据源卡片都渲染出来 | PASS | 卡片数=4 名称=["📷 摄像头","📍 位置（GPS）","🌐 网络连接","📡 加速度传感器"] |
| 4 | 每张卡片都显示数据年龄（x秒前 / x分x秒前 / 刚刚 / --） | PASS | ["74779分57秒前 [已过期]","45800分49秒前 [已过期]","74751分35秒前 [已过期]","74779分41秒前 [已过期]"] |
| 5 | 存在「已过期」陈旧态标注（.sc-age.stale 或 [已过期]） | PASS | [["74779分57秒前 [已过期]","sc-age stale"],["45800分49秒前 [已过期]","sc-age stale"],["74751分35秒前 [已过期]","sc-age stale"],["74779分41秒前 [已过期]","sc-age stale"]] |
| 6 | 陈旧卡片带 stale 样式（左侧橙色边框 / 徽章 🟡 过期） | PASS | [["source-card stale","🟡 过期"],["source-card no_fix","🔵 无有效解（非故障）"],["source-card stale","🟡 过期"],["source-card stale","🟡 过期"]] |
| 7 | GPS 卡片存在（no_fix 用例载体） | PASS | ["📷 摄像头","📍 位置（GPS）","🌐 网络连接","📡 加速度传感器"] |
| 8 | no_fix 显示为「无有效解（非故障）」 | PASS | 🔵 无有效解（非故障） |
| 9 | no_fix 没有被写成设备故障（无「❌ 失败」、无 failed 样式） | PASS | {"badge":"🔵 无有效解（非故障）","cls":"source-card no_fix","badgeClass":"source-card-badge no_fix"} |
| 10 | no_fix 卡片仍保留上次成功的回放坐标（标注为陈旧数据） | PASS | 陈旧数据：lat=31.2304 lng=121.4737 note=回放数据-仅供演示 [74855分33秒前] |
| 11 | 库内 gps 行与 DOM 一致（status=no_fix 且有 previous_value） | PASS | status=no_fix |
| 12 | 页面无 JS 控制台错误 | PASS | 0 条 |

## 截图

- `evidence/week10/01_sources_stale_and_no_fix.png`（108918 B）

## 步骤时间线

| 相对耗时 | 时间 | 步骤 | 详情 |
| :-- | :-- | :-- | :-- |
| +36 ms | 2026-11-30T01:30:18.457Z | /api/source_states | status=200 |
| +1321 ms | 2026-11-30T01:30:19.742Z | 读取多源卡片 | [["📷 摄像头","🟡 过期","74779分57秒前 [已过期]"],["📍 位置（GPS）","🔵 无有效解（非故障）","45800分49秒前 [已过期]"],["🌐 网络连接","🟡 过期","74751分35秒前 [已过期]"],["📡 加速度传感器","🟡 过期","74779分41秒前 [已过期]"]] |

## 说明 / 数据来源标注

- gps 的坐标是库内 seed 的「回放数据-仅供演示」，无真实 GNSS 硬件；设备时间停留在 2026-10-29 演示批次。
- sensor/camera/network 卡片的数据来自 2026-10-09 的历史批次，年龄显示为「分钟级/小时级前 + 已过期」，这是真实年龄而不是新采集。
- 本用例没有调用 /api/simulate_no_fix，避免改库；no_fix 状态是库内既有状态（上次人工测试留下）。
