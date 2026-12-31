#!/bin/sh
set -eu
cd /opt/audioai/app
if [ ! -w . ]; then
    echo "AudioAI application directory is not writable by user app" >&2
    exit 1
fi
python /opt/audioai/check_runtime.py
mkdir -p "$STORAGE_PATH/uploads" "$STORAGE_PATH/processing" "$STORAGE_PATH/results"
LOG_CONFIG=$(python /opt/audioai/configure_logging.py)
# exec makes Uvicorn PID 1, so SIGTERM reaches its lifespan shutdown handler.
exec python -m uvicorn app.main:app \
    --host "${APP_HOST:-::}" --port "${APP_PORT:-8888}" \
    --workers 1 --log-level "${UVICORN_LOG_LEVEL:-info}" \
    --log-config "$LOG_CONFIG" \
    --timeout-graceful-shutdown "${UVICORN_GRACEFUL_SHUTDOWN_SECONDS:-120}"
