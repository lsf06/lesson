# 第15周：真实抓包 + 同一事件重放去重（现场实测）

> 2026-12-15 ｜ 版本 `68372a7017f1dd8d17f0f6730ef344f4206dc7bb`
> 抓包：`pktmon`（Windows 内置）｜重放：`tools/replay_capture.py`
> 归档：`evidence/week15/replay_capture2.pcapng`、`evidence/week15/replay_payloads/`、`evidence/week15/replay_http_*.json`、`evidence/week15/replay_before_20261215.json`、`evidence/week15/replay_after_20261215.json`

## 1. 先说清楚一件事：没有用 `tcpreplay`

这是本次唯一偏离任务书的地方，必须写在最前面。

**任务书写的是「tcpreplay / 脚本原包重放 3 次」。实测后确认 `tcpreplay` 在本场景不适用**：

板子每次上行走**新建的短连接**（`main.c:1010` `keep_alive_enable = false`），抓包实测每次客户端端口都不同（52841、52842、52843、52844、52845）。`tcpreplay` 把旧包原样注入时：

- 序列号、ACK、TCP 时间戳全部对不上当前内核的 TCP 状态 → 包被丢弃
- 连接早已 FIN 关闭 → 内核回 `RST`，包**到不了 Flask 应用层**

结果会是：`dedup_check` 前后都是 0 新增，但那是**「包没进去」**，不是**「去重生效」**。拿这个当证据就是假的。

**所以本次拆成两件事，各自证明各自的结论**：

| 证据 | 证明什么 | 手段 |
|---|---|---|
| `replay_capture2.pcapng` | 请求**真实存在于链路**，带真实 `original_ts` | `pktmon` 抓包 |
| `replay_http_*.json` | 同一事件进应用层多次，**库内只留 1 行** | 用抓到的真实 payload 走 HTTP 重放 |

第一条证明"包是真的"，第二条证明"去重是真的"。两条合起来才等价于任务书想验证的东西。

## 2. 第一次抓包作废（如实记录）

第一次抓包（14:22）得到 16 个包，逐包解析后发现：

```
#01~#16 全部 TCP [...S] payload=0
即 16 个包全是 SYN 建连请求，一个字节的 HTTP 数据都没有
端口 52770 连发 3 次 SYN、52772 连发 3 次 —— 典型连接失败重传
```

**根因**：Flask 服务在 14:21:45 就退出了（用 `&` 启动，父 shell 退出时被带走），抓包从 14:22 开始，板子在反复连一个死掉的服务。

这份 pcap 已保留为 `replay_capture.pcapng`，**不作为证据**，只作反面记录。如果当时不查这一步，直接写"抓了 16 个包"就是拿空壳当证据。

**连带后果（真实损失）**：服务中断期间板子缓存打满，`cache_drops=124`，即**丢弃了 124 条最旧观测**（`/api/offline_status` 实测）。这是操作失误造成的真实数据丢失，不是系统缺陷。

## 3. 抓包结果（第二次，有效）

`pktmon` 参数：过滤 `port 5000`，`--comp nics`，抓 60 秒。

| 项 | 值 |
|---|---|
| 数据包总数 | **87** |
| 包丢弃计数 | **0** |
| TCP 标志分布 | S=36, A=21, PA=14, FA=5, SA=5, FPA=5, R=1 |
| 完整上行会话 | **5 次**（客户端端口 52841~52845） |
| 提取到完整 HTTP 请求 | **4 条**（第 5 条在抓包截止时未收完，未计入） |

解析链路：802.11 数据帧 → LLC/SNAP(`AA AA 03`) → IPv4 → TCP → HTTP。
**为什么要自己写解析器**：本机 `tshark`/`scapy`/`pyshark`/`Npcap` 一个都没有；且 `pktmon` 导出的是 **802.11 帧不是以太网帧**，通用工具按以太网解析会全部错位（我第一次就踩了这个坑，协议号读出 30/44/55 一串乱数）。

## 4. 抓到的真实上行内容

4 条全部是**补传**（`request_id=OFFLINE_*`，都带 `retransmit_ts`），响应 `HTTP/1.1 200 OK`：

| # | 客户端端口 | device_time | original_ts | retransmit_ts | ax/ay/az | 响应 |
|---|---|---|---|---|---|---|
| 1 | 52841 | 14:18:04 | 1797315484 | 1797315976 | -0.91/0.37/-0.74 | 200 OK |
| 2 | 52842 | 14:18:08 | 1797315488 | 1797315979 | -0.90/0.36/-0.74 | 200 OK |
| 3 | 52843 | 14:18:12 | 1797315492 | 1797315982 | -0.91/0.37/-0.74 | 200 OK |
| 4 | 52844 | 14:18:16 | 1797315496 | 1797315984 | -0.92/0.37/-0.75 | 200 OK |

`original_ts` 是判重身份（`app.py:567-577` 的判据 `(device_id, original_ts, data_origin)`）。补传场景最容易重复入库，用它们测去重最合适。

原始 payload 导出在 `evidence/week15/replay_payloads/`，**一字节未改**——改了就不是"真实抓包的包"，而是"我编的数据"。

## 5. 重放前后对照

### 5.1 前置条件（缺一不可）

| 条件 | 实测 |
|---|---|
| 4 个 `original_ts` 已在库内 | ✅ 各 1 行，id=1985/1986/1987/1988，均 `recovered` |
| 服务在线 | ✅ 每次重放前 `HTTP 200` |
| 请求真的送达 | ✅ 12/12 次 `HTTP 200` |

**第二条踩过坑**：第一次跑重放时服务已挂，12 次请求全部 `WinError 10061 目标计算机积极拒绝`，但旧版脚本报了 **PASS**。那是**假 PASS**——库没变是因为请求一条都没进去。已修：现在「成功送达 0 次」直接判 `INVALID` 并明确拒绝出结论。4 份假 PASS 记录移到 `evidence/week15/_invalid_runs/` 留档。

### 5.2 实测结果

每条样本重放 3 次，共 12 次：

| 样本 original_ts | 送达 | 该 ts 库内行数 | 全库增量 | 重复组增量 | 判决 |
|---|---|---|---|---|---|
| 1797315484 | 3/3 | **1**（期望 1） | +0 | 0 | PASS |
| 1797315488 | 3/3 | **1**（期望 1） | +1 | 0 | PASS |
| 1797315492 | 3/3 | **1**（期望 1） | +0 | 0 | PASS |
| 1797315496 | 3/3 | **1**（期望 1） | +1 | 0 | PASS |

服务端响应体（每次都是）：
```json
{"kept_row_id":1985,"replay":true,"server_time":"2026-12-15 14:33:17","status":"ok"}
```
`replay:true` + `kept_row_id` 指向首次落库那行 —— 说明走的是"识别为重放、不插入"分支。

### 5.3 关于"全库增量 +1"

有两次全库多出 1 行，**这不是重放的锅**。查证：

```
id=2005 orig_ts=1797316024 ax=-0.9 az=-0.74 delivery=recovered origin=device recv=14:33:22
```

是板子自己那一秒补传进来的真实数据（`data_origin=device`，orig_ts 与我们重放的 4 个完全不同）。板子每秒轮询、几秒上报一次，重放窗口里它必然会插数据。

**所以判定必须看「该 original_ts 在库内行数」而不是「全库总行数」**。旧版脚本用全库差值判定，会把板子正常上行误报成"去重失败"（第 4 条一开始就被误判 FAIL）。已修。

### 5.4 终态基线

| 时点 | 总行数 | 重复组 | 多出行 |
|---|---|---|---|
| 重放前 | 1990 | 31 | 38 |
| 重放后 | 2001 | **31** | **38** |

**重复组和多出行一行没涨** —— 12 次重放没有制造任何重复。总行数 +11 全是板子在同期正常上行。

再做一层更严格的核对（数量没变可能是"旧的消失了、新的补上"，要逐组比对）：

```
前重复组集合大小: 31
后重复组集合大小: 31
两组集合完全相同? True
新增重复组: set()      消失重复组: set()
重放的 4 个 ts 出现在重复组里? False
```

即 31 个重复组**逐组完全相同**，且我们重放的 4 个 `original_ts` **没有一个**混进重复组。这比"数量未变"更强。

## 6. 复现命令

```bash
# 1) 抓包（管理员 PowerShell）
cd "D:\lesson\xiaolin\lesson-main (1)\lesson-main\evidence\week15"
pktmon filter remove && pktmon stop
pktmon filter add w15 -p 5000
pktmon start --capture --comp nics --pkt-size 0
#   ... 等 60 秒，确认板子至少上行一次 ...
pktmon stop
pktmon etl2pcap PktMon.etl --out replay_capture2.pcapng

# 2) 提取真实 payload（普通权限即可）
python week13_14_15_edge_inference/tools/pcap_extract_uploads.py \
       evidence/week15/replay_capture2.pcapng --emit evidence/week15/replay_payloads

# 3) 重放（确认 5000 在线）
python week13_14_15_edge_inference/tools/replay_capture.py replay \
       --payload evidence/week15/replay_payloads/payload_group01_esp32s3eye_1797315484.json --times 3

# 4) 基线
python week13_14_15_edge_inference/tools/dedup_check.py --json evidence/week15/replay_after_20261215.json
```

## 7. 没做到 / 做不了的（不粉饰）

1. **`tcpreplay` 原包重放没做**，理由见第 1 节——不是偷懒，是在 TCP 短连接场景下它证明不了去重（包会被内核丢）。若答辩要求必须出现 `tcpreplay` 命令，需先解释这一层，否则结论不成立。
2. **空口（WiFi 无线侧）帧没抓到**。`pktmon --comp nics` 抓的是本机网卡视角，看不到板子与路由器之间的空口流量。要抓空口需网卡进 monitor 模式 + Npcap/AirPCAP，本机都没装，且需管理员权限。
3. **PC 开热点方案没采用**。板子 `WIFI_SSID` 写死在 `main.c:45`（`"Xiaomi_037C"`），改连热点需重烧固件。沿用现有 WiFi，抓到的仍是真实设备链路，证据效力不受影响。
4. **`cache_drops=124`**（服务中断期间丢弃的最旧观测）已发生且不可恢复。这是操作失误的后果，不是设计缺陷，但数字必须如实记录。
5. **只验证了 4 条样本**，不是全量。板子历史补传数据（1975 行里的大量 `recovered`）没有逐条重放——成本不成比例，且判重逻辑对所有 `original_ts` 一视同仁。
6. **历史 31 组 38 行重复仍保留**，本次只证明"新重放不再产生重复"，没有清理历史脏数据。清理需人工确认哪行该留（`dedup_check.py --apply` 会真删，默认 dry-run）。

## 8. 与 2026-12-14 那份记录的关系

`evidence/week15/REPLAY_DEDUP_20261214.md` 第 7 节写着"真实抓包重放仍未做：本次是同 payload 重发，差别在于没经过真机链路"。

**本文件补的就是这个缺口**：这次 payload 来自 `pktmon` 抓的真实链路包，含真实 `original_ts` 与 `retransmit_ts`，不是手工构造的 fixture。两份记录合起来才是完整的第15周去重证据链。