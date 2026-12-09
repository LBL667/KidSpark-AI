#!/bin/bash
# KidSpark-AI 自愈启动脚本（AI DevSpace 关机/开机后一条命令恢复）
# 用法: bash /root/kidspark/start-all.sh
set -u
APP_DIR=/root/kidspark
TUNNEL_ID="$(cat $APP_DIR/.tunnel_id 2>/dev/null || echo m3tfszan)"
mkdir -p /tmp/kidspark-nginx

# 1) Redis（dnf 系统包关机后会被重置）
if ! command -v redis-server >/dev/null 2>&1; then
  dnf -y install redis >/tmp/redis-install.log 2>&1 || true
fi
redis-cli ping >/dev/null 2>&1 || redis-server --daemonize yes --bind 127.0.0.1 --port 6379 --save "" --appendonly no

# 2) 后端 FastAPI :8001
if ! curl -sf --max-time 2 http://127.0.0.1:8001/api/v1/health >/dev/null 2>&1; then
  cd "$APP_DIR/backend"
  if [ ! -x .venv/bin/uvicorn ]; then
    /usr/local/python3.11/bin/uv sync --frozen --no-dev --index-url https://mirrors.huaweicloud.com/repository/pypi/simple >>/tmp/uv-sync.log 2>&1
  fi
  setsid nohup env TZ=Asia/Shanghai .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001 >> "$APP_DIR/backend.log" 2>&1 < /dev/null &
  sleep 3
fi

# 3) nginx :8080
if ! ss -ltn 2>/dev/null | grep -q ':8080 '; then
  nginx -c "$APP_DIR/nginx.conf"
fi

# 4) DevBridge 隧道：确保 8080 端口 + host 存活 + 自动续期到 720h
/usr/local/bin/python3 "$APP_DIR/devbridge_ensure.py" "$TUNNEL_ID"

# 5) 后台每日自动续期（防连续运行 >30 天过期）
if ! pgrep -f "devbridge_renew_daily.sh $TUNNEL_ID" >/dev/null 2>&1; then
  setsid nohup bash "$APP_DIR/devbridge_renew_daily.sh" "$TUNNEL_ID" >>/tmp/devbridge-renew.log 2>&1 < /dev/null &
fi

sleep 1
echo "redis=$(redis-cli ping 2>/dev/null) backend=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8001/api/v1/health) nginx=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8080/) tunnel=$TUNNEL_ID"
