# 服务自动启动配置说明

> 解决的问题：以前每次都要手动开 PowerShell 跑 `run_week.ps1`，
> 关掉窗口服务就停了，板子就"连不上"、拍照就"不能用"。
> 现在改成**登录后自动在后台跑，无窗口**，你只要双击桌面图标就能用。

---

## 一、现在怎么用（最简）

1. **双击桌面的「EgoLink 控制台」** → 浏览器打开 `http://127.0.0.1:5000/`
2. 直接用。板子会自己上报数据，拍照按钮也能点。

不需要开任何窗口，不需要敲命令。

---

## 二、它在你背后做了什么

### 2.1 服务以「无窗口」方式运行

| 项目 | 值 |
|---|---|
| 程序 | `C:\Users\user\AppData\Local\Python310\pythonw.exe` |
| 脚本 | `week13_14_15_edge_inference\server\app.py` |
| 监听 | `0.0.0.0:5000` |
| 窗口 | **无**（`pythonw.exe` 是无控制台版本） |

**为什么必须用 `pythonw.exe` 而不是 `python.exe`：**
`python.exe` 是控制台程序，启动会弹出黑窗口。你一旦关掉那个窗口，Python 进程就被杀掉，
于是板子连不上、拍照超时 —— 这正是前两天现象的真正原因。

### 2.2 登录后自动启动

已注册 Windows 计划任务：

```
任务名：EgoLink DevBench Server
触发：当前用户登录时
动作：直接运行 pythonw.exe app.py
设置：允许电池供电运行、不因切换电源停止、错过则尽快补跑、不限执行时长
```

查看/管理：

```powershell
Get-ScheduledTask -TaskName 'EgoLink DevBench Server'
Start-ScheduledTask -TaskName 'EgoLink DevBench Server'      # 立即启动
Stop-ScheduledTask  -TaskName 'EgoLink DevBench Server'      # 停止
```

### 2.3 桌面快捷方式

`C:\Users\user\Desktop\EgoLink 控制台.url` —— 指向 `http://127.0.0.1:5000/`。
双击即在默认浏览器打开控制台。

> 说明：创建 `.lnk` 需要 WScript.Shell COM，被安全策略拦截；改用 `.url` 文件，
> 行为等价（双击打开网址），且是纯文本、可版本管理。

---

## 三、实测验证

### 3.1 无窗口启动 + 关掉调用方仍存活

```
Server is up: http://127.0.0.1:5000  (PID 10164)
=== 独立验证（全新 shell）===
{"total":840}
pythonw.exe   PID 10164      ← 进程独立存活，不随调用方退出
```

### 3.2 模拟"关机再开机"

```
===== 模拟电脑重启：杀掉所有相关进程 =====
端口状态: 已停止（模拟关机）
===== 模拟开机登录：触发自启任务 =====
===== 结果 =====
✅ 服务自动起来了 PID=34932
```

### 3.3 自启后功能完整

| 项 | 结果 |
|---|---|
| `/api/count` | 853 → 867（数据在涨） |
| 板子通信 | `POST /api/upload` 200 连续成功 |
| 拍照 | ✅ 摄像头实时拍摄，`source=esp32_camera` |
| 公网转发 | `sent` 增长，`failed=0` |
| 图像历史 | 24+ 条，全部有效 |

### 3.4 IP 稳定性（关键风险排查）

```
以太网  IP 10.1.41.43/24  Dhcp=Disabled
```

**IP 是静态写死的，重启不变**，与固件（`main.c:47-48` 写死 `10.1.41.43:5000`）一致。
不存在"重启后 IP 变了导致板子连不上"的风险。

> **⚠️ 2026-12-15 补记（这节描述的网段已不是当前现场）**
>
> 上表是 2026-11 那台机器以太网口的静态配置，**记录本身没错**，但板子现在连的是
> Wi-Fi `Xiaomi_037C`（`192.168.31.x` 网段），与 `10.1.41.x` **不可互通**。
> 所以：
> - 固件的 `SERVER_URL` 已全部改为 `http://192.168.31.214:5000`（`week1`、`week3`、
>   `week13_14_15` 以及本轮同步的其余 9 个周目录）；
> - 本机 WLAN 地址是 `192.168.31.214`（DHCP，**会变**），以太网 `10.1.41.43` 仍在但板子用不到；
> - 也就是说「IP 静态不变」这个结论对**当前演示链路已不适用**，每次开工要按
>   `tools/run_week.ps1` 运行时打印的本机地址核对固件宏。
> 历史段落保留不改，因为它记录了当时的真实配置。

---

## 四、故障排查

### 4.1 页面打不开 / 显示"连不上"

按顺序查：

```powershell
# 1. 服务在不在
Get-NetTCPConnection -LocalPort 5000 -State Listen -ErrorAction SilentlyContinue

# 2. 任务状态
Get-ScheduledTask -TaskName 'EgoLink DevBench Server' | Select-Object State

# 3. 手动启动一次
Start-ScheduledTask -TaskName 'EgoLink DevBench Server'

# 4. 还是不行，用带窗口的方式看报错
cd "D:\lesson\xiaolin\lesson-main (1)\lesson-main"
C:\Users\user\AppData\Local\Python310\python.exe week13_14_15_edge_inference\server\app.py
```

### 4.2 日志在哪

| 文件 | 内容 |
|---|---|
| `server\flask.log` | 应用日志（板子请求、采集、拍照、转发），最有用 |
| `server\_autostart.log` | 启动器日志（启动尝试、失败原因） |

### 4.3 手动重启服务

```powershell
cd "D:\lesson\xiaolin\lesson-main (1)\lesson-main"
& powershell -ExecutionPolicy Bypass -File tools\start_server.ps1 -Force
```

`-Force` 会先杀掉占用 5000 端口的旧进程再启动。

---

## 五、已知限制（如实）

1. **必须登录 Windows 后才启动**。计划任务触发条件是"用户登录"。
   若需要**开机未登录**就运行，得注册成 Windows 服务（`sc.exe create`），
   但那需要**管理员权限**，当前账号没有。如需，用管理员 PowerShell 另行配置。

2. **拍照偶尔会慢到 30 秒后重试**。实测原因：板子正在批量补传缓存数据
   （日志见 `cache_count=79`），串行处理下拍照请求排在后面。
   已在代码里做自动重试（`retriesLeft`），第二次基本都能成。
   这不是故障，是板子一次只做一件事的必然结果。

3. **无线链路延迟偏高**：到板子平均 284~716ms、偶发 20% 丢包
   （到网关是 0ms / 0%）。固件 `HTTP_TIMEOUT_MS=3000`，
   链路特别差时会偶发超时。改善方法：板子靠近路由器、远离微波炉/USB3.0 设备。

4. **公网转发依赖本机服务常开**。这版通过计划任务已基本解决，
   但电脑关机/休眠时公网就停在最后快照上。

---

## 六、相关文件

| 文件 | 作用 |
|---|---|
| `tools/start_server.ps1` | 无窗口启动器（可手动调用，带健康检查） |
| 桌面 `EgoLink 控制台.url` | 一键打开控制台 |
| 计划任务 `EgoLink DevBench Server` | 登录自启 |
| `server\_autostart.log` | 启动器日志 |

> 注：「tools/autostart_server.bat」曾尝试用批处理实现，**已删除**——
> 批处理里含中文注释时，GBK/UTF-8 编码不匹配会导致解析报错
> （实测报错：`'棤鎺у埗鍙扮増鏈...' 不是内部或外部命令`）。
> 改用纯 ASCII 的 `.ps1` 后正常。