# 第13周「只断外网」实测：本次尝试未完成（如实记录）

> 时间：2026-12-15 17:45–17:58
> 结论先行：**这一条没跑成。证据目录里不存在 `facts_offline_*.json`。第13周断网实测仍是缺口。**

## 1. 为什么没跑成

不是脚本没写完，是两个外部前提都不满足，缺一个都跑不出来：

### 前提一：外网没断

实测探测（脚本新增的三类可达性，见下节）：

| 探测目标 | 结果 |
|---|---|
| `https://www.baidu.com` | HTTP 200（120–649ms）|
| `https://api.github.com` | HTTP 200（408–3282ms）|
| `http://connect.rom.miui.com/generate_204` | HTTP 204（103–435ms）|

三条全通 → **外网是好的**。此时跑 `--tag offline`，得到的和 `--tag baseline` 没有区别，归档出来就是自欺欺人。

### 前提二：板子应用层已停止工作

比外网更要紧。`server/flask.log` 里板子真实的请求记录停在：

```
[2026-12-15 14:38:37] INFO 192.168.31.137 - "POST /api/upload HTTP/1.1" 200 -
```

而 `17:14:48` 那两条 `Upload: device=group01_esp32s3eye` 的来源是 **127.0.0.1**，
是回归测试/补传演示注入的，**不是板子发的**。

判定板子已死的三条独立依据：

1. **最后真实请求 = 14:38:37**，距本次尝试（17:50）已 3 小时 18 分。
2. **`/api/source_states` 的 sensor `age_seconds` 只随墙钟涨**：17:55:57 采样 2470s，
   17:56:03 采样 2476s，差值正好 6s，**期间没有任何新数据进来**。
3. **点「拍照」90s 内无图**，Flask 日志：
   ```
   WARNING Capture timeout: no new image after 45.0s
     (request_id=20261215_175404_A4BFED,
      busy_note=板子正在补传 27 条离线缓存（每条一次 HTTP，串行），新任务要排在它们后面)
   ```

但 `ping 192.168.31.137` 是通的（4/4，TTL=64，延迟 78–572ms，抖动极大）。
**ICMP 能通 ≠ 应用活着**：ESP32 的 WiFi 栈还在，但业务任务（采集/上传/响应采集请求）已停。
延迟抖动到 572ms 也侧面说明这条链路已经不稳。

可能原因（未逐一验证，需现场确认）：板子断电重启后卡在启动流程、WiFi 重连后任务未恢复、
或板子被拔掉了但路由器 ARP 缓存还在应答。

## 2. 这一轮真正查出来的东西（有价值，已修）

### 缺陷 A：取证脚本的「断网证据」是假的（已修）

`tools/ui_evidence/week13_offline_shots.mjs` 原来这样取网络状态：

```javascript
async function netSnapshot() {
  const r = await fetch(BASE + '/api/offline_status').then(x => x.json());
  return { cloud_available: r.cloud_available, ... };
}
```

脚本注释宣称「记录外网/局域网/本机三类可达性，证明断的是外网、局域网还在」，
但 `server/app.py:2799` 的源码是：

```python
def check_offline_status():
    """仅检查配置（不 ping 外网），外网可达性由实际 API 调用失败来判定。"""
```

即 `cloud_available` 反映的是 `ENABLE_CLOUD_INFER` 开关、有没有 API key、
以及**上一次云调用是否失败过**——**不是**当下这一刻外网通不通。

后果：断网后跑，`cloud_available` 可能仍是 `true`；不断网跑，也可能是 `false`。
拿它当「断的是外网」的前提证据，等于自己骗自己。而脚本恰好是第13周唯一的取证工具。

**改法**：真正发探测请求，三类分开记，并把 `offline_status` 降级为「配置态对照」：

```javascript
const WAN_CANARIES = [
  'https://www.baidu.com',
  'https://api.github.com',
  'http://connect.rom.miui.com/generate_204',
];
const LAN_DEVICE_HOST = '192.168.31.137';

// wan_any_reachable=true  → 外网没断，本次跑的不是 offline 场景
// lan_reachable=false     → 局域网也不通，那不是"只断外网"，结论不成立
```

并在跑之前就打结论，避免产出误导性归档：

```
[net_before] ⚠️ 外网可达但局域网不通 → 板子掉线，设备端推理无从验证
⚠️ 本次 tag=offline，但外网仍然可达 —— 这一轮不能作为"断网实测"证据。
```

### 缺陷 B：局域网探针探错了对象（已修）

第一版探针是 `probe('http://192.168.31.137')`，实测必然失败。
原因：**ESP32-S3-EYE 在本项目里是 HTTP 客户端**（它 POST 到 Flask），
自身不监听 80 端口（实测 `:80 → HTTP=000`，`:8080 → HTTP=502`）。
对它发 GET 永远不可达，会把「板子在线」误判成「局域网断」。

**改法**：改用 ICMP（`execFile('ping', ['-n','2','-w','2000',host])`），
只回答「这台机器在网络里活着吗」，这才是局域网前提该问的问题。

### 检查项 C：VPS-BRIDGE 会不会让「断外网」跑不通（结论：不会）

启动日志里有 `[VPS-BRIDGE] 已启动，每 0.5s 向 http://123.58.43.162/... 代领采集任务`。
这条一开始看着像「断外网就断链」的风险点，查了源码后排除：

```
app.py:3223  log.warning('[VPS-BRIDGE] 启动失败（本地采集不受影响）：%s', _e)
app.py:1889  log.info('Capture: request_id=%s 非公网代领任务，图片只留本机（不凭空推公网）', _cap_rid)
```

桥接只负责「公网页面点采集 → 代领到本机」，**本地链路不依赖它**。
所以第13周「断外网、保局域网」这个设计是成立的，不会被这条打断。
这一点本身值得留档：说明第13周的架构确实能扛住断外网。

## 3. 要跑成，还差什么

按顺序，三项都满足才能跑：

1. **把板子弄回工作状态**——重新上电/复位，然后确认两件事：
   - `ping` 通且延迟稳定（不该有 500ms 级抖动）
   - `flask.log` 里重新出现 `192.168.31.137 - "POST /api/upload"`，且
     `/api/source_states` 的 sensor `age_seconds` 会**掉回个位数**
   （只看 ping 通是不够的，本次就是这个坑）
2. **清掉 27 条离线缓存积压**——日志已提示 `板子正在补传 27 条离线缓存（串行）`，
   新拍照任务要排队。不排空，点拍照必然等很久甚至超时。
3. **断外网、保留局域网**——然后跑：
   ```bash
   node tools/ui_evidence/week13_offline_shots.mjs --tag offline --seconds 120
   ```
   跑前脚本会自己打印 `[net_before]`：要看到
   **「外网不可达 + 局域网可达 → ✅ 符合"只断外网"前提」** 这一行，
   才对得上第13周当堂验证原文「关闭外网后，指定本地推理与反馈仍运行」。

## 4. 本次已产出的文件

| 文件 | 状态 | 说明 |
|---|---|---|
| `facts_baseline_20261215060722.json` | 保留 | 14:07 那轮，板子还在，是有效的 baseline 对照 |
| `facts_baseline_20261215095146.json` | **已删** | 板子已死，无 device_vision，残缺 |
| `facts_baseline_20261215095402.json` | **已删** | 同上 |
| `facts_offline_*.json` | **不存在** | 本轮的缺口本身 |

删掉两轮残缺 baseline 的理由：它们只有 `page_loaded` / `external_assets`，
拿不到 `device_vision`，留在目录里会被误读成「跑过了」。

## 5. 对第13周评分的影响

维持 `COMPLETION_AUDIT_20261215.md` 里的 **76 分**，不加不减。

断网实测的价值在于「证明断网后设备端推理仍运行」。
本轮既没断网、板子又死了，**一条都没证到**，不能因为「脚本修好了」就加分——
脚本是工具，不是证据。工具修好只是让下一次能跑出真证据。