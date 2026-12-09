# 部署入口交付说明（第 1 周：把 Web 控制台搬上公网）

> 目标：把目前只监听局域网 `10.1.41.43:5000` 的 Web 控制台，变成
> **公网可访问、开机自启、崩溃自愈、带 TLS** 的服务。
> 技术形态：**gunicorn（WSGI 应用服务器） + systemd（进程托管） + Nginx（TLS 终结/静态/限流） + Let's Encrypt（证书）**。
>
> **本文档的诚实边界（先看这一段）**：
> * 所有产物在本地（Windows）做了语法与参数级验证，并有一份可复跑的真实输出：`deploy/VERIFY_LOCAL.log`。
> * **没有**在真实 VPS 上执行过部署：任务明确要求不登录、不上传、不使用仓库里的 VPS 凭据。
> * 因此"能上线"依赖第 3 节列出的外部条件，条件不齐时只能做到本地可验证、服务器侧未验证。

---

## 0. 一页速览

### 0.1 交付物清单

| 文件 | 作用 | 关键点 |
| :--- | :--- | :--- |
| `deploy/gunicorn.conf.py` | WSGI 服务器参数 | 127.0.0.1:8000、gthread×8 线程、timeout=120s（>VLM 60s）、worker 封顶 4、日志走 journald |
| `deploy/wsgi.py` | WSGI 入口 | 解决 app.py 用 `__file__` 定位 DB/.env/static 的路径问题；补跑只在 `__main__` 里执行的建表函数 |
| `deploy/egolink.service` | systemd 单元 | 非 root 用户 egolink、EnvironmentFile=.env、Restart=always、ProtectSystem 加固 |
| `deploy/nginx-egolink.conf` | Nginx 站点 | 80→443 跳转、TLS1.2/1.3、反代 8000、client_max_body_size 8m、静态缓存、90s 超时 |
| `deploy/deploy.sh` | 一键部署脚本 | 幂等、失败即退出、不覆盖生产 .env/DB、自动备份 SQLite、证书缺失时先 HTTP 引导 |
| `deploy/logrotate-egolink.conf` | 日志轮转 | flask.log 每周轮转留 8 份（app 持有句柄，必须 copytruncate） |
| `deploy/verify-local.ps1` | 本地自检脚本 | 一键复跑全部本地验证并生成日志 |
| `deploy/VERIFY_LOCAL.log` | 本地验证**真实输出** | 命令 + 返回码 + 响应码，19 项静态断言全 PASS |
| `deploy/README-DEPLOY.md` | 本文件 | 决策、外部条件、步骤、回滚、运维、安全 |

### 0.2 现在能不能直接上线？

**不能。** 缺的是"外部条件"而不是代码，最短的一条卡在第 3 节第 1、2、3、5 项：

1. 一个能解析到 `123.58.43.162` 的域名（或子域名）；
2. VPS 的 root/sudo SSH 访问方式；
3. 80/443 是否放行、域名是否需要备案（境内主机这点经常直接卡死）。

---

## 1. 为什么是 gunicorn + Nginx，而不是 `python app.py` / `flask run`

`app.py` 末尾的 `app.run(host='0.0.0.0', port=5000, threaded=True)` 用的是 Werkzeug 开发服务器，
它自己就在文档里写着"不要用于生产"。具体差在这些地方（都是本项目实际会踩到的）：

| 维度 | Flask 开发服务器（现状） | gunicorn + Nginx（本方案） | 对本项目的实际影响 |
| :--- | :--- | :--- | :--- |
| 进程管理 | 单进程，挂了就没了 | 多 worker + systemd Restart=always | VLM/opencv 分支偶发崩溃时，现场演示不用手动重启 |
| 并发模型 | 单进程内多线程（threaded=True），受 GIL 限制 | 多进程 × 多线程（gthread） | ESP32 每 1s 轮询 `/api/pending_request`，不能被 45s 的 VLM 调用堵住 |
| 超时控制 | 无（客户端断了进程还在跑） | timeout=120s 杀僵死 worker | 防止云端调用挂住把 worker 永久占死 |
| TLS | 不支持 | Nginx 终结 TLS，certbot 自动续期 | 公网传明文口令/抓拍图不可接受 |
| 请求体上限 | 无 | `client_max_body_size 8m` | base64 图片上传不设限会直接把内存打爆 |
| 静态文件 | Python 进程发（占 worker） | Nginx 直接发 + 缓存头 | echarts.min.js 有 1MB，没必要让 Python 每次读盘 |
| 访问日志 | print 到终端 | Nginx access log + journald，带真实客户端 IP | 公网排查"谁在刷"才有依据 |
| 端口暴露 | 直接对公网开 5000 | 只监听 127.0.0.1:8000，公网只能走 Nginx | 减少攻击面，也让限流/basic auth 有地方加 |

### 1.1 为什么 `worker_class = gthread`（而不是 sync / gevent）

* **sync**：一进程一请求。VLM 单次 20~60s，期间该进程完全不可用；4 个 worker 也只够 4 个并发，
  ESP32 的心跳轮询会被排队。本项目 `/api/pending_request` 是 1s 一次的轮询，必须能随时响应。
* **gevent**：`app.py` 里有 `threading.Lock`（`task_lock`）和同步 `sqlite3`，
  猴子补丁会改变它们的语义（锁变协程锁、sqlite 变协作式），排查成本高于收益，课程工期不允许。
* **gthread**：8 线程分摊阻塞 I/O，语义与现有代码一致。实测（VERIFY_LOCAL.log S5）：
  一个 10s 的长上传占线期间，4 个短请求仍在 **0.032s** 内返回 200。

### 1.2 为什么超时是 `nginx 90s < gunicorn 120s`

* `.env` 里当前 `VLM_TIMEOUT=60`（本次实测读到的真值），VLM 单次最长要等 60s。
* Nginx `proxy_read_timeout 90s`：给 60s + 排队/网络抖动留 30s，到点由 Nginx 返回**明确的 504** 给浏览器。
* gunicorn `timeout 120s`：比 Nginx 更晚放弃，作为后台兜底，避免"客户端已经报错、后端同时杀 worker"
  导致日志里分不清是谁断的、也拿不到 worker 的 traceback。
* 两个值**刻意不相等**；如果都设 90s，会出现同一瞬间两头放弃的偶发"空响应"。

### 1.3 为什么需要 `deploy/wsgi.py`（不能直接 `gunicorn .../app.py:app`）

`app.py` 依赖 `os.path.dirname(__file__)` 定位三样东西：`sensor_data.db`、`.env`、
`static/` 与 `templates/`（Flask 的 root_path 也由模块 `__file__` 推导）。
所以入口必须保证：`app.py` 被当作单文件模块导入、cwd 在 `server/`、`sys.path` 含 `server/`。

`wsgi.py` 干的就是这件事，并且：

* 用**绝对路径**显式 `load_dotenv(server/.env)`，不依赖 systemd 的 WorkingDirectory 和 gunicorn 的 chdir 是否一致
  （两者不一致时密钥读不到，服务会静默降级成"本地规则引擎"，非常难查）；
* 显式调用 `init_db()` / `init_vision_db()` / `init_source_states_db()` / `init_user_preferences_db()`
  —— 这 4 个函数在 app.py 里**只写在文件末尾 `if __name__ == '__main__'` 分支里**（不在模块导入时执行），
  gunicorn 不执行 `__main__`，不补这一步新机器首次请求就是 `no such table`；
* 同时支持两种目录布局（仓库布局 / 服务器 `/opt/egolink` 布局），可用 `EGOLINK_SERVER_DIR` 覆盖。

自检命令（不监听端口）：
~~~
python deploy/wsgi.py --check
~~~

---

## 2. 服务器上的目录与端口约定

| 路径 | 内容 | 权限 |
| :--- | :--- | :--- |
| `/opt/egolink/server/` | 应用代码（app.py/templates/static/requirements.txt）+ .env + sensor_data.db + flask.log | egolink:egolink，目录 750，.env 600 |
| `/opt/egolink/deploy/` | gunicorn.conf.py / wsgi.py | egolink:egolink，750 |
| `/opt/egolink/venv/` | Python 虚拟环境 | root:root 只读执行（防 Web 进程改写依赖） |
| `/etc/systemd/system/egolink.service` | systemd 单元 | root 644 |
| `/etc/nginx/sites-available/egolink.conf` | Nginx 站点 | root 644 |
| `/var/backups/egolink/` | 每次部署前的 SQLite 备份（保留 14 份） | root 750，文件 600 |
| `/var/www/certbot/` | ACME HTTP-01 验证目录 | root |

| 端口 | 谁在听 | 对公网 | 说明 |
| :--- | :--- | :--- | :--- |
| 8000 | gunicorn | 否，只 127.0.0.1 | 外部无法直连，必须过 Nginx |
| 80 | Nginx | 是 | 只做 ACME 验证 + 301 跳 HTTPS |
| 443 | Nginx | 是 | 真正的服务入口 |
| 8443 | **本方案不占用** | — | VPS 上已有 https://123.58.43.162:8443 服务；归属未确认前不许动，见 3.6 / 4.5 |

---

## 3. 必须由你（或任课教师）提供 / 确认的外部条件

> 这一节是"能不能上线"的真正卡点。每条都写了**没有它会怎样**和**怎么验证**。

| # | 需要什么 | 为什么必须 | 没有它会怎样 | 怎么确认 |
| :--- | :--- | :--- | :--- | :--- |
| **3.1** | **一个域名或子域名**（如 `egolink.example.edu.cn`） | Let's Encrypt 不给纯 IP 签证书；浏览器对自签证书会拦 | 只能 IP+端口 + 自签证书，演示时浏览器一片红 | 由你/老师指定，写进 `deploy.sh --domain` |
| **3.2** | **DNS A 记录指向 `123.58.43.162` 且已生效** | 证书签发（HTTP-01）和访问都靠它 | certbot 报 `DNS problem: NXDOMAIN`，整条流程停在第 11 步 | `nslookup 你的域名` 应返回 123.58.43.162 |
| **3.3** | **VPS 的 SSH 访问方式**（root 或 sudo 账号；建议 SSH key） | 部署必须登机器装包、写 systemd、reload nginx | 只能交付产物，无法上线 | 你提供；凭据只走密钥/手工输入，不进仓库 |
| **3.4** | **云安全组 + 主机防火墙放行 TCP 80/443 入站** | 不放行则公网连不上，certbot 也验证不了 | 站点本机 curl 通、外部全超时（最典型的"部署成功但打不开"） | 云控制台安全组；`ufw status`；校外 `curl -v http://域名` |
| **3.5** | **域名备案状态**（境内主机用 80/443 通常要 ICP 备案） | 未备案时运营商会拦截 80/443 的 Web 访问 | curl 超时或被重置，本机一切正常——极易误判成代码问题 | 问服务商；或从校外网络 `curl -v http://域名` |
| **3.6** | **8443 端口的归属与使用授权** | VPS 上 https://123.58.43.162:8443 已有服务（第 1 周 VPS 上传/查询用过它） | 贸然占用会打断别人的服务 | 你确认"这个 8443 是谁的、能否共存"；本方案默认**不碰 8443** |
| **3.7** | **Let's Encrypt 联系邮箱**，以及是否允许在机器上写 `/etc/letsencrypt` | 证书到期通知、certbot 注册 | 只能 `--no-tls` 跑 HTTP（明文，不建议公网验收） | 你提供邮箱；学校若已有证书体系则改用它 |
| **3.8** | **是否允许把"带真实计费 LLM/VLM 的服务"暴露公网**，以及 `DEEPSEEK_API_KEY` 由谁提供/轮换 | 公网任何人可调 `/api/infer`、`/api/nlp`，按 token 计费；也等于开放抓拍图读取 | 可能被人刷爆额度；也可能泄露现场画面 | 老师确认；建议先加 basic auth（第 8 节） |
| **3.9** | **服务器上是否已有其他 Nginx 站点**占用 `default_server` | `deploy.sh` 会移除 `sites-enabled/default` 以免抢 80 端口 | 可能影响同机其他项目 | 部署前 `ls /etc/nginx/sites-enabled/` 看一眼 |
| **3.10** | **验收口径**：用 `https://域名` 还是 `http://IP:端口`；是否需要同时保留局域网 `10.1.41.43:5000` 可用 | 影响是否启用 8443 备选、以及是否需要保留旧入口 | 验收时"打开的不是同一个东西" | 老师/你确认；本方案不改 app.py，5000 入口天然保留 |
| **3.11** | **是否可以重启服务 / reload nginx**，以及可接受的公网暴露时间窗 | 部署会 `systemctl restart egolink`、`nginx reload`；暴露越久风险越大 | 影响同机其他业务 | 约定时间窗；验收后按第 6 节下线 |
| **3.12** | **是否需要 HTTP 也能访问**（有些验收脚本只认 http） | 本方案默认 301 强制跳 HTTPS | 只认 http 的脚本会拿到 301 | 你确认；需要时删掉 nginx 的 80 段 redirect |

---

## 4. 部署步骤

### 4.1 前置：代码怎么上服务器

**推荐**：先在本地把仓库推到自己的 Git 远端，VPS 上 `git clone`（不传 .env，它本来就被 gitignore）。

**备选**（无 Git 远端时从本机上传；口令用交互输入，别写进脚本）：
~~~bash
# 在本机仓库根目录执行；走 SSH，排除运行期产物与大目录
rsync -av -e ssh \
  --exclude '.git' --exclude '_local_scratch' --exclude '**/build' \
  --exclude '**/__pycache__' --exclude '**/*.db' --exclude '**/flask.log' \
  ./  root@123.58.43.162:/opt/egolink-src/
~~~
> 注意：这条命令会连 VPS。本次任务**未执行**它（纪律要求不碰 VPS），仅作为交付说明。

### 4.2 一键部署（推荐路径）

~~~bash
# 1) 登录 VPS（用你自己的 SSH 方式）
ssh root@123.58.43.162

# 2) 进仓库（假设已 git clone 到 /root/lesson-main）
cd /root/lesson-main
chmod +x deploy/deploy.sh

# 3) 一键部署：域名 + 证书邮箱
sudo ./deploy/deploy.sh --domain egolink.example.edu.cn --email you@example.edu.cn
~~~

脚本内部按顺序做 12 件事，任何一步失败立刻退出（`set -Eeuo pipefail` + ERR trap）：

| 步骤 | 动作 | 幂等性 |
| :--- | :--- | :--- |
| 1 | apt-get 装 python3-venv/pip/nginx/certbot/rsync/sqlite3 | 天然幂等 |
| 2 | 建系统用户 `egolink`（nologin） | 已存在则复用 |
| 3 | 建 `/opt/egolink/{server,deploy}`、`/var/www/certbot`、备份目录 | mkdir -p |
| 4 | rsync 同步代码（**排除** .env / *.db / *.log，且**不带** --delete） | 生产数据/抓拍图不会被删 |
| 5 | 建 venv、装 requirements + **补装 Pillow** + gunicorn，再做关键 import 自检 | 已存在则复用 |
| 6 | 首次部署时由 .env.example 生成 .env（600），已存在则**不覆盖** | 是 |
| 7 | 重启前用 `sqlite3 .backup` 在线备份 DB，保留 14 份 | 是 |
| 8 | 装 logrotate 配置 | 是 |
| 9 | 权限收敛（非 root 运行 + venv 只读） | 是 |
| 10 | 装 systemd 单元、daemon-reload、enable --now，并轮询 `/api/latest` 做健康检查 | 是 |
| 11 | Nginx：无证书时先装 HTTP-only 引导配置 → certbot certonly --webroot → 换完整 TLS 配置 → nginx -t + reload | 是 |
| 12 | 放行 ufw（如果启用）、公网自检、打印下一步 | 是 |

### 4.3 手工分步（想逐项核对时用）

~~~bash
# ── 0. 变量
DOMAIN=egolink.example.edu.cn
EMAIL=you@example.edu.cn

# ── 1. 依赖
sudo apt-get update && sudo apt-get install -y python3-venv python3-pip \
  nginx certbot python3-certbot-nginx rsync sqlite3 curl

# ── 2. 用户与目录
sudo useradd --system --home /opt/egolink --shell /usr/sbin/nologin egolink || true
sudo mkdir -p /opt/egolink/server /opt/egolink/deploy /var/www/certbot /var/backups/egolink

# ── 3. 代码
sudo rsync -a --exclude '.env' --exclude '*.db' --exclude '*.log' \
  week13_14_15_edge_inference/server/ /opt/egolink/server/
sudo rsync -a deploy/ /opt/egolink/deploy/
sudo chown -R egolink:egolink /opt/egolink/server /opt/egolink/deploy

# ── 4. venv + 依赖（注意 Pillow：requirements.txt 里没有，必须补）
sudo python3 -m venv /opt/egolink/venv
sudo /opt/egolink/venv/bin/pip install -U pip wheel
sudo /opt/egolink/venv/bin/pip install -r /opt/egolink/server/requirements.txt
sudo /opt/egolink/venv/bin/pip install 'Pillow>=9.0' 'gunicorn>=21,<28'

# ── 5. .env（首次）
sudo install -m 600 -o egolink -g egolink \
  /opt/egolink/server/.env.example /opt/egolink/server/.env
sudoedit /opt/egolink/server/.env     # 填 DEEPSEEK_API_KEY / LLM_MODEL / VLM_MODEL

# ── 6. 启动并验证后端
sudo install -m 644 deploy/egolink.service /etc/systemd/system/egolink.service
sudo systemctl daemon-reload && sudo systemctl enable --now egolink
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/api/latest   # 期望 200
sudo journalctl -u egolink -n 30 --no-pager

# ── 7. Nginx + 证书（首次建议直接用 deploy.sh 的自动流程）
sudo certbot certonly --webroot -w /var/www/certbot --agree-tos -m "$EMAIL" -d "$DOMAIN"
sudo sed "s/egolink\.example\.com/$DOMAIN/g" deploy/nginx-egolink.conf \
  | sudo tee /etc/nginx/sites-available/egolink.conf >/dev/null
sudo ln -sfn /etc/nginx/sites-available/egolink.conf /etc/nginx/sites-enabled/egolink.conf
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx

# ── 8. 公网验证
curl -s -o /dev/null -w '%{http_code}\n' "https://$DOMAIN/api/latest"      # 期望 200
~~~

### 4.4 部署后验证清单

| 检查 | 命令 | 期望 |
| :--- | :--- | :--- |
| 后端活着 | `curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/api/latest` | 200 |
| systemd 状态 | `systemctl is-active egolink` | active |
| 开机自启 | `systemctl is-enabled egolink` | enabled |
| 进程是非 root | `ps -o user= -p $(systemctl show -p MainPID --value egolink)` | egolink |
| 8000 未对公网 | `ss -lntp \| grep 8000` | 127.0.0.1:8000 |
| HTTPS 生效 | `curl -sI https://域名/ \| head -1` | HTTP/2 200 |
| 80 跳转 | `curl -sI http://域名/ \| head -1` | 301 |
| 体积上限 | 传 >8m 的图片 | 413 |
| 证书有效期 | `certbot certificates` | 90 天内 |
| 首页与静态 | 分别 curl `/` 与 `/static/echarts.min.js` | 200 / 200 |
| 日志 | `journalctl -u egolink -f` | 有 access/error 行 |

### 4.5 8443 备选方案（80/443 不可用时）

前提：**必须先用 3.6 确认 8443 归谁用，不许直接抢占。**

~~~bash
sudo ./deploy/deploy.sh --domain egolink.example.edu.cn --email you@example.edu.cn --port 8443
~~~
脚本会自动把 `listen 443 ssl http2;` 改成 `listen 8443 ssl http2;`，并把 80 的
`return 301` 改成带 `:8443` 的形式。手工等价操作：
~~~bash
sudo sed -i 's/listen 443 ssl http2;/listen 8443 ssl http2;/' /etc/nginx/sites-available/egolink.conf
sudo sed -i 's#return 301 https://$host$request_uri;#return 301 https://$host:8443$request_uri;#' /etc/nginx/sites-available/egolink.conf
sudo nginx -t && sudo systemctl reload nginx
sudo ufw allow 8443/tcp
~~~
> 证书仍需 80 端口做 HTTP-01 验证。若 80 也被封，用
> `certbot certonly --manual --preferred-challenges dns -d 域名`（要在 DNS 加 TXT，且 90 天要手工续），
> 或让老师提供已有证书文件。

### 4.6 如果服务器上已经有别的东西在听 80/443

~~~bash
sudo ss -lntp | grep -E ':(80|443)\s'
sudo ls /etc/nginx/sites-enabled/
~~~
若 80/443 已被占用：改用 8443 方案（4.5），或请老师分配子域名并与占用方共用 Nginx
（把本仓库的 `server` 块并进已有配置，`server_name` 用新子域名）。**不要**直接停别人的服务。

---

## 5. 本地验证结果（真实命令 + 返回码）

完整输出见 `deploy/VERIFY_LOCAL.log`（由 `deploy/verify-local.ps1` 生成，可复跑）：
~~~
powershell -NoProfile -ExecutionPolicy Bypass -File deploy/verify-local.ps1
~~~

| 检查项 | 命令/方式 | 结果 |
| :--- | :--- | :--- |
| Python / Flask | `python -V` / `flask.__version__` | Python 3.10.1 / Flask 3.0.0 |
| 产物语法 | `python -m py_compile deploy/gunicorn.conf.py deploy/wsgi.py` | exit=0（PY_COMPILE OK） |
| 部署脚本语法 | `wsl bash -n deploy/deploy.sh` | exit=0（BASH SYNTAX OK） |
| systemd 单元 | `wsl systemd-analyze verify deploy/egolink.service` | 仅"目标机才存在的 gunicorn 路径"告警，无字段/语法错误 |
| logrotate 配置 | `wsl logrotate -d`（临时副本） | 无语法 error（unknown group 'egolink' 是本机无该用户，目标机由脚本创建） |
| WSGI 入口 | `python deploy/wsgi.py --check` | 正确解析 server 目录、DB、templates/static，32 条路由；密钥仅显示"已配置" |
| **GET /** | waitress on 127.0.0.1:8099 | **200**，104,634 bytes |
| **GET /api/latest** | 同上 | **200**，JSON（139 bytes） |
| GET /api/offline_status | 同上 | **200**，offline_mode=false |
| GET /static/echarts.min.js | 同上 | **200**，1,029,203 bytes，application/javascript |
| GET /api/source_states | 同上 | **200** |
| GET /api/context | 同上 | **200** |
| 未知路径 | GET /api/no_such_endpoint | **404**（不挂起） |
| 长请求不阻塞短请求 | 10s 慢上传 + 4 并发 GET | 4 个短请求 **0.032s** 全 200；慢请求完整跑满 10.24s 未被掐断 |
| 参数链条断言 | 解析真实产物文件 | **19 项全 PASS**（timeout 120s > VLM_TIMEOUT 60s；nginx 90s < 120s；8m；80→443；非 root；等） |
| 端口纪律 | 收尾检查 | 8099 已释放，**全程未占用 5000** |
| 密钥纪律 | 断言脚本 | 产物中无明文密钥/密码；日志只记录"是否已配置" |

### 5.1 一个重要的平台限制（必须写清楚）

**gunicorn 在 Windows 上装得上、跑不起来**：

~~~
ModuleNotFoundError: No module named 'fcntl'      # gunicorn/util.py:7
~~~

本次已实测确认。因此：

* 本地用 **waitress**（同为 WSGI，走同一个 `deploy/wsgi.py` 入口）验证应用侧与路由；
* gunicorn 的**生产参数**只做静态断言（VERIFY_LOCAL.log S6）+ Linux 语法检查，**没有**在 Linux 上真实跑过；
* 生产必须用 Linux（Ubuntu）上的 gunicorn，`worker_class/timeout` 的生效情况需在 VPS 上用
  `journalctl -u egolink` + 一次真实 VLM 长请求确认（见第 9 节）。

---

## 6. 回滚步骤

> 原则：**逐层回滚**，先摘流量再停服务，数据最后动。

### 6.1 只回滚 Nginx（站点打不开 / 配置错）

~~~bash
sudo rm -f /etc/nginx/sites-enabled/egolink.conf
sudo nginx -t && sudo systemctl reload nginx
# 需要恢复默认站点时：
sudo ln -sfn /etc/nginx/sites-available/default /etc/nginx/sites-enabled/default
sudo systemctl reload nginx
~~~

### 6.2 回滚应用代码（部署后功能异常）

~~~bash
cd /root/lesson-main
git log --oneline -5
git checkout <上一个可用提交>
sudo ./deploy/deploy.sh --domain 你的域名 --email 你的邮箱   # 重新同步并重启，DB/.env 不受影响
sudo journalctl -u egolink -n 50 --no-pager
~~~
> 注意：`deploy.sh` 的 rsync **没有** `--delete`，被删掉的文件会残留；要精确回到旧版本，
> 先 `rsync -avn --delete --exclude .env --exclude '*.db' ...` dry-run 看清楚再执行。

### 6.3 完全卸载（验收结束 / 事故止损）

~~~bash
sudo systemctl disable --now egolink
sudo rm -f /etc/systemd/system/egolink.service
sudo systemctl daemon-reload
sudo rm -f /etc/nginx/sites-enabled/egolink.conf /etc/nginx/sites-available/egolink.conf
sudo nginx -t && sudo systemctl reload nginx
sudo rm -f /etc/logrotate.d/egolink
sudo ss -lntp | grep -E ':(8000|80|443)\s' || true       # 确认端口已释放
sudo tar czf /root/egolink-backup-$(date +%Y%m%d).tar.gz /opt/egolink   # 先备份再删
sudo rm -rf /opt/egolink
sudo certbot delete --cert-name 你的域名                 # 谨慎：真的删证书
sudo userdel egolink 2>/dev/null || true
~~~

### 6.4 数据回滚（DB 脏了 / 迁移出错）

~~~bash
sudo systemctl stop egolink
ls -lt /var/backups/egolink/ | head
sudo install -m 640 -o egolink -g egolink \
  /var/backups/egolink/sensor_data-<时间戳>.db /opt/egolink/server/sensor_data.db
sudo systemctl start egolink
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/api/latest
~~~
> 回滚 DB 前**先停服务**；SQLite 是单文件，运行中覆盖会拿到半截页。

### 6.5 只回滚"公网暴露"（保留部署，但不想让人进）

~~~bash
# 方案 A：Nginx 直接返回 503（服务还在，公网访问被挡）
sudo sed -i 's#location / {#location / { return 503;#' /etc/nginx/sites-available/egolink.conf
sudo nginx -t && sudo systemctl reload nginx
# 方案 B：只允许校园网/指定网段
sudo sed -i 's#location / {#location / { allow 10.0.0.0/8; deny all;#' /etc/nginx/sites-available/egolink.conf
~~~

---

## 7. 运维手册

### 7.1 SQLite 备份

`deploy.sh` 每次部署前自动做一次（`sqlite3 .backup`，保留 14 份）。日常再挂一条 cron：

~~~bash
sudo tee /etc/cron.d/egolink-backup >/dev/null <<'CRON'
# 每天 03:17 在线备份 SQLite
17 3 * * * root sqlite3 /opt/egolink/server/sensor_data.db ".backup '/var/backups/egolink/sensor_data-$(date +\%Y\%m\%d).db'" && find /var/backups/egolink -name 'sensor_data-*.db' -mtime +14 -delete
CRON
~~~

恢复演练（务必真做过一次，否则等于没备份）：
~~~bash
sudo sqlite3 /var/backups/egolink/sensor_data-<日期>.db 'select count(*) from accelerometer;'
~~~

> **为什么用 `.backup` 而不是 `cp`**：`.backup` 是 SQLite 官方的在线一致性备份 API，会处理正在写入的页；
> `cp` 可能复制到写了一半的数据库（页不一致 → 打开报 database disk image is malformed）。
> 本 app 用默认 journal 模式（非 WAL），所以不需要额外处理 -wal/-shm。

### 7.2 日志与轮转

| 日志 | 位置 | 轮转方式 |
| :--- | :--- | :--- |
| 应用日志 flask.log | `/opt/egolink/server/flask.log` | `/etc/logrotate.d/egolink`（每周，留 8 份，**copytruncate**） |
| gunicorn access/error | journald（输出 `-`） | journalctl 自动轮转 |
| Nginx | `/var/log/nginx/egolink.*.log` | 发行版自带 logrotate |

> **现状提醒**：仓库里 `week13_14_15_edge_inference/server/flask.log` 已经有 **41 MB**。
> 这是日志 handler 一直追加、从没轮转的证据；上线后必须先按上面的 logrotate 配好，否则磁盘会被写满。
> `deploy.sh` 的 rsync 排除了 `*.log`，所以这 41MB 不会传到服务器，服务器从空日志开始。

限制 journald 占用：
~~~bash
sudo sed -i 's/^#SystemMaxUse=.*/SystemMaxUse=500M/' /etc/systemd/journald.conf
sudo systemctl restart systemd-journald
~~~

常用命令：
~~~bash
sudo journalctl -u egolink -f                      # 实时
sudo journalctl -u egolink --since '10 min ago'    # 最近 10 分钟
sudo tail -f /opt/egolink/server/flask.log         # 应用侧
sudo tail -f /var/log/nginx/egolink.access.log     # 公网访问（含真实 IP）
~~~

### 7.3 证书续期

~~~bash
systemctl list-timers | grep certbot
sudo certbot renew --dry-run        # 演练续期（不真的换证书）
sudo certbot certificates           # 看当前证书与到期日
~~~

续期后需要 reload Nginx（certbot 的 deploy hook 通常已做；没有就加）：
~~~bash
sudo tee /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh >/dev/null <<'HOOK'
#!/bin/sh
nginx -t && systemctl reload nginx
HOOK
sudo chmod +x /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh
~~~

### 7.4 健康检查

~~~bash
# 一条命令判断服务是否健康
curl -fsS -m 5 -o /dev/null http://127.0.0.1:8000/api/latest && echo OK || echo FAIL
curl -fsS -m 5 -o /dev/null https://你的域名/api/offline_status && echo PUBLIC-OK || echo PUBLIC-FAIL
~~~

### 7.5 常见故障对照表

| 现象 | 最可能原因 | 排查/处理 |
| :--- | :--- | :--- |
| 公网 **502 Bad Gateway** | gunicorn 没起/崩了 | `systemctl status egolink`；`journalctl -u egolink -n 100`；常见是 ImportError（缺 Pillow）或 .env 语法错 |
| 公网 **504 Gateway Timeout** | 请求超过 Nginx 90s（VLM 太慢/卡住） | 看 journalctl 是否仍在跑；必要时同时调大 VLM_TIMEOUT 与 proxy_read_timeout（保持 nginx < gunicorn） |
| 上传图片 **413** | 请求体 > 8m | 调 `client_max_body_size`；或前端先压缩（`VLM_MAX_EDGE` 已在服务端限制送图尺寸） |
| 站点外部打不开、本机 curl 通 | 云安全组/ufw 没放行；或域名未备案被运营商拦 | 见 3.4 / 3.5 |
| `nginx -t` 报 cannot load certificate | 域名没替换、证书还没签 | 先跑 `certbot certonly`，或先用 4.3 的 HTTP 引导配置 |
| certbot 报 DNS problem: NXDOMAIN | A 记录没生效/写错 | `nslookup 域名`；等 TTL |
| database is locked | 多 worker 并发写 + 长事务 | 已用 timeout=10；仍频繁则降 `GUNICORN_WORKERS=2` |
| 服务起不来且日志为空 | EnvironmentFile 指向的 .env 有非法行（如行内注释） | systemd 的 EnvironmentFile 语法比 dotenv 严格：一行一个 KEY=VALUE |
| 前端看不到新抓拍图 | 浏览器/Nginx 缓存了 latest.jpg | 本配置已对 `/static/captured/latest.jpg` 加 no-store |

---

## 8. 安全红线（公网暴露前必读）

### 8.1 最重要的一条：本项目的 `/api/*` 完全没有鉴权

公开之后，**任何知道域名的人**都可以：

* `POST /api/infer`、`POST /api/nlp` → 消耗你配置的真实 LLM/VLM 额度（按 token 计费）；
* `GET /api/latest`、`GET /api/history` → 读取传感器与设备数据；
* `GET /static/captured/latest.jpg` → 看到摄像头现场画面；
* `POST /api/upload`、`POST /api/request_collection` → 往数据库里写脏数据。

课程验收的正确姿势：**至少加一层 basic auth，验收完就下线**。可直接粘到
`deploy/nginx-egolink.conf` 的 `location /` 里（默认未启用）：

~~~nginx
    # 生成口令：sudo apt install apache2-utils && sudo htpasswd -c /etc/nginx/egolink.htpasswd demo
    auth_basic "egolink (course demo)";
    auth_basic_user_file /etc/nginx/egolink.htpasswd;
~~~

或更保守：只允许校园网/本机访问（见 6.5 方案 B）。

### 8.2 其他红线

* **.env 永不入库**：.gitignore 已含 `.env`；部署脚本用 `rsync --exclude '.env'`，服务器上的 .env 也不会被覆盖。
* **密钥不进日志/报告**：`deploy/VERIFY_LOCAL.log` 里 `DEEPSEEK_API_KEY` 只显示 \<set, hidden\>。
* **不用 root 跑 Web**：`User=egolink` + `NoNewPrivileges` + `ProtectSystem=full` + `PrivateTmp`。
* **不开 debug**：app.py 里已是 debug=False；生产也**不要**用 `flask run --debug`。
* **SSH 用密钥**；不要把 `VPS_USERNAME/VPS_PASSWORD` 写进任何脚本或 commit（本次体检未发现明文入库，见体检报告）。
* **限制暴露时间**：验收结束按 6.3 / 6.5 关掉公网入口。

---

## 9. 已验证 / 未验证清单（不做虚假声明）

### 已在本机验证（可复跑，证据在 `deploy/VERIFY_LOCAL.log`）

1. `gunicorn.conf.py`、`wsgi.py` 通过 `py_compile`；
2. `deploy.sh` 通过 `bash -n`；
3. `egolink.service` 通过 `systemd-analyze verify`（无字段/语法错误）；
4. `logrotate-egolink.conf` 通过 `logrotate -d`；
5. WSGI 入口正确定位 app.py / .env / static / templates / SQLite，路由表 32 条完整；
6. GET `/` 200、GET `/api/latest` 200、静态资源 200、未知路径 404；
7. 长请求（10s）期间 4 个并发短请求 0.032s 全 200 → gthread/多线程模型成立；
8. 超时/体积/反代/非 root/无 --delete 等 **19 项参数断言全 PASS**；
9. 验证端口 8099 用后已释放，**未占用 5000**；未连接/登录/上传任何内容到 VPS。

### 未验证（需要在 Linux/VPS 上补，别对外声称"已上线"）

1. gunicorn 在 Linux 上的真实监听、worker 数与 timeout 行为（Windows 无 fcntl，本机跑不起来）；
2. `nginx -t` 的真实解析、TLS 握手、HTTP/2、client_max_body_size 在真实链路上的 413；
3. certbot 签发/续期（需要 3.1/3.2/3.4 条件）；
4. systemd 托管、开机自启、Restart=always 的真实自愈能力；
5. 真实 VLM 60s 长请求端到端（需要真实密钥 + 计费调用，本次**刻意未触发**，避免花钱和产生脏数据）；
6. 真实 `deploy.sh` 全流程（未在真机执行）。

### 补验证的最短路径（拿到第 3 节条件后）

~~~bash
sudo ./deploy/deploy.sh --domain 你的域名 --email 你的邮箱
sudo journalctl -u egolink --since '5 min ago' --no-pager
curl -s -o /dev/null -w '%{http_code}\n' https://你的域名/api/latest
# 长请求真验证（会真实调用云端模型，注意费用）：
time curl -s -o /dev/null -w '%{http_code}\n' -X POST https://你的域名/api/infer \
  -H 'Content-Type: application/json' -d '{"image_base64":"<一张真实抓拍图的 base64>"}'
~~~

---

## 附：本次部署顺带发现的仓库问题（不在本目录修复）

部署链路依赖 `week13_14_15_edge_inference/server/requirements.txt`，体检时发现：

* `app.py` 在图片分支 `from PIL import Image`（2026-11-30 工作日区约第 1333 行；该文件正在被主线改动，行号会浮动），但 requirements.txt **只列了**
  flask / openai / python-dotenv / requests / opencv-python，**漏了 Pillow**。
  因此 `deploy.sh` 显式 `pip install 'Pillow>=9.0'` 兜底，并在装完做一次关键 import 自检；
  仓库侧的 requirements.txt 本身**没有改**（本次任务不允许动 server/）。
* 同一份 requirements 里 `opencv-python` 在 week13 的 app.py 中**没有被 import**（无 cv2），
  属多余依赖（约 90MB+），不影响运行，只是让部署变慢。
* 本轮依赖审计的完整清单未入库（原为本地 `_local_scratch/` 下的临时审计稿，已随 `.gitignore` 排除）。
  上面两条（漏 Pillow、多 opencv-python）是可独立复核的结论，复核方式：直接看 `week13_14_15_edge_inference/server/requirements.txt` 与 `app.py` 的 import 段。
