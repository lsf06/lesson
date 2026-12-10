# 第1/18周 VPS 平台部署：SFTP 可部署能力实测（2026-12-09）

> **⚠️ 本文件 §4/§7 的「网页不能上线」结论已在 2026-12-10 被推翻。**
> 平台侧 Docker 日志驱动配置已由管理员修好，同账号同流程复测直接 `state: running`，
> 网页已公网可访问、数据已入库、图表已渲染。
> **最新结论请看 `evidence/week01/VPS_LIVE_20261210.md`。**
> 本文件保留不动，因为它记录了 12-09 当时的真实状态，以及那次「排除法」的完整过程——
> 时间线是清楚的：当时判「平台侧问题」没错，错的是「所以做不到」这个外推。

> **这份文档更正了之前的一个错误结论。**
> 2026-11-30 曾记录「这套账号是平台 API 账号，不是 SSH 账号，所以把网页部署到 VPS 在这套平台上做不到」。
> 2026-12-09 用教师给的完整凭据（含密码）重新实测，**结论被推翻**：该账号是**部署账号**，
> SFTP 可读写 `/workspace`，平台按 `control/deploy.json` 自动拉起容器。
> 但**实际部署被平台侧的 Docker 配置 bug 挡住**（详见 §4），这一步我修不了。

## 1. 凭据与连通性

| 项 | 实测 |
|---|---|
| 主机 | `123.58.43.162` |
| 账号 | `linsufan`（分组 `group19`） |
| 入口 | `http://123.58.43.162/groups/linsufan/` |
| 22 端口 | OPEN，`SSH-2.0-OpenSSH_9.9` |
| 认证结果 | ✅ **成功**（paramiko，`linsufan` + 密码） |
| 但 Shell 不可用 | 任何 `exec_command` 都返回同一句：`This service allows sftp connections only.` |
| 结论 | **认证通过，但账号被限制为 SFTP-only**——能传文件，不能执行命令 |

## 2. 主页返回的真实规则（这是关键发现）

未部署时 `GET /groups/linsufan/`（带 Basic 认证）返回 **HTTP 503**，页面正文写明了部署方式：

> 尚未部署：通过 SFTP 上传程序到 `/workspace/app`，再上传 `/workspace/control/deploy.json`。
> 已停止或启动失败：检查 `/status/status.json` 和 `/status/runtime.log`，确认程序监听 `0.0.0.0:8000`，再重新发布。
> 平台约每 20 秒检查一次；刚启动请稍后刷新。
> **此页面返回 HTTP 503，API 调用方不应将其当作成功响应。**

注意最后一句：平台自己明确要求「503 不能被当成成功」。这与本仓库「不伪造成功」的口径一致，已按此执行。

## 3. SFTP 目录结构（实测）

```
/                          -> ['workspace', 'status']      ← SFTP 根
/workspace                 -> ['data', 'app', 'control', 'lost+found']   ← 登录后默认目录
/workspace/app             -> ['server.py']                 ← 程序入口（439 B，平台自带占位）
/workspace/control         -> ['deploy.example.json']       ← 部署指令示例
/workspace/data            -> []                            ← 业务数据目录（空）
/status/status.json        -> 平台写入的部署状态
/status/runtime.log        -> 容器运行日志
```

凭据权限（实测）：
- `/workspace/app`、`/workspace/control`、`/workspace/data`、`/status` 均可**读**；
- `/workspace/app` 可**写**（写入探针文件 → 回读内容一致 → 立即删除，已清理）；
- `/workspace/lost+found` 无权限（正常，系统目录）。

平台自带的 `app/server.py`（原文，已备份到 `evidence/week01/vps_platform_original/server.py`）：

```python
import os,json
from http.server import BaseHTTPRequestHandler,HTTPServer
class Handler(BaseHTTPRequestHandler):
 def do_GET(self):
  body=json.dumps({"ok":True,"group":"group19","message":"Deploy your own ESP32 backend here"}).encode()
  ...
HTTPServer(("0.0.0.0",int(os.environ.get("PORT","8000"))),Handler).serve_forever()
```

`control/deploy.example.json` 原文（备份在 `evidence/week01/vps_platform_original/deploy.example.json`）：
`{"action":"start","runtime":"python","entry":"server.py"}`

> 说明：本节提到的 `app/server.py`、`control/deploy.json`、`status/status.json`、`status/runtime.log`
> 都是**远端 VPS 上的路径**（`/workspace/...` 与 `/status/...`），不是本仓库内的文件；
> 平台原始文件已另存到 `evidence/week01/vps_platform_original/`，可直接对照。
> 本次用于探测运行时的脚本也一并存为 `evidence/week01/vps_platform_original/probe_server.py`，可复跑。

## 4. 部署实测：平台侧 Docker 配置 bug 导致必然失败

> **2026-12-09 10:49 补做了一次「排除法」验证（见 §4.1），这是最有力的一次。**
> 下面的 §4.0 是我第一次上传自己的探测程序的结果，§4.1 是用**平台自带原始示例**的结果。

### 4.0 第一次：上传自己的探测程序

按平台规则上传了自己的探测程序（`server.py`，监听 `0.0.0.0:$PORT`）+ `control/deploy.json`
`{"action":"start","runtime":"python","entry":"server.py"}`，等待平台轮询。

`/status/status.json`：
```json
{"group":"group19","checked_at":1796783612,"state":"error","message":"docker start failed (125)"}
```

`/status/runtime.log`：
```
docker: Error response from daemon: failed to create task for container:
failed to initialize logging driver: compression cannot be enabled when max file count is 1
```

### 4.1 排除法：用平台自带的原始示例，一个字节都不改

**为什么必须补这一次**：§4.0 里我上传的是自己写的程序，严格说存在「是不是我代码的问题」这个疑点。
官方说明到手后，我按文档流程严格重做了一遍，把所有变量都排除掉：

| 变量 | 这次怎么控制 |
|---|---|
| 程序内容 | **直接用平台自带的 `/workspace/app/server.py`**，不覆盖、不改一个字节（439 B 原件） |
| 发布配置 | **直接用 `/workspace/control/deploy.example.json` 的原始内容**读出来上传，内容完全相同 |
| 时间间隔 | 文档要求「每组启动至少间隔 60 秒」→ 等到距上次检查 **>60 s** 才操作 |
| 上传方式 | 按文档建议：先传 `deploy.json.tmp` 再 `rename` 成 `deploy.json`，避免平台读到半个文件 |

**结果（2026-12-09 10:49:41，状态 `checked_at=1796784581`）：**

```json
{"group":"group19","checked_at":1796784581,"state":"error","message":"docker start failed (125)"}
```

```
docker: Error response from daemon: failed to create task for container:
failed to initialize logging driver: compression cannot be enabled when max file count is 1
```

**报错与 §4.0 逐字相同。**

### 4.2 结论：平台侧 Docker 日志驱动配置错误

- **决定性依据**：平台自己的原始示例 + 官方文档流程 + 合规时间间隔 → **仍然报同一个错**。
  这排除了「上传的代码有问题」「上传方式不对」「重试太频繁」三种可能。
- 报错发生在 `docker create` 阶段（`failed to create task for container`），
  即**容器根本没被创建**，容器内跑什么代码与报错无关。
- 根因：宿主机 Docker daemon 的 `log-opts` 里 `max-file=1` 与 `compress=true` 同时开启，两者互斥。
- 该账号按官方说明「只能使用 SFTP，不能获得服务器终端或 Docker 管理权限」→ **账号侧无法修改**。
- 影响面：这是**平台级**问题，理论上**所有组**都会撞上，不只 group19。

## 5. 官方说明里的硬约束（已存档，部署时必须遵守）

官方《各组自助发布使用说明》原件已存档：`evidence/week01/vps_platform_original/PLATFORM_GUIDE_official.md`。
其中与本仓库部署直接相关、且**会决定能不能跑起来**的条款：

| 约束 | 具体数字/要求 | 对本仓库的影响 |
|---|---|---|
| 运行时 | 仅 Node 22 / Python **3.12** / Java 21 JRE，Linux | 本仓库 Flask 服务可用 Python 3.12 |
| 监听地址 | 必须 `0.0.0.0:8000`，平台注入 `PORT=8000` | 不能用 `127.0.0.1` |
| 依赖安装 | **服务器不执行 `pip install`**，第三方依赖须本地准备成 Linux/py3.12 随包依赖 | 本仓库 `requirements.txt`（flask 等）**需要预先打包**，这是上线前必须做的实际工作 |
| 容量 | app+data+control 合计 **256 MiB** 独立文件系统，元数据也计入 | 不能塞大量图片/视频/录音 |
| 内存/CPU | 初始 **384 MiB**、**0.25 核**、最多 64 进程/线程、临时盘 32 MiB | 本仓库多线程 Flask + 视觉推理**可能超限**，需实测 |
| 外网 | 应用**不能主动访问外网**；外部 AI 服务调用需申请开放 | **第4/8/9/13 周的云端 LLM/VLM 在平台上跑不通**（除非申请开放） |
| 子路径 | 前端部署在 `/groups/<账号>/` 下，资源与 API 必须用**相对路径**，不能写 `/api/...` | 本仓库页面里写死 `/api/...` 的地方**都要改** |
| 路径前缀 | 服务收到的请求路径**已去掉** `/groups/<账号>/` 前缀 | 后端路由不用带前缀 |
| 数据目录 | 程序内路径是 `/data`（不是 `/workspace/data`） | 数据库路径要改成 `/data/xxx.db` |
| 更新流程 | 改 `stop` → 等停止 → 传新文件 → 改 `start`；**两次启动间隔 ≥60 s** | 我第二次重试只等 35 s，**不规范**，已在 §4.1 按规范重做 |
| 数据持久 | 发布只替换程序，**不自动清空 `/data`**，不承诺备份 | 需自行备份 |
| ESP32 接入 | 每组建自己的设备 API；设备请求也要带 Basic 认证或申请独立凭据 | 固件里的地址/凭据要换成本组的 |

> **重要提醒（诚实）**：上述约束里，「不能访问外网」和「384 MiB / 0.25 核」这两条，
> 会让本仓库**第4/8/9/13 周的云端模型路径在平台侧不可用**，第13周的本地大模型也大概率超内存。
> 也就是说：即使 Docker 配置修好了，**也不是把现在的代码直接传上去就能全功能跑**，
> 还需要一轮改造（依赖打包、相对路径、数据目录 `/data`、模型调用降级）。
> 这一步等平台能起容器后再做，现在做没有意义（无法验证）。

## 6. 现场已还原

为避免把测试残留留在平台上，已完整还原：
- `app/server.py` 恢复为平台原始 439 B 内容（§4.1 那次本来就没动过它）；
- 删除我自己上传的 `control/deploy.json`（原目录只有 `deploy.example.json`）；
- `data/` 仍为空；
- 已核对：`app=['server.py']`、`control=['deploy.example.json']`、`data=[]`；
- 平台状态回到 `state=waiting`（无部署请求）。

## 7. 结论（第1周 / 第18周）

| 项 | 状态 | 说明 |
|---|---|---|
| 板端 → 本地 Flask → 平台 `POST /api/data` | ✅ **A 真机闭环** | 2026-11-30 已验（id=2464…，`/api/me` rows=290） |
| 平台账号可 SFTP 读写 `/workspace` | ✅ **新证实** | 本次实测，认证成功且可写 |
| 平台部署机制已摸清 | ✅ **新证实** | `control/deploy.json` + `app/server.py` + 监听 `0.0.0.0:8000` |
| **网页真正上线可访问** | ❌ → ✅ **2026-12-10 已上线** | 12-09 被 `docker start failed (125)` 阻塞；12-10 平台侧修复后同一账号同一流程 `state: running`，见 `VPS_LIVE_20261210.md` |

**给教师的一句话**：这套平台的部署入口是通的（SFTP + `control/deploy.json`），
但宿主机 Docker 的日志驱动配置有误（`compression cannot be enabled when max file count is 1`），
导致任何容器都无法创建。需要平台管理员改 daemon 配置（`docker info` 里的
`log-opts.max-file` 与 `compress` 二选一）后即可部署，程序侧无需改动。