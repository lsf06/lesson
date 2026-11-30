# 第2周：设备离线 → 请求超时（TIMEOUT）缺陷修复与真机复验（2026-11-30）

## 1. 缺陷（本轮真机暴露，13 个服务端全中）

- 现象：把芯片停在 ROM 下载模式（应用不运行，等价"设备关机/掉线"）后创建采集请求，
  请求**永远停在 `PENDING`**，90 s 也不变 `TIMEOUT`；"关闭设备后请求等待/超时"这条当堂验证不成立。
- 根因：`_check_timeouts()` 的 SQL 写成了 Python 风格的转义：

```sql
AND (strftime('%%s',?, 'utc') - strftime('%%s',created_at, 'utc')) > ?
```

SQLite 的 `strftime` 不认识 `%%`，实测 `strftime('%%s','2026-11-30 10:00:00','utc')` 返回**字符串 `%s`**，
两边相减被强制转成 0 → `0 > 5` 恒假 → **UPDATE 永远不命中**（用 sqlite3 内存库验证过：
`strftime('%%s',...) - strftime('%%s',...) = 0`）。

- 影响面：`week1_vps_upload`、`week2`、`week3`、`week4`、`week5`、`week6`、`week7`、`week8`、`week9`、
  `week10`、`week11`、`week12`、`week13_14_15` —— **13 个 app.py 各 2 处**，全部改成 `strftime('%s', ...)`。

## 2. 修复与复验（真机）

| 步骤 | 实测 |
|---|---|
| 让设备"离线" | `esptool --before default_reset --after no_reset chip_id` → 芯片停在 ROM 下载模式，应用不运行 |
| 创建请求 | `20261130_102946_B5E69B`（10:29:46） |
| 复验（修复后） | `PENDING` → **`TIMEOUT` @ 10:29:52（t+5.7 s，阈值 5 s）** |
| DB 行 | `status=TIMEOUT, completed_at=2026-11-30 10:29:52, ax/ay/az=NULL` |
| 旧值不被误标 | `/api/latest` 仍是 `device_time=10:26:51, ax=-0.76` 的旧观测，**没有**被写成"本次完成" |
| 设备恢复 | `esptool --after hard_reset` 复位后，新请求 `2026030_103007_523781` → `PENDING→COMPLETED`（0.3 s） |
| 重复点击（API 级） | 同一秒创建两条（`20261130_102700_9C7F36` / `...F7D760`）→ 两条各自 `COMPLETED`、`completed_at` 不同，记录可追踪（前端有 3 s 倒计时拦截，正常点击不会产生双请求） |

原始产物：`TIMEOUT_OFFLINE_20261130.json/.log`、`RECOVERY_20261130.log`、
`flask_week2_timeout_fixed_20261130.log`、`flash_week2_20261130.log`。

## 3. 口径

1. "设备离线"用**芯片停在 ROM 下载模式**实现（应用不运行），等价于关机/掉线，但没有真的拔电；
   拔电复测属可选补验（需要人手插拔）。
2. 超时**不判定硬件故障**：页面/接口只报"等待超时"，不写"设备坏了"（代码里 TIMEOUT 与设备在线状态分开）。
3. 重复点击的"前端 3 s 倒计时"是第17周的改动；API 层允许两条请求，属可追踪行为，不是缺陷。
