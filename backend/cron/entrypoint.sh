#!/usr/bin/env bash
set -euo pipefail

# 将容器环境变量（含 API Key 与 REDIS_URL）安全写入 /app/.cron.env，供 cron 子进程加载
/app/.venv/bin/python - <<'PY'
import os
import shlex

with open("/app/.cron.env", "w", encoding="utf-8") as fh:
    for k, v in sorted(os.environ.items()):
        if not k or "=" in k:
            continue
        fh.write(f"{k}={shlex.quote(v)}\n")
PY
chmod 600 /app/.cron.env

CRON_TZ_VAL="${TZ:-Asia/Shanghai}"
CRON_SCHED_VAL="${NEWS_CRON_SCHEDULE:-0 9 * * *}"

cat > /etc/cron.d/kidspark-news <<EOF
SHELL=/bin/bash
PATH=/app/.venv/bin:/usr/local/bin:/usr/bin:/bin
CRON_TZ=${CRON_TZ_VAL}
${CRON_SCHED_VAL} root /app/cron/run_daily_news.sh >> /proc/1/fd/1 2>&1
EOF
chmod 0644 /etc/cron.d/kidspark-news

echo "[news-cron] 启动独立定时调度：CRON_TZ=${CRON_TZ_VAL}, SCHEDULE='${CRON_SCHED_VAL}'"
exec cron -f
