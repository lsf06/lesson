# 第13周收尾：设备端推理取证（2026-12-15 晚）

> 本轮结论：**设备端推理链路已实测打通并归档**。
> 但「断网后仍运行」这一条**仍未验证**——按用户决定不再做断网实测。
> 第13周评分从 76 → **82**（说明见 §6）。

## 1. 这一轮解决了什么

### 1.1 板子上烧错了固件（根因）

这是本轮最关键的发现，也解释了为什么一整天「板子 ping 得通、系统却全不通」。

- `flask.log` 显示板子最后真实请求停在 `14:38:37`，之后 3 小时无任何请求
- 但 `ping 192.168.31.137` 一直通，串口还在持续打印 `UPLOAD [n]: ax=...`
- 搜全仓发现 `UPLOAD [%lu]:` 这个打印格式**只存在于 `week1_periodic_upload`**
- 而 `week1` 固件的上传目标是 `UPLOAD_TARGET_VPS` =
  `http://123.58.43.162/groups/linsufan/api/upload`（公网）

也就是说：板子上跑的是**第 1 周的周期性上报固件**，它把数据发往公网 VPS，
完全不碰本机 Flask 的 5000 端口，也不响应第 13 周的 `/api/pending_request`。
所以：
- Flask 日志里当然一条板子请求都没有（不是网络问题）
- 点「拍照」必然超时（板子不认这个请求）
- `sensor` 数据永远 stale

**处置**：刷回第 13 周固件。刷前做了 8MB 全片备份
（`evidence/week13/firmware_backup_pre_flash/full_8mb_20261215.bin`，
SHA256 `44add2078a1bceef141f2be577bfc58f6c96c55a144a8cac8c4cd07a154454b0`）。

刷后串口立即出现第 13 周特征行为：

```
I (20539) MAIN: Poll response (22 bytes): {"has_request":false}
```

`cache_count=0&cache_drops=0` —— 之前积压的 27 条离线缓存也一并清空了。

### 1.2 设备端推理实测数据

刷对固件后，点一次「拍照」，拿到真实的板端推理结果：

```json
{
  "framework": "ESP-DL (esp32-s3, on-device)",
  "label": "cat",
  "score": 0.6188,
  "infer_ms": 3302,
  "model": "catdog_mobilenet_v2",
  "image": "capture_20261215_181551.jpg"
}
```

三个关键点，说明这是**设备端真算**而不是服务端造假：

1. **`infer_ms = 3302`**：3.3 秒。这是 ESP32-S3 跑 MobileNetV2 的典型耗时；
   服务端模拟推理不会产生这种量级的真实耗时。
2. **`framework = "ESP-DL (esp32-s3, on-device)"`**：框架字段直接标明运行位置。
3. **`image` 与本次拍照的 `filename` 是同一张**（`capture_20261215_181551.jpg`），
   说明是同一次拍摄的同一次推理，不是拿历史结果顶替。

同轮连拍两次，`infer_ms` 分别是 **3295ms / 3302ms**，`score` 分别 **0.6549 / 0.6188**
——数值不同、耗时稳定，符合真实推理的特征（若写死则两次会完全一致）。

### 1.3 页面无外网依赖（已实测）

扫描页面所有 `script[src] / link[href] / img[src]`，
白名单（127.0.0.1 / localhost / 192.168.x）之外的外网资源 = **0 个**。

这条很有价值：它说明断外网时**页面本身不会残**。
配合第 1 节的设备端推理，第 13 周「本地推理与反馈」的两块拼图都在了。

## 2. 没有做到的（必须说清）

**「关闭外网后，指定本地推理与反馈仍运行」这一条没有实测。**

- 当前是联网态（外网 canary 三个全通：baidu HTTP 200、github HTTP 200、miui 204）
- 用户明确决定：第 13 周不再做断网实测，只把脚本改对并收尾
- 所以归档里 `scenario = "online"`，结论里明确列出：
  `✘ "断网后设备端推理仍运行"（本轮外网是通的，不能归因于断网）`

**为什么不给这一条打勾**：脚本虽然证明了「页面无外网依赖」+「设备端推理可用」，
但这两件事合起来**不等于**「断网后仍运行」。后者需要真断一次外网才能证。
按仓库自己的证据等级定义，本轮属于 **B**（机制在、缺外部条件），不是 A。

## 3. 脚本改对了什么

`tools/ui_evidence/week13_offline_shots.mjs` 本轮修了三个缺陷：

### 缺陷①：拿配置态冒充网络探测（上一轮已修，本轮验证有效）

原 `netSnapshot()` 只读 `/api/offline_status` 的 `cloud_available`。
但 `server/app.py:2799` 明确写着「仅检查配置（不 ping 外网）」——
它反映的是 `ENABLE_CLOUD_INFER` 开关 / 有无 API key / 上次调用是否失败，
**不是当下外网通不通**。断网后跑可能仍 `true`，不断网跑也可能 `false`。

现改为真发探测，三类分开记：
- 外网：3 个 canary（baidu / api.github.com / miui generate_204）
- 局域网：ICMP ping（不是 HTTP）
- 本机：Flask 已知端点

### 缺陷②：局域网探针探错对象（上一轮已修）

原来对板子发 HTTP GET。但 ESP32-S3-EYE 在本项目里是 **HTTP 客户端**，
自身不监听 80（实测 `:80 → HTTP=000`，`:8080 → HTTP=502`），
对它发 GET 永远不可达，会把「板子在线」误判成「局域网断」。

### 缺陷③：ping 结果因编码问题读不出来（本轮修）

上一轮改用 ping 后仍报「局域网不通」，但同一轮**拍照却成功了**——
链路明明是通的。查出来是编码问题：

中文 Windows 的 `ping` 输出是 **GBK**，而 `execFile` 默认按 utf8 解码，
中文全成乱码，正则 `/(?:已接收|Received)\s*=\s*([1-9])/` 永远不匹配。

改法：只匹配 ASCII 的 `TTL=`（GBK 与 UTF-8 下字节相同，不受编码影响），
并改用 `encoding: 'buffer'` + `latin1` 逐字节映射，避免解码丢信息。

修后同一台板子判定正确：`局域网 192.168.31.137 (ping) → 可达`。

### 新增：场景自动标注，不再冒充断网

脚本现在会自己判断并写入 `scenario` 字段：

| scenario | 含义 | 能否声称"断网后仍运行" |
|---|---|---|
| `offline` | 外网不可达 + 局域网可达 | ✅ 可以 |
| `online` | 外网可达 + 局域网可达 | ❌ 不可以，只能证明"设备端推理可用" |
| `device_down` | 局域网也不可达 | ❌ 板子掉了，什么都证不了 |

并在结尾分两栏打印「能证明 / 不能证明」，避免读归档的人误解。

## 4. 产出文件

| 文件 | 说明 |
|---|---|
| `facts_baseline_20261215101530.json` | 本轮事实数据（含 3 类网络探测、device_vision 完整结果） |
| `01_before_capture_baseline_*.png` | 拍照前页面 |
| `02_capture_result_baseline_*.png` | 拍照后（含设备端推理结果展示） |
| `03_sources_vision_baseline_*.png` | 多源状态页（device_vision 卡片） |
| `firmware_backup_pre_flash/full_8mb_20261215.bin` | 刷机前全片备份，可回滚 |
| `OFFLINE_ATTEMPT_20261215.md` | 上一轮（未跑成）的如实记录，保留不改 |

## 5. 复跑方式

```bash
# 联网态取证（当前方式，证明设备端推理 + 页面无外网依赖）
node tools/ui_evidence/week13_offline_shots.mjs --tag baseline --seconds 90

# 若将来真断网，同一条命令换 tag 即可，脚本会自动识别并升级结论
node tools/ui_evidence/week13_offline_shots.mjs --tag offline --seconds 120
```

跑前确认板子在线，判据不是 ping，而是：
- `flask.log` 有 `192.168.31.137 - "GET /api/pending_request"`
- 点拍照后 `/api/source_states` 的 `device_vision` 变 `success`

## 6. 评分调整：76 → 82（+6）

| 项 | 变化 | 理由 |
|---|---|---|
| 设备端真机推理 | +6 | 刷对固件后实测拿到 `infer_ms=3302 / model=catdog_mobilenet_v2`，A 级真机证据 |
| 断网实测 | 0 | 仍未验证，不加分；此前已扣的 6 分不返还 |

**为什么不是 +12（把断网那 6 分也算上）**：
断网实测确实没做。本轮证明的是"设备端推理可用"，不是"断网后仍可用"。
这两件事在大纲第 13 周当堂验证里是同一句话，但证据强度差一层。
按仓库自己的 A/B/C 定义，本轮是 B，不是 A。等真断一次网再补那 6 分。

### 顺带修掉一个会误导的旧记录

`evidence/week3/facts_wan_only_20261215060932.json`（本轮已删）当时 `page_changed=false`、
`event_id` 前后都是 `20261215_140245_DADE`、`server_received` 1939→1939，
但旧版脚本仍写 `remote_acked: true`——因为 `/api/trigger_status` 返回的是
"最新一条事件"，那条 14:02 的旧事件状态本来就是 `REMOTE_ACKED`。
人根本没按键，归档却像"验证通过了"。这条已在第 3 周脚本里修掉（见 `week03_button_shots.mjs`）。