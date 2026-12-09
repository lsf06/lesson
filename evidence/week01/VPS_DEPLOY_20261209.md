# 第1/18周 VPS 平台部署：SFTP 可部署能力实测（2026-12-09）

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

按平台规则上传了自己的探测程序（`server.py`，监听 `0.0.0.0:$PORT`）+ `control/deploy.json`
`{"action":"start","runtime":"python","entry":"server.py"}`，等待平台轮询。

**结果（两次独立尝试，完全一致）：**

`/status/status.json`：
```json
{"group":"group19","checked_at":1796783612,"state":"error","message":"docker start failed (125)"}
```

`/status/runtime.log`：
```
docker: Error response from daemon: failed to create task for container:
failed to initialize logging driver: compression cannot be enabled when max file count is 1
```

**这是平台（宿主机 Docker 日志驱动）的配置问题，不是提交的代码问题：**
- 报错发生在 `docker create` 阶段，容器**根本没起来**，所以与 `server.py` 里写了什么无关；
- 根因是宿主 Docker 的 daemon 配置里 `max-file=1` 与 `compress=true` 同时开启，两者互斥；
- 重传 `deploy.json` 强制重试 → 同样报错，**稳定复现**，不是偶发；
- 该账号是 SFTP-only、无 Shell、无 docker 权限，**我无法从账号侧修改 daemon 配置**。

## 5. 现场已还原

为避免把测试残留留在平台上，已完整还原：
- `app/server.py` 恢复为平台原始 439 B 内容；
- 删除我自己上传的 `control/deploy.json`（原目录只有 `deploy.example.json`）；
- `data/` 仍为空；
- 已核对：`app=['server.py']`、`control=['deploy.example.json']`、`data=[]`。

## 6. 结论（第1周 / 第18周）

| 项 | 状态 | 说明 |
|---|---|---|
| 板端 → 本地 Flask → 平台 `POST /api/data` | ✅ **A 真机闭环** | 2026-11-30 已验（id=2464…，`/api/me` rows=290） |
| 平台账号可 SFTP 读写 `/workspace` | ✅ **新证实** | 本次实测，认证成功且可写 |
| 平台部署机制已摸清 | ✅ **新证实** | `control/deploy.json` + `app/server.py` + 监听 `0.0.0.0:8000` |
| **网页真正上线可访问** | ❌ **被平台 bug 阻塞** | `docker start failed (125)`，Docker 日志驱动 `max-file=1` 与 `compress` 互斥，两次复现，账号侧无法修 |

**给教师的一句话**：这套平台的部署入口是通的（SFTP + `control/deploy.json`），
但宿主机 Docker 的日志驱动配置有误（`compression cannot be enabled when max file count is 1`），
导致任何容器都无法创建。需要平台管理员改 daemon 配置（`docker info` 里的
`log-opts.max-file` 与 `compress` 二选一）后即可部署，程序侧无需改动。