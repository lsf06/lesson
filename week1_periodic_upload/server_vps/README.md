# server_vps/ — 课程 VPS 平台的零依赖部署版（2026-12-10 已上线）

## 为什么单独有一份

课程 VPS 平台（`123.58.43.162`）实测环境（`evidence/week01/vps_probe_env_v2_20261210.json`）：

| 项 | 实测值 | 后果 |
|---|---|---|
| Python | 3.12.16，Linux Debian | 可用 |
| `flask` / `requests` / `PIL` / `numpy` / `openai` / `vosk` | **全部 MISSING** | 原 `server/app.py`（Flask）起不来 |
| `pip install` | **平台不执行** | 不能靠装依赖 |
| 容器 cwd | `/app`，**运行时只读** | 代码不能改自己 |
| 数据目录 | **`/data`**（可写）；`/workspace` 在容器内**不存在** | 库路径必须写 `/data` |
| 监听 | 必须 `0.0.0.0:8000`（平台注入 `PORT=8000`） | 不能只听 127.0.0.1 |
| 前端位置 | `/groups/<账号>/` 子路径 | 资源和 API **必须相对路径** |
| 外网 | **应用不能主动访问外网** | 云端大模型调用不可用 |
| 内存/CPU | 384 MiB / 0.25 核，64 线程 | 够用（本服务很轻） |

所以这里用**纯标准库**（`http.server` + `sqlite3`）重写了一遍，**接口与 Flask 版逐条对应**，
`server/app.py` 原样保留、一个字节没动，两边随时可对照。

## 文件

```
server_vps/
├── server.py                零依赖服务端（12 KB）
├── index.html               前端页面（相对路径版，4 处已改）
├── static/echarts.min.js    图表库（从 ../server/static 复制的同一份）
└── README.md                本文件
```

## 接口对照

| 方法 | 路径 | 行为 | 与 Flask 版 |
|---|---|---|---|
| POST | `/api/upload` | 入库一条，返回 `{status:ok, server_time}` | 一致 |
| GET | `/api/latest` | 最新一条；空库返回 `device_id:"waiting"` | 一致 |
| GET | `/api/history?count=100` | 最近 N 条（上限 500），反转成时间正序 | 一致 |
| GET | `/api/count` | `{total: N}` | 一致 |
| GET | `/` | 渲染 `index.html`（去掉 Jinja 占位符） | 等价 |
| GET | `/static/*` | 静态文件，带正确 Content-Type | 等价 |
| GET | `/api/health` | `{ok, data_dir, db}` —— 自检用 | **新增** |

## 本地跑（不碰公网）

```bash
cd week1_periodic_upload/server_vps
PORT=5099 python server.py
# 另开一个终端：
curl -X POST http://127.0.0.1:5099/api/upload \
     -H 'Content-Type: application/json' \
     -d '{"device_id":"group01_esp32s3eye","ax":0.1,"ay":9.8,"az":-0.05,"device_time":"2026-12-10 13:30:00"}'
curl http://127.0.0.1:5099/api/count     # -> {"total":1}
```

数据落在脚本同级 `data/`（已被 `.gitignore` 的 `*.db` 排除）。

> **Windows 坑**：`'/data'` 会被解析成当前盘符的 `D:\data`（首次自测真写到了磁盘根，已清）。
> 现在 `_pick_data_dir()` 带 `os.name != 'nt'` 判断，本机走 `data/`；要指定目录用
> 环境变量 `W1_DATA_DIR`。

## 部署到平台（官方流程，务必按顺序）

```bash
# 1) 停止
#    control/deploy.json -> {"action":"stop","runtime":"python","entry":"server.py"}
# 2) 等 /status/status.json 变 state=stopped
# 3) 传文件（先 .tmp 再 rename，避免平台读到半个文件）
#    app/server.py  app/index.html  app/static/echarts.min.js
# 4) 必须间隔 >=60 秒（官方硬要求）
# 5) 启动
#    control/deploy.json -> {"action":"start","runtime":"python","entry":"server.py"}
# 6) 等约 20s 平台轮询 -> state=running -> 浏览器开
#    http://123.58.43.162/groups/linsufan/
```

**SFTP 路径坑**：`/workspace` 是 SFTP 的 chroot 根**且是挂载点**，
绝对路径 `'/workspace/app/server.py'` 会 `FileNotFoundError`，必须用相对路径 `'app/server.py'`；
而 `/status/status.json` 是真绝对路径，照写。

## 已知边界（不粉饰）

| 项 | 状态 |
|---|---|
| 网页公网访问 | ✅ 已上线，HTTP 200 |
| 数据入库 / 图表渲染 | ✅ 12/12 断言 PASS，ECharts 读到 32 点 |
| 容器时区 | 🟡 UTC，`server_time` 比北京时间慢 8h（**未擅自改**） |
| 平台认证 | ✅ 已适配（页面靠浏览器 Basic 认证；固件需带 `Authorization` 头） |
| 真机 → 公网 | 🟡 协议已通，**固件未重刷**（本机无 IDF 工具链） |
| 云端大模型 | ❌ 平台不允许出网 |

完整实录：`evidence/week01/VPS_LIVE_20261210.md`