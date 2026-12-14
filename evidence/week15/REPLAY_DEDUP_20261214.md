# 第15周缺陷修复：同一事件重放重复入库（前后实测对照）

> 2026-12-14 ｜ 脚本 `week13_14_15_edge_inference/tools/test_replay_dedup.py`（同一份脚本跑两次）
> 结果原件：`replay_dedup_20261214_before.json` / `replay_dedup_20261214_after.json`

## 1. 缺陷是什么

库内 `accelerometer` 有 **id 1484 / 1485** 两行：`device_id` 相同、`original_ts` 相同、三轴数值相同，却是两行。
即**同一个设备事件被记了两次**。

原因：老代码只按 `request_id` 判重（`request_id` 已 `COMPLETED` → 幂等丢弃）。
但设备**重传时 `request_id` 可能为空或已换**，身份就丢了；而真正标识"同一事件"的是 **`original_ts`**（设备侧原始事件时间，重放时不变）。

后果：库里行数虚增，`/api/history`、计数、补传统计都会被同一事件多算一次；如果迟到的那次数值被改过，还会覆盖"第一次的真实值"。

## 2. 怎么测的（不碰证据库、不出网）

- 用真实端点 `POST /api/upload`（Flask `test_client`，不是伪造返回值）；
- `DB_PATH` 指向**临时 sqlite**，`vps_forward`/`vps_bridge` 置 `None` —— 测试数据绝不出网、绝不写仓库证据库；
- 同一 `device_id`（`TEST_REPLAY_W15`）连续上报 4 次：

| 步骤 | 动作 | 期望 |
|---|---|---|
| ① | 首次上报 `original_ts=1765000000`，`ax=-0.75` | 落 1 行 |
| ② | 原样重放（同 ts、同数值） | 不新增 |
| ③ | 同 ts 但 `ax=0.11`（迟到覆盖的典型形态） | 不新增，且**不能**改掉 ① 的 -0.75 |
| ④ | 新事件 `original_ts=1765010000`，`ax=0.33` | 新增 1 行 |

## 3. 前后对照（实测数字）

| 步骤 | 修复前 | 修复后 |
|---|---|---|
| ① 首报 | 1 行 | 1 行 |
| ② 原样重放 | **2 行** | **1 行** |
| ③ 同 ts 改数值 | **3 行** | **1 行** |
| ④ 新事件 | 4 行 | 2 行 |
| 重放多插入的行数 | **2** | **0** |
| `TS0` 最终保存的 `ax` | -0.75 | -0.75 |
| 响应体 | `{"status":"ok","server_time":...}` | `{"status":"ok","server_time":...,"replay":true,"kept_row_id":1}` |

修复前多记了 2 行，同一事件在库里变成 3 行 —— 与 id 1484/1485 的现象一致，缺陷可复现；修复后为 0。

## 4. 改了什么（`week13_14_15_edge_inference/server/app.py`，upload 内）

```python
# 判据：(device_id, original_ts, data_origin)。original_ts<=0 的老固件不参与（识别不了身份，宁可留档）
if _orig_ts_val > 0:
    dup = c.execute('SELECT id, ax, ay, az FROM accelerometer '
                    'WHERE device_id=? AND original_ts=? AND IFNULL(data_origin,\'device\')=? '
                    'ORDER BY id LIMIT 1',
                    (device_id, original_ts, data_origin)).fetchone()
    if dup: replay_of_row = dup['id']

if replay_of_row is None:      # 重放不插入
    c.execute('INSERT INTO accelerometer ...')
```

**为什么判据里要带 `data_origin`**：测试注入 fixture 的 `original_ts` 取 `now-delay`，可能与**真机同一秒**撞上（库内确实有这种组：ids 1036/1038 = device+simulated），
那不是"同一事件重放"。`tools/backfill_fixture.py` 在 2026-12-10 已经踩过一次"只按 original_ts 匹配、误吞真实设备数据"的坑，这里不重犯。

配套两条（同一处逻辑的自然延伸）：
1. 重放**不再转发公网**（否则公网会把同一事件算成两条）；
2. 响应体加 `replay` / `kept_row_id`，回执可自查"这条被当成重放了"。

## 5. 回归（改完立刻跑）

| 回归项 | 结果 |
|---|---|
| `week13_dashboard` | PASS 13/13 |
| `week13_dev_infer_capability` | PASS 14/14 |
| `week14_offline` | PASS 18/18 |
| `week14_offline` 的补传注入（`backfill_fixture.py`，`original_ts=now-delay-i`） | 正常落库，未被误判为重放（时间戳每次不同） |
| `week02_request_collection` | PASS 11/11 |
| `week11_context_layers` | PASS 25/25（本次另一处改动，见 `evidence/week11/CONFLICT_SAMPLES_20261214.md`） |

## 6. 历史重复行有多少（dry-run 实测，**一行没删**）

`python week13_14_15_edge_inference/tools/dedup_check.py --json evidence/week15/dedup_dryrun_20261214.json`：

| 项 | 实测值 |
|---|---|
| 库内总行数 | 1496 |
| 重复组（同 `device_id`+`original_ts`） | **31 组** |
| 多出来的行 | **38 行**（占 2.5%） |
| 最严重的形态 | 同一 `original_ts` 记了 **3 行**（如 ids 1459/1460/1461、1440/1441/1442） |
| 已知的那一组 | ids **1484 / 1485**（`original_ts=1797231537`） |
| 跨来源相撞 | ids 1036/1038（device + simulated）—— 正是判据要带 `data_origin` 的原因 |

所以缺陷不只 1484/1485 这一处，是 31 组 38 行；**比之前以为的范围大**，这里如实写出来。

历史行本次**全部保留**：删数据不可逆，而且"哪行该留"会影响已完成任务的统计，需要人确认。
需要清理时（默认只报告，`--apply` 才真删，每组保留 id 最小的一行）：
```bash
python week13_14_15_edge_inference/tools/dedup_check.py            # dry-run
python week13_14_15_edge_inference/tools/dedup_check.py --apply    # 确认后执行
```

## 7. 还缺的

- 真实**抓包重放**（同一个 UDP/TCP 包重发）仍未做：本次是"同一 payload 重发"，差别在于没经过真机链路；
- 第15周大纲要求的"重复不重复提醒"（提醒层面）与"入库层面"是两件事，本文件只解决**入库**；提醒抑制的证据在 `evidence/week12/`。
