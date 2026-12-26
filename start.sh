#!/usr/bin/env bash
# Launch Dell G15 5520 Hardware Observability Platform on http://127.0.0.1:8000
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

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

cleanup() {
  rm -f "$PID_FILE"
}
trap cleanup EXIT INT TERM

echo "======================================================================"
echo " Dell G15 5520 — Linux Hardware Observability Platform"
echo " Binding strictly to local loopback: http://${HOST}:${PORT}"
echo " Hardware Mode: READ-ONLY (Zero hardware/PWM/EC/firmware writes)"
echo " Press Ctrl+C or run ./stop.sh for graceful SQLite WAL & NVML shutdown"
echo "======================================================================"

"$PROJECT_DIR/.venv/bin/python" -c "import os; open('$PID_FILE','w').write(str(os.getpid()))" >/dev/null 2>&1 || true

exec "$PROJECT_DIR/.venv/bin/uvicorn" backend.main:app \
  --host "$HOST" \
  --port "$PORT" \
  --no-access-log \
  --timeout-graceful-shutdown 5
