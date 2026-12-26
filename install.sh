#!/usr/bin/env bash
# Idempotent Native Ubuntu Installation Script — Dell G15 5520 Hardware Observability Platform
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

echo "[1/4] Setting up isolated Python virtual environment (.venv)..."
PYTHON_BIN="$(command -v python3)"
if [ ! -d "$PROJECT_DIR/.venv" ]; then
  "$PYTHON_BIN" -m venv --system-site-packages "$PROJECT_DIR/.venv"
fi

echo "[2/4] Installing Python backend telemetry dependencies..."
PYTHONPATH="$PROJECT_DIR" "$PROJECT_DIR/.venv/bin/pip" install --quiet -r "$PROJECT_DIR/requirements.txt"

echo "[3/4] Ensuring Node.js LTS toolchain for React + ECharts frontend..."
if ! command -v node >/dev/null 2>&1; then
  if [ ! -x "$PROJECT_DIR/.tools/node/bin/node" ]; then
    echo "      Downloading standalone Node.js v22.14.0 LTS (linux-x64) into .tools/node..."
    mkdir -p "$PROJECT_DIR/.tools/node"
    curl -fsSL https://nodejs.org/dist/v22.14.0/node-v22.14.0-linux-x64.tar.xz -o "$PROJECT_DIR/.tools/node.tar.xz"
    tar -xJf "$PROJECT_DIR/.tools/node.tar.xz" -C "$PROJECT_DIR/.tools/node" --strip-components=1
    rm -f "$PROJECT_DIR/.tools/node.tar.xz"
  fi
  export PATH="$PROJECT_DIR/.tools/node/bin:$PATH"
fi

echo "[4/4] Building production React + TypeScript + Tailwind + ECharts frontend..."
cd "$PROJECT_DIR/frontend"
npm install --no-audit --no-fund
npm run build

cd "$PROJECT_DIR"
mkdir -p "$PROJECT_DIR/data"

echo ""
echo "Installation complete!"
echo "Launch the observability platform locally with:"
echo "  ./start.sh"
echo "Dashboard URL: http://127.0.0.1:8000"
