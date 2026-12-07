#!/usr/bin/env bash
set -euo pipefail

if [ -f /app/.cron.env ]; then
  set -a
  # shellcheck disable=SC1091
  . /app/.cron.env
  set +a
fi

cd /app
exec uv run --no-sync python -m app.scripts.daily_news_job "$@"
