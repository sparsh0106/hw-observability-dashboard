#!/usr/bin/env bash
# Graceful Shutdown Script — Stops systemd user service or standalone uvicorn PID cleanly
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$PROJECT_DIR/data/hwobs.pid"

if command -v systemctl >/dev/null 2>&1; then
  if systemctl --user is-active --quiet hw-observability.service 2>/dev/null; then
    echo "Stopping systemd user service hw-observability.service gracefully..."
    systemctl --user stop hw-observability.service
    rm -f "$PID_FILE"
    echo "hw-observability.service stopped cleanly."
    exit 0
  fi
fi

PIDS="$(pgrep -f "uvicorn backend.main:app" || true)"
if [ -z "$PIDS" ] && [ -f "$PID_FILE" ]; then
  PIDS="$(cat "$PID_FILE" 2>/dev/null || true)"
fi

if [ -z "$PIDS" ]; then
  echo "No running Hardware Observability instance detected."
  rm -f "$PID_FILE"
  exit 0
fi

echo "Sending SIGTERM for graceful shutdown to PID(s): $PIDS"
for pid in $PIDS; do
  kill -TERM "$pid" 2>/dev/null || true
done

for _ in $(seq 1 25); do
  if ! pgrep -f "uvicorn backend.main:app" >/dev/null 2>&1; then
    rm -f "$PID_FILE"
    echo "Hardware Observability Platform stopped cleanly."
    exit 0
  fi
  sleep 0.2
done

echo "Warning: process still exiting after 5s."
