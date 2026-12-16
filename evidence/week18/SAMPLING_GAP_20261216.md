# 第18周 §8.3 采样间隔缺口 + 空闲数据年龄口径（2026-12-16）

> 对应审计 E 项：`13:27:36–13:32:43` 约 5 分钟无新数据、板子轮询正常 → 采样是按需而非连续；
> 未做 ≥10 分钟观察；页面数据年龄在空闲时语义误导。
>
> **结论分三层，别混在一起看：**
> 1. **代码路径**：固件在线且无待办请求时不读传感器 —— 已由 `main.c` 源码路径证实（不是推测）。
> 2. **历史数据**：库里真实设备行确有大量 ≥300s 间隔 —— 已只读统计（但间隔不等于全是"在线空闲"，也包含板子离线时段）。
> 3. **≥10 分钟真机观察**：**本次没有完成**（开发板当时离线，network 源年龄约 14930s，`board_online_now=false`）。
>    已提供观察器 `tools/observe_week13_idle_gap.py` 并做过 HTTP stub 自测；等板子通电在线后运行即可补齐真机取证。
> 4. **页面口径**：已修 —— 在线空闲不再显示「🟡 过期 [已过期]」「标红」「没通电/没连上 Wi-Fi」，改为「💤 空闲（设备在线）」。

---

## 1. 固件代码证据：按需采样，在线空闲不采样

文件：`week13_14_15_edge_inference/esp32_firmware/main/main.c`（`poll_service`，约 1067–1286 行）

| 行号 | 代码/行为 | 含义 |
|---|---|---|
| 1105–1109 | `if (!wifi_ok) should_collect = true` | 断网才自主采集（进本地缓存） |
| 1112 | `request_id = http_poll_request(...)` | 在线时每秒问服务器有没有待办请求 |
| 1119–1121 | 非空缓存先 `retransmit_cached_records()` | 补传优先（缓存多时会推迟本轮请求处理；旧结论中提到的 flush-before-request） |
| 1125–1127 | `if (request_id) should_collect = true` | **只有拿到待办请求才采** |
| 1128–1134 | `else if (consecutive_poll_fail >= 2) should_collect = true` | 服务器连续不可达才缓存采集 |
| 1137–1141 | `if (!should_collect) { ... vTaskDelay(...); continue; }` | **在线且无请求 → 直接 continue，连传感器都不读**（`qma6100p_get_acce` 在第 1197 行） |

所以：设备在线、页面没人点「采集一次最新数据」时，数据年龄持续增大是**设计内正常工作状态**，不是故障。

自动校验：`tools/verify_week13_idle_age.py` 第 ⑥ 条断言上述行序（`continue` 在读传感器之前），14/14 PASS。

---

## 2. 历史真机数据缺口（只读统计，`data_origin=device`）

库：`week13_14_15_edge_inference/server/sensor_data.db`，共 1880 条真实设备行（2026-10-21 19:27:54 → 2026-12-15 14:38:10）。
脚本只读打开（`mode=ro`），不写库。

| 日期 | 真机行数 | 最大间隔(s) | ≥60s 间隔数 | ≥300s 间隔数 |
|---|---:|---:|---:|---:|
| 2026-10-21 | 5 | 45 | 0 | 0 |
| 2026-11-02 | 42 | 1057 | 6 | 1 |
| 2026-11-30 | 513 | 8842 | 18 | 12 |
| 2026-12-09 | 26 | 47 | 0 | 0 |
| 2026-12-10 | 104 | 453 | 23 | 1 |
| 2026-12-11 | 510 | 4350 | 25 | 11 |
| 2026-12-14 | 451 | 7665 | 31 | 18 |
| 2026-12-15 | 228 | 1024 | 7 | 5 |

2026-12-15 的缺口明细（server_time）：
`13:25:06→13:26:31 (85s)`、`13:27:17→13:32:45 (328s)`、`13:32:45→13:49:49 (1024s)`、
`13:50:05→14:05:23 (918s)`、`14:05:26→14:20:45 (919s)`、`14:21:41→14:24:03 (142s)`、`14:26:26→14:32:05 (339s)`。
其中 `13:27:17→13:32:45` 就是 §8.3 记录的约 5 分钟缺口（当时页面观察到 `device_cache.receive_time` 仍在刷新 = 板子在轮询）。

**口径边界**：上表只证明「采样不是连续的」；单个间隔是否发生在"在线空闲"需要当时轮询证据，DB 的 `source_states` 只留最后一条，不能回溯，所以不能把所有 ≥300s 都归因成在线空闲（部分可能是板子离线/断电）。

---

## 3. 页面空闲口径修复（2026-12-16）

### 3.1 API：`GET /api/source_states`

`week13_14_15_edge_inference/server/app.py`：

- 以 `network` 源年龄判定 `device_online`（`DEVICE_POLL_ALIVE_S = 15`，该源由 `/api/pending_request` 约每秒刷新）。
- 对按需采样源（`sensor` / `camera` / `device_inference` / `device_vision`）：当 `is_stale && device_online && status∈{success,stale}` 时返回：
  - `is_idle: true`、`stale_reason: "idle_online"`、`device_online: true`
  - `status` 仍保持 `"stale"`（兼容第17周等按 API 的 `status`/`transmission_status` 校验的旧用例）
- 设备掉线（network 年龄 ≥15s）时：`is_idle: false`、`stale_reason: "device_offline"`，此时旧数据才是真过期。
- 轮询驱动源（`device_cache`）不标 idle；`gps no_fix`、`failed` 不被 idle 掩盖。
- 顶层同时返回 `device_online` 与 `device_poll_age_s`。

### 3.2 页面：`templates/index.html`

- 多源状态卡片：空闲源显示 `💤 空闲（设备在线）` + idle 样式；年龄 `上次观测 X 前（设备在线，空闲未采样）`（不再加 `[已过期]`）；附说明「设备轮询在线；该源按需采样，空闲时不产生新观测（不是故障）」。
- 顶部 DEVICE 年龄：在线空闲时显示 `HH:MM:SS (N 分钟前) · 空闲`、颜色转暗灰，title 解释按需采样/可点采集按钮；掉线时仍按原规则橙/红告警。
- 采集超时提示 `devSilentHint()`：在线空闲时说「开发板在线（轮询正常）…按需采样…点采集按钮」，只有轮询断开才说「没连到这个服务器（或没通电／没连上 Wi-Fi）」。
- 顶部连接态维持既有 READY/STALE 逻辑：在线空闲显示 `● READY`，轮询断了才 `● STALE`。

### 3.3 验证结果

| 验证 | 结果 | 证据 |
|---|---|---|
| `python tools/verify_week13_idle_age.py`（临时库合成状态 + 模板/固件代码断言 + 只读历史统计 + 观察器自测） | **14/14 PASS** | `evidence/week18/SAMPLING_GAP_20261216.json` |
| UI 用例 `node tools/ui_evidence/run.mjs week13_idle_age`（注入 source_states 在线空闲/掉线两态，finally 还原） | **16/16 PASS** | `evidence/week18/assertions.json`、`report.md` |
| UI 截图（在线空闲 / 掉线过期 对照） | 已保存 | `evidence/week18/idle_age_01_online_idle.png`、`idle_age_02_offline_stale.png` |
| 回跑既有 week13/14/17 用例（`week13_dashboard` 14、`week13_dev_infer_capability` 14、`week14_offline` 18、`week17_delivery_status` 10） | 全部 PASS | `evidence/week13..17/` |

> 顺手修了 `week13_14_15_edge_inference/tools/backfill_fixture.py` 的重复运行撞车：
> 同 45s 内连跑两次时新注入 `original_ts` 会撞上上一轮 simulated 实时行的 `original_ts`，
> 被服务端按重放丢弃后工具误报 live。现在注入前读 `/api/history` 避开已用 `original_ts`；连跑两次 `week14_offline` 均 PASS。

---

## 4. 真机 ≥10 分钟观察：工具已备，本次未做（不伪造）

当前库快照：`board_online_now=false`（`network` 源年龄约 14930s，开发板未上电/未连接），因此本次运行无法现场观察。

板子通电并正常轮询时，运行：

```bash
python tools/observe_week13_idle_gap.py --base http://127.0.0.1:5000 --duration 600 --interval 5
```

- 只读 GET `/api/source_states` 与 `/api/history`，不写库；
- 每 5s 记录 `device_online`、network/sensor 年龄、最新真机 `server_time`；
- 累计「在线且无新真机观测」的连续时长，输出 `evidence/week18/SAMPLING_GAP_OBSERVE_<时间>.json`；
- 只有 `verified_10min_online_idle=true` 才代表完成 ≥10 分钟真机观察。

脚本自测：`python tools/observe_week13_idle_gap.py --self-test --duration 4 --interval 1`（本地 HTTP stub，**不代表真机**）通过，验证了「在线空闲 → 出现新观测」分类逻辑可执行。

**仍待你操作的一项**：板子上电后跑上面命令（约 10 分钟），即可把 E 的最后一块真机证据补齐。
