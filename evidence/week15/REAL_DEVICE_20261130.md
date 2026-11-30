# 第15周 设备端防重放 / 过期任务 · 真机复验（2026-11-30）

> 目的：关闭 §12.5 待办 #4「设备端防重放 / `expire_at` 比对只有开发者自测，无该项实机留证」。
> 做法：烧当前主线固件 `week13_14_15_edge_inference/esp32_firmware`（含 Week15 的 `last_executed_request_id` 去重与 `expire_at` 比对），用真板跑三个场景，四源对照：串口 / Flask 日志 / `collection_requests` 原始行 / 时序 JSON。

## 1. 环境

| 项 | 实测值 |
|---|---|
| 板子 | ESP32-S3-EYE，MAC `94:a9:90:1c:6f:88`，COM4 |
| 固件 | `build/qma6100_wifi_upload.bin` = **1,090,080 B**（app 分区 1.5 MB，剩 29%），ESP-IDF v5.4.4 |
| 服务器 | `week13_14_15_edge_inference/server/app.py`（v1.4，真实 LLM/VLM 配置），`0.0.0.0:5000` |
| 板端 IP | 10.1.41.175，`/api/pending_request` 轮询 ≈**1.2 s/次**（串口 `polls=32` / 39 s） |
| 复验时间 | 2026-11-30 09:11:20 ～ 09:11:52 |
| 原始产物 | `serial_week15.log`、`flask_week15.log`、`scenario_results.json`、`scenario_console.log`、`flash_week15.log` |

## 2. 场景一：正常采集（基线）

- `POST /api/request_collection` → `20261130_091136_4E9537`（`expire_at = 1796001156`）
- 状态迁移实测：`PENDING`（t+0.03 s）→ `RECEIVED`（t+0.71 s）→ `COMPLETED`（t+0.88 s）
- 串口：`REQUEST [20261130_091136_4E9537]: ax=-0.76 ay=0.37 az=-1.05 @ 2026-11-30 09:11:25`
- 服务端：`Upload: request_id=20261130_091136_4E9537 COMPLETED`

## 3. 场景二：重复投递同一 request_id → 设备端跳过（核心）

**注入方式（明确标注为状态注入，不伪造结果）**：把已被设备执行过的 `20261130_091136_4E9537` 在 DB 里改回 `status='PENDING', completed_at=NULL`，让服务端再把它下发给同一块板子——模拟"网络恢复后旧命令再次到达"。

| 观测点 | 实测 |
|---|---|
| 串口 | `W (40468) MAIN: Duplicate request_id skipped: 20261130_091136_4E9537` |
| 数据表 | `accelerometer` 行数 84 → 84（**Δ=0**，没有重复采集/重复上传） |
| 请求状态 | 停在 `RECEIVED`（`completed_at=NULL`），未被第二次写成 COMPLETED |
| 服务端 | 该 request_id 只有 09:11:37 一条 `COMPLETED` 日志，没有被二次执行 |

结论：**同一 request_id 第二次到达时，设备端判重跳过、不再采集、不再上传**；这是"事件重复到达不重复提醒"在设备侧的实物证据。

## 4. 场景三：过期任务 → 设备拒绝执行、只回 EXPIRED 收据

**注入方式**：`POST /api/request_collection` 创建 `20261130_091151_3C6C0B`（服务端默认 `expire_at = now+60`），随后**立即**把 `expire_at` 改成 `now−30`（`1796001081`），使板子在下一次轮询时拿到的是"已过期"的任务。

| 观测点 | 实测 |
|---|---|
| 串口 | `W (54218) MAIN: Task expired, skipped: request_id=20261130_091151_3C6C0B now=1796001100 expire_at=1796001081` |
| 回执 | 串口后紧接设备 `POST /api/upload {status:"EXPIRED", request_id:...}` |
| 服务端 | `Task expired receipt recorded: request_id=20261130_091151_3C6C0B (was=RECEIVED)` |
| DB | `status='EXPIRED', completed_at='2026-11-30 09:11:51'`（`UPDATE ... WHERE status IN ('PENDING','RECEIVED','TIMEOUT')` 命中） |
| 时序 | `PENDING`(t+0.02 s) → `RECEIVED`(t+0.74 s) → `EXPIRED`(t+0.91 s) |
| 副作用 | 该请求**没有**产生加速度行（EXPIRED 分支在写库前 return），旧观测不会被冒充成本次完成 |

结论：**过期控制命令不执行，但"已过期"这件事必须回执并落库**——大纲"补传的观测仍可作为历史记录，过期控制任务不能继续执行"在设备侧成立。

## 5. 口径与局限（必须同时说明）

1. 场景二/三用的是**服务端状态注入**触发（改 DB 字段 / 改 expire_at），不是"真实网络分区后旧包重放"；真实网络分区下的**重放包**未抓包证明。可补验方式：抓包重放（`tcpreplay` / `mitmproxy`）——需要用户提供可控网络环境。
2. 设备端判重表在 **RAM**（`last_executed_request_id` 单条、重启失效），因此"重启后再收到同一 request_id"仍会执行；这是设计取舍，不是缺陷，但验收时不能说"永久幂等"。服务端 `BEGIN IMMEDIATE` + `COMPLETED` 幂等是兜底。
3. 设备时钟比服务器慢约 11 s（PC 时钟快约 12 s，见 `evidence/week01/REAL_DEVICE_20261130.md` §6），`now > expire_at` 比较本身仍成立（差值 19 s > 偏差 11 s），但**越接近边界越不可靠**，建议先校时再测边界用例。
4. 本轮只证明了"设备端跳过 + 服务端记录 EXPIRED"，**没有**重跑"重复到达不重复提醒"的提醒侧（第12周 `user_preferences` 去重）——那部分仍以既有 fixture 证据为准。

## 6. 结论

第15周"设备端防重放 / 过期不执行"由 C 级（仅自测）升级为**有实物证据**：串口 `Duplicate request_id skipped` 与 `Task expired, skipped` 两条原始日志 + 服务端 `Task expired receipt recorded` + DB `EXPIRED/completed_at` + `accelerometer` Δ=0，四源对得上。§12.5 待办 #4 关闭。
