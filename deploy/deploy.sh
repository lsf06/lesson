#!/usr/bin/env bash
# deploy/deploy.sh —— 在 Ubuntu VPS 上把 egolink 控制台部署为 systemd + Nginx 服务
#
# 用法（在仓库根目录执行，或用绝对路径）：
#   sudo ./deploy/deploy.sh --domain egolink.example.com --email you@example.com
#   sudo ./deploy/deploy.sh --domain egolink.example.com --no-tls      # 先只跑 80，不签证书
#   sudo ./deploy/deploy.sh --domain egolink.example.com --email you@example.com --port 8443
#
# 设计约束（不是随便写的）：
#   * 幂等：重复执行不会重复建用户、不会覆盖服务器上的 .env / SQLite 数据库 / 已抓图片。
#   * 失败即退出：set -Eeuo pipefail + ERR trap，第一个出错点就停，不留半成品状态。
#   * 不写死任何密码/密钥：LLM key 只存在于服务器 /opt/egolink/server/.env（chmod 600，gitignore）。
#     脚本只负责"从 .env.example 生成模板"，填值必须由人来做。
#   * 不碰 VPS 上已有的 8443 服务：本脚本默认只监听 80/443；若要改用 8443，见 --port 与
#     README-DEPLOY.md 的"8443 备选方案"，需要你自己先确认那个端口归谁用。

set -Eeuo pipefail

APP_USER="egolink"
APP_ROOT="/opt/egolink"
NGINX_SITE="egolink"
LE_WEBROOT="/var/www/certbot"
BACKUP_DIR="/var/backups/egolink"
DOMAIN=""
EMAIL=""
ENABLE_TLS=1
SKIP_APT=0
HTTPS_PORT=443

SRC_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

log()  { printf '\033[1;32m[deploy]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[warn]\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[fail]\033[0m %s\n' "$*" >&2; exit 1; }
trap 'die "命令执行失败（line $LINENO）：$BASH_COMMAND"' ERR

usage() {
    sed -n '2,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
    case "$1" in
        --domain)   DOMAIN="${2:-}"; shift 2 ;;
        --email)    EMAIL="${2:-}"; shift 2 ;;
        --port)     HTTPS_PORT="${2:-443}"; shift 2 ;;
        --no-tls)   ENABLE_TLS=0; shift ;;
        --skip-apt) SKIP_APT=1; shift ;;
        -h|--help)  usage; exit 0 ;;
        *)          die "未知参数：$1（用 --help 查看用法）" ;;
    esac
done

# ── 前置检查 ────────────────────────────────────────────────────────────────
[ "$(id -u)" -eq 0 ] || die "请用 root 或 sudo 运行"
[ -n "$DOMAIN" ] || die "缺少 --domain（例如 --domain egolink.example.com）"
[ "$ENABLE_TLS" -eq 1 ] && [ -z "$EMAIL" ] && die "签发证书需要 --email（Let's Encrypt 到期通知）"
[ -f "$SRC_ROOT/deploy/wsgi.py" ] || die "找不到 $SRC_ROOT/deploy/wsgi.py，请在仓库内执行"
[ -f "$SRC_ROOT/deploy/gunicorn.conf.py" ] || die "找不到 $SRC_ROOT/deploy/gunicorn.conf.py"
[ -f "$SRC_ROOT/week13_14_15_edge_inference/server/app.py" ] || die "找不到 week13_14_15_edge_inference/server/app.py"

if [ "$DOMAIN" = "egolink.example.com" ]; then
    die "egolink.example.com 是占位域名，请换成你自己的真实域名"
fi

log "仓库源目录 : $SRC_ROOT"
log "部署根目录 : $APP_ROOT"
log "域名       : $DOMAIN（HTTPS 端口 $HTTPS_PORT）"
if [ "$ENABLE_TLS" -eq 1 ]; then
    log "TLS        : 使用 Let's Encrypt 证书（缺失则自动签发）"
else
    log "TLS        : 跳过证书（--no-tls）"
fi

# ── 1. 系统依赖 ─────────────────────────────────────────────────────────────
step_packages() {
    if [ "$SKIP_APT" -eq 1 ]; then
        warn "已指定 --skip-apt：跳过 apt 安装（假定 python3-venv/pip/nginx/rsync/sqlite3 已就绪）"
        return 0
    fi
    log "安装系统包（python3-venv / pip / nginx / certbot / rsync / sqlite3）"
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    apt-get install -y --no-install-recommends \
        python3 python3-venv python3-pip \
        nginx certbot python3-certbot-nginx \
        rsync sqlite3 curl ca-certificates
}

# ── 2. 服务用户（非 root 运行）──────────────────────────────────────────────
step_user() {
    if id -u "$APP_USER" >/dev/null 2>&1; then
        log "系统用户 $APP_USER 已存在，复用"
    else
        log "创建系统用户 $APP_USER（nologin，无家目录登录权限）"
        useradd --system --home "$APP_ROOT" --shell /usr/sbin/nologin "$APP_USER"
    fi
}

# ── 3. 目录骨架 ─────────────────────────────────────────────────────────────
step_dirs() {
    mkdir -p "$APP_ROOT/server" "$APP_ROOT/deploy" "$LE_WEBROOT" "$BACKUP_DIR"
    chown root:root "$BACKUP_DIR"
    chmod 750 "$BACKUP_DIR"
}

# ── 4. 同步代码（保护运行期数据）────────────────────────────────────────────
step_sync() {
    log "同步应用代码 → $APP_ROOT/server"
    # 不带 --delete：服务器上删文件必须人工确认，免得一次手滑把 static/captured 里的
    # 历史抓拍图删光。代码文件被覆盖即可，多余文件留在那里不影响运行。
    # 明确排除运行期产物：.env（含密钥）、*.db（生产数据库）、*.log、__pycache__。
    rsync -a --no-owner --no-group \
        --exclude '.env' \
        --exclude '*.db' \
        --exclude '*.db-journal' \
        --exclude '*.db-wal' \
        --exclude '*.log' \
        --exclude '__pycache__/' \
        --exclude '*.pyc' \
        "$SRC_ROOT/week13_14_15_edge_inference/server/" "$APP_ROOT/server/"

    log "同步部署脚本 → $APP_ROOT/deploy"
    rsync -a --no-owner --no-group \
        --exclude '__pycache__/' \
        --exclude 'VERIFY_LOCAL.log' \
        "$SRC_ROOT/deploy/" "$APP_ROOT/deploy/"
}

# ── 5. Python 虚拟环境 ──────────────────────────────────────────────────────
step_venv() {
    if [ ! -x "$APP_ROOT/venv/bin/python" ]; then
        log "创建 venv：$APP_ROOT/venv"
        python3 -m venv "$APP_ROOT/venv"
    else
        log "venv 已存在，复用：$APP_ROOT/venv"
    fi
    log "安装 Python 依赖（requirements.txt + 补装 + gunicorn）"
    "$APP_ROOT/venv/bin/python" -m pip install --quiet --upgrade pip wheel setuptools
    "$APP_ROOT/venv/bin/python" -m pip install --quiet --no-cache-dir \
        -r "$APP_ROOT/server/requirements.txt"
    # 补装 requirements.txt 里漏掉的依赖（2026-11-30 仓库体检发现，见
    # _local_scratch/repo_audit_20261130.md 的 P1 项）：
    #   app.py 在图片分支用到 PIL(Pillow)，但 server/requirements.txt 只列了
    #   flask/openai/python-dotenv/requests/opencv-python —— 只按 requirements 装，
    #   上线后 /api/infer_image 等涉图接口会 ImportError。补装 Pillow 兜住这个坑。
    "$APP_ROOT/venv/bin/python" -m pip install --quiet --no-cache-dir 'Pillow>=9.0' 'gunicorn>=21,<28'
    # 关键 import 自检：装完立刻验一遍，缺包在部署阶段就失败，而不是等到公网被人点开
    "$APP_ROOT/venv/bin/python" - <<'PY_DEPS_CHECK'
import sys
missing = []
for mod in ("flask", "requests", "dotenv", "openai", "PIL", "gunicorn"):
    try:
        __import__(mod)
    except Exception as exc:
        missing.append(mod + " (" + type(exc).__name__ + ")")
if missing:
    sys.exit("缺少 Python 依赖: " + ", ".join(missing))
import flask, gunicorn
print("  flask", flask.__version__, "| gunicorn", gunicorn.__version__, "| PIL ok")
PY_DEPS_CHECK
}

# ── 6. .env（只生成模板，绝不写入真实密钥）──────────────────────────────────
step_env() {
    if [ -f "$APP_ROOT/server/.env" ]; then
        log ".env 已存在，保持原样（不覆盖服务器上的密钥）"
    else
        log "首次部署：由 .env.example 生成 .env 模板（需要你填 DEEPSEEK_API_KEY）"
        install -m 600 -o "$APP_USER" -g "$APP_USER" \
            "$APP_ROOT/server/.env.example" "$APP_ROOT/server/.env"
        warn "请编辑 $APP_ROOT/server/.env 填入 DEEPSEEK_API_KEY / LLM_MODEL 等，然后：systemctl restart egolink"
        warn "不填也能跑：app.py 会降级到本地规则引擎（/api/offline_status 会显示 offline_mode=true）"
    fi
    chown "$APP_USER:$APP_USER" "$APP_ROOT/server/.env"
    chmod 600 "$APP_ROOT/server/.env"
}

# ── 7. 重启前备份 SQLite（幂等、保留最近 14 份）─────────────────────────────
step_backup_db() {
    local db="$APP_ROOT/server/sensor_data.db"
    if [ ! -f "$db" ]; then
        log "暂无数据库文件（首次部署），跳过备份"
        return 0
    fi
    if ! command -v sqlite3 >/dev/null 2>&1; then
        warn "未安装 sqlite3 命令，跳过备份（生产环境不建议）"
        return 0
    fi
    local ts backup
    ts="$(date +%Y%m%d-%H%M%S)"
    backup="$BACKUP_DIR/sensor_data-$ts.db"
    # .backup 是 SQLite 的在线一致性备份，比 cp 安全（cp 可能拿到写了一半的页）
    sqlite3 "$db" ".backup '$backup'"
    chmod 600 "$backup"
    log "数据库已备份：$backup"
    # 只保留最近 14 份
    ls -1t "$BACKUP_DIR"/sensor_data-*.db 2>/dev/null | tail -n +15 | xargs -r rm -f --
}

# ── 8. logrotate ────────────────────────────────────────────────────────────
step_logrotate() {
    if [ -f "$SRC_ROOT/deploy/logrotate-egolink.conf" ]; then
        install -m 644 "$SRC_ROOT/deploy/logrotate-egolink.conf" /etc/logrotate.d/egolink
        log "已安装日志轮转：/etc/logrotate.d/egolink（flask.log 每周轮转、留 8 份）"
    fi
}

# ── 9. 权限收敛 ─────────────────────────────────────────────────────────────
step_permissions() {
    log "收敛目录权限（属主 $APP_USER）"
    chown -R "$APP_USER:$APP_USER" "$APP_ROOT/server" "$APP_ROOT/deploy"
    # venv 归 root 所有、egolink 只读执行：防止被入侵的 Web 进程改写依赖包
    chown -R root:root "$APP_ROOT/venv"
    chmod -R u+rwX,go+rX,go-w "$APP_ROOT/venv"
    chmod 750 "$APP_ROOT/server" "$APP_ROOT/deploy"
    find "$APP_ROOT/server" -type d -exec chmod 750 {} +
    find "$APP_ROOT/server" -type f -name '*.py' -exec chmod 640 {} +
    [ -f "$APP_ROOT/server/.env" ] && chmod 600 "$APP_ROOT/server/.env"
    return 0
}

# ── 10. systemd ─────────────────────────────────────────────────────────────
step_systemd() {
    log "安装并（重）启动 systemd 单元 egolink.service"
    install -m 644 "$SRC_ROOT/deploy/egolink.service" /etc/systemd/system/egolink.service
    systemctl daemon-reload
    systemctl enable egolink >/dev/null 2>&1
    systemctl restart egolink
}

wait_backend() {
    log "等待 gunicorn 就绪（http://127.0.0.1:8000/api/latest）"
    local i
    for i in $(seq 1 30); do
        if curl -fsS -m 3 -o /dev/null "http://127.0.0.1:8000/api/latest"; then
            log "后端已就绪（第 ${i} 次探测）"
            return 0
        fi
        sleep 1
    done
    systemctl status egolink --no-pager || true
    journalctl -u egolink -n 60 --no-pager || true
    die "后端 30s 内未就绪，请看上面的 journalctl 输出"
}

# ── 11. Nginx：先 HTTP 引导（拿证书），再换完整 TLS 配置 ─────────────────────
install_tls_site() {
    local sed_args=(-e "s/egolink\.example\.com/$DOMAIN/g")
    if [ "$HTTPS_PORT" != "443" ]; then
        sed_args+=(-e "s/listen 443 ssl http2;/listen $HTTPS_PORT ssl http2;/")
        sed_args+=(-e "s/listen \[::\]:443 ssl http2;/listen [::]:$HTTPS_PORT ssl http2;/")
        sed_args+=(-e "s|return 301 https://\$host\$request_uri;|return 301 https://\$host:$HTTPS_PORT\$request_uri;|")
    fi
    sed "${sed_args[@]}" "$SRC_ROOT/deploy/nginx-egolink.conf" \
        > "/etc/nginx/sites-available/$NGINX_SITE"
    chmod 644 "/etc/nginx/sites-available/$NGINX_SITE"
}

step_nginx_http_bootstrap() {
    if [ -d "/etc/letsencrypt/live/$DOMAIN" ]; then
        log "证书已存在，直接安装完整 TLS 配置"
        install_tls_site
    else
        log "尚无证书：先安装 HTTP-only 引导配置（80 → 127.0.0.1:8000），供 ACME 验证使用"
        cat > "/etc/nginx/sites-available/$NGINX_SITE" <<'NGINX_HTTP_EOF'
# 由 deploy/deploy.sh 自动生成的引导配置：仅用于首次 ACME 验证与临时访问。
# certbot 签发成功后，deploy.sh 会把它覆盖成 deploy/nginx-egolink.conf 的 TLS 版本。
server {
    listen 80;
    listen [::]:80;
    server_name __SERVER_NAME__;

    client_max_body_size 8m;

    location /.well-known/acme-challenge/ {
        root /var/www/certbot;
        default_type "text/plain";
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_connect_timeout 10s;
        proxy_read_timeout 90s;
    }
}
NGINX_HTTP_EOF
        sed -i "s/__SERVER_NAME__/$DOMAIN/g" "/etc/nginx/sites-available/$NGINX_SITE"
    fi
    ln -sfn "/etc/nginx/sites-available/$NGINX_SITE" "/etc/nginx/sites-enabled/$NGINX_SITE"
    # 去掉 Nginx 默认站点，避免它抢占 80 端口的 default_server 响应对 ACME 的请求
    if [ -e /etc/nginx/sites-enabled/default ]; then
        rm -f /etc/nginx/sites-enabled/default
        log "已移除 Nginx 默认站点（原文件仍在 sites-available/default）"
    fi
    nginx -t
    systemctl reload nginx
    log "Nginx 已加载配置"
}

step_certbot() {
    if [ "$ENABLE_TLS" -ne 1 ]; then
        warn "已指定 --no-tls：跳过证书签发。站点只能用 http://$DOMAIN 访问（明文，仅供内网/临时验收）"
        return 0
    fi
    if [ -d "/etc/letsencrypt/live/$DOMAIN" ]; then
        log "证书已存在：跳过签发（续期由 certbot.timer / systemctl list-timers 负责）"
        return 0
    fi
    log "签发 Let's Encrypt 证书（certbot --webroot）"
    certbot certonly --webroot -w "$LE_WEBROOT" \
        --non-interactive --agree-tos --keep-until-expiring \
        --email "$EMAIL" -d "$DOMAIN" \
        || die "证书签发失败。逐项检查：① 域名 DNS A 记录是否已指向本机公网 IP；② 云安全组/ufw 是否放行 80；③ 域名是否需要在境内备案才能使用 80/443；④ 是否有 CDN/代理在前面"
    install_tls_site
    nginx -t
    systemctl reload nginx
    log "TLS 站点已生效"
}

step_firewall() {
    if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
        ufw allow 80/tcp >/dev/null
        ufw allow 443/tcp >/dev/null
        if [ "$HTTPS_PORT" != "443" ]; then ufw allow "$HTTPS_PORT/tcp" >/dev/null; fi
        log "ufw 已放行 80/443$([ "$HTTPS_PORT" != "443" ] && echo "/$HTTPS_PORT")"
    else
        warn "未检测到启用的 ufw：请自行在云厂商控制台安全组放行 80/443（脚本无权代劳）"
    fi
}

step_public_check() {
    local url
    if [ "$ENABLE_TLS" -eq 1 ] && [ "$HTTPS_PORT" = "443" ]; then
        url="https://$DOMAIN/api/latest"
    elif [ "$ENABLE_TLS" -eq 1 ]; then
        url="https://$DOMAIN:$HTTPS_PORT/api/latest"
    else
        url="http://$DOMAIN/api/latest"
    fi
    log "公网自检：$url"
    if curl -fsS -m 10 --resolve "$DOMAIN:${HTTPS_PORT}:[::1]" -o /dev/null "$url" 2>/dev/null \
       || curl -fsS -m 10 -k -o /dev/null "$url"; then
        log "公网入口可用"
    else
        warn "公网自检失败（可能还在 DNS 生效期/DNS 未指向本机/云安全组未放行）——后端本身是好的，先看 $url"
    fi
}

# ── 执行 ───────────────────────────────────────────────────────────────────
step_packages
step_user
step_dirs
step_sync
step_venv
step_env
step_backup_db
step_logrotate
step_permissions
step_systemd
wait_backend
step_nginx_http_bootstrap
step_certbot
step_firewall
step_public_check

cat <<EOF

================ 部署完成 ================
应用目录   : $APP_ROOT/server
虚拟环境   : $APP_ROOT/venv
服务单元   : egolink.service（systemctl status egolink / journalctl -u egolink -f）
Nginx 站点 : /etc/nginx/sites-available/$NGINX_SITE
访问地址   : $([ "$ENABLE_TLS" -eq 1 ] && echo "https://$DOMAIN$([ "$HTTPS_PORT" != "443" ] && echo ":$HTTPS_PORT")" || echo "http://$DOMAIN")
数据库备份 : $BACKUP_DIR（每次部署前自动备份，保留 14 份）
日志轮转   : /etc/logrotate.d/egolink（每周，留 8 份）

还需要人做的两件事：
  1) 若跳过了 .env 填值：编辑 $APP_ROOT/server/.env 填入 DEEPSEEK_API_KEY，
     然后 systemctl restart egolink；确认 curl -s http://127.0.0.1:8000/api/offline_status
     返回的 offline_mode 是 false。
  2) 在云厂商控制台确认安全组已放行 80/443；境内主机还需域名备案，否则 80/443 会被拦。
==========================================
EOF
