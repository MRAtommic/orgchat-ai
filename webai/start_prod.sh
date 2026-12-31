#!/bin/bash
# OrgChat AI — Production Startup Script (Linux / Docker / Railway)
# ใช้ Gunicorn + gthread worker (1 worker + 16 threads เพื่อรองรับ Flask-SocketIO + SQLite + APScheduler โดยไม่ชนกัน)
# ถ้าใช้ Redis + PostgreSQL ค่อยปรับ WORKERS=2 ผ่าน Environment Variable

set -e
cd "$(dirname "$0")"

# Ensure persistent volume directory exists when DATA_DIR is configured (e.g. /data on Railway)
if [ -n "$DATA_DIR" ]; then
    mkdir -p "$DATA_DIR/uploads" "$DATA_DIR/chroma_db"
fi

# Safe optional local .env loading (cloud platforms inject env vars directly)
if [ -f .env ]; then
    set -a
    # shellcheck disable=SC1091
    source .env
    set +a
fi

PORT=${PORT:-5000}
WORKERS=${WORKERS:-1}
THREADS=${THREADS:-16}

if [ -n "$REDIS_URL" ] && [ "${START_CELERY_IN_WEB:-0}" = "1" ]; then
    echo ">>> Redis detected (START_CELERY_IN_WEB=1). Starting Celery worker in background..."
    celery -A celery_app.celery_app worker --loglevel=info --concurrency=2 &
fi

exec gunicorn \
    --worker-class=gthread \
    --workers="$WORKERS" \
    --threads="$THREADS" \
    --timeout=180 \
    --keepalive=5 \
    --max-requests=2000 \
    --max-requests-jitter=200 \
    --bind="0.0.0.0:$PORT" \
    --access-logfile=- \
    --error-logfile=- \
    --log-level=info \
    "app_server:app"
