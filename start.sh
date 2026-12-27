#!/usr/bin/env bash
# Launch Dell G15 5520 Hardware Observability Platform on http://127.0.0.1:8000
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

SYSTEMD_MODE=0
if [ "${1:-}" = "--systemd" ]; then
  SYSTEMD_MODE=1
fi

# Prevent port conflict if already managed and running under systemd --user
if [ "$SYSTEMD_MODE" -eq 0 ] && command -v systemctl >/dev/null 2>&1; then
  if systemctl --user is-active --quiet hw-observability.service 2>/dev/null; then
    echo "hw-observability.service is already running under systemd --user at http://127.0.0.1:${HWOBS_PORT:-8000}"
    echo "Use './scripts/autostart.sh status' to inspect or './scripts/autostart.sh restart' to restart."
    exit 0
  fi
fi

if [ ! -x "$PROJECT_DIR/.venv/bin/uvicorn" ]; then
  echo "Virtual environment not initialized. Running ./install.sh first..."
  "$PROJECT_DIR/install.sh"
fi

if [ ! -f "$PROJECT_DIR/frontend/dist/index.html" ]; then
  echo "Frontend bundle missing. Building frontend..."
  export PATH="$PROJECT_DIR/.tools/node/bin:$PATH"
  (cd "$PROJECT_DIR/frontend" && npm run build)
fi

mkdir -p "$PROJECT_DIR/data"
PID_FILE="$PROJECT_DIR/data/hwobs.pid"

# Enforce strictly local loopback binding (127.0.0.1:8000) and clean PYTHONPATH
export PYTHONPATH="$PROJECT_DIR"
HOST="127.0.0.1"
PORT="${HWOBS_PORT:-8000}"

# Write actual shell PID which becomes uvicorn via exec
echo "$$" > "$PID_FILE"

echo "======================================================================"
echo " Dell G15 5520 — Linux Hardware Observability Platform"
echo " Binding strictly to local loopback: http://${HOST}:${PORT}"
echo " Hardware Mode: READ-ONLY (Zero hardware/PWM/EC/firmware writes)"
echo "======================================================================"

exec "$PROJECT_DIR/.venv/bin/uvicorn" backend.main:app \
  --host "$HOST" \
  --port "$PORT" \
  --no-access-log \
  --timeout-graceful-shutdown 5
