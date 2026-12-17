# A5 第18周 断网恢复补传 —— 真机实测（2026-12-17）

> 执行：2026-12-17 13:23:56 断 WLAN → 13:24:49 恢复，断网约 53 秒
> 板子：`group01_esp32s3eye` @ `192.168.31.137`（在线，ping 0% 丢包）
> 本机：`192.168.31.214`（WLAN，与固件 `main.c:47` 里写死的服务器地址一致）
> 串口原始日志：`evidence/week18/A5_reconnect_20261217.log`（1366 行）
> 结构化数据：`evidence/week18/A5_OFFLINE_RECOVERY_20261217.json`

---

## 1. 怎么做的

计划中的方式是"人跑到板子旁边拔网线"，实际操作改成了**在本机侧断开 WLAN**：

```powershell
netsh wlan disconnect                          # 13:23:56，断网开始
# ... 等 53 秒 ...
netsh wlan connect name="Xiaomi_037C"          # 13:24:49，网络恢复
```

**为什么这等价于大纲要求的场景**：板子和服务器之间是一条 WiFi 局域网链路，
本机断开 WLAN 后，板子发往 `192.168.31.214:5000` 的 HTTP 请求必然失败
（串口日志里是 `ESP_ERR_HTTP_CONNECT err=0x7002` 与 `fetch_headers failed`），
触发路径与"拔网线/关热点"一致，都是 `main.c:1106` 那条 `wifi_ok == false` → 本地缓存分支。

**差异（如实说明）**：本次是**服务端所在主机**离网，不是板子自己离网。
两种情况下板子看到的都是"服务器不可达"，固件走同一分支；
但如果要验"板子自身 WiFi 掉线"，那需要拔板子电源侧或关热点，本轮没做。

---

## 2. 断网期间：板子没有停，改为本地缓存

串口连续输出（节选）：

```
13:24:35 E MAIN: Poll: HTTP open failed: ESP_ERR_HTTP_CONNECT (err=0x7002)
13:24:35 W MAIN: Server unreachable (10 consecutive failures), collecting for local cache (queue=8/90)
13:24:36 REQUEST [LOCAL]: ax=-0.73 ay=0.33 az=-1.05 @ 2026-12-17 13:24:35
13:24:36 I MAIN: Cached locally (queue=9/90)
13:24:40 W MAIN: Server unreachable (11 consecutive failures), collecting for local cache (queue=9/90)
13:24:40 REQUEST [LOCAL]: ax=-0.73 ay=0.33 az=-1.06 @ 2026-12-17 13:24:39
13:24:40 I MAIN: Cached locally (queue=10/90)
```

板子每 4 秒继续采集一次，队列从 `8/90` 稳增到 `10/90`，**采样没有中断**。

---

## 3. 恢复后：自动重连并把缓存全部补传

```
13:24:46 I UPLOAD OK (recovered, delay=42s)
13:24:48 I UPLOAD OK (recovered, delay=35s)
...
13:24:53 I UPLOAD OK (recovered, delay=9s)
```

服务端入库 11 条（id 2203–2213），全部 `data_origin=device`，没有一条是注入的。
之后 `Poll response {"has_request":false}` 恢复正常，说明重连后回到正常轮询。

**结论：A5 的机制闭环成立** —— 断网期间不丢采集、恢复后自动补传、原始时间保留。

---

## 4. 但这次实测抓到一个真缺陷：补传数据被冒充成"实时"

11 条里只有 4 条标了 `recovered`，另外 **7 条标成了 `live`（实时）**：

| id | device_time | server_time | delay | 入库状态 | 真值 |
|---|---|---|---|---|---|
| 2203 | 13:24:03 | 13:24:46 | 42 s | recovered | recovered |
| 2204 | 13:24:07 | 13:24:46 | 39 s | recovered | recovered |
| 2205 | 13:24:11 | 13:24:48 | 35 s | recovered | recovered |
| 2206 | 13:24:15 | 13:24:48 | 32 s | recovered | recovered |
| **2207** | 13:24:19 | 13:24:49 | **29 s** | **live** ❌ | recovered |
| **2208** | 13:24:23 | 13:24:50 | **25 s** | **live** ❌ | recovered |
| **2209** | 13:24:27 | 13:24:50 | **23 s** | **live** ❌ | recovered |
| **2210** | 13:24:31 | 13:24:51 | **19 s** | **live** ❌ | recovered |
| **2211** | 13:24:35 | 13:24:51 | **16 s** | **live** ❌ | recovered |
| **2212** | 13:24:39 | 13:24:52 | **12 s** | **live** ❌ | recovered |
| **2213** | 13:24:43 | 13:24:53 | **9 s** | **live** ❌ | recovered |

这 11 条**全部**是断网期间采集、联网后补传的，没有一条是实时上报。
判成 `live` 的原因是服务端只看 `retransmit_ts - original_ts > 30s`：
断网 53 秒、恢复后按 2 秒/条的速度补传，越靠后的条目排队时间越短，掉到 30 秒以下就被判成实时。

**这正是大纲第14/15周明令禁止的「旧数据冒充实时」**，不是显示瑕疵。
按当前代码，只要断网时间不太长（缓存条目少、补传快），这个缺陷就必然出现。

---

## 5. 已修

| 位置 | 改动 |
|---|---|
| `esp32_firmware/main/main.c` `http_upload()` | 补传时在 payload 里带 `"status":"recovered"`（`retransmit_ts > 0` 即补传）；实时上报带 `"status":"live"` |
| `week17_migration/module/delivery_status.py` | `classify_delivery()` 新增 `device_status` 参数；**板端声明 recovered 优先**，不再只靠时间差猜 |
| `week13_14_15_edge_inference/server/app.py:610` | 把 `client_status`（原来读了但没用）传进判定函数 |

**只加严、不放宽**：设备说 `live` 但延迟超阈值，仍判 `recovered`（防设备时钟错乱）；
负延迟仍判 `unknown`。老固件不发 `status` 时退回原时间差逻辑，行为与修复前完全一致。

验证：
- 单测 `week17_migration/tests/test_delivery_status.py` **13/13 PASS**（新增 3 条，含断网 9 档延迟用例）
- 修复后 9 档延迟（9/12/16/19/23/25/29/32/35 s）全部判 `recovered`，**误判 0/9**

---

## 6. 还没做的

1. **新固件还没烧录**。改的是 `main.c`，需要 `idf.py build flash` 并重新上板跑一次同样的断网实验，
   才能说"端到端修好了"。**在烧录验证之前，这个修复只到"代码和单测层面"**。
2. **没有验"板子自己掉线"**（本轮是服务端主机离网）。要验需关闭板子所连热点。
3. **EXPIRED 分支、补传期间饿死**两项本次未一并复测。