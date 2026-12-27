#!/usr/bin/env bash
# Manage boot-time autostart via systemd --user (with loginctl linger for pre-login boot launch)
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE_NAME="hw-observability.service"
TEMPLATE_FILE="$PROJECT_DIR/systemd/hw-observability.service.template"
USER_SYSTEMD_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
TARGET_UNIT="$USER_SYSTEMD_DIR/$SERVICE_NAME"
DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DESKTOP_FILE="$DESKTOP_DIR/hw-observability-dashboard.desktop"

cmd="${1:-status}"

install_service() {
  echo "[1/5] Preparing systemd user unit at $TARGET_UNIT..."
  mkdir -p "$USER_SYSTEMD_DIR" "$PROJECT_DIR/data"
  sed "s|__PROJECT_DIR__|$PROJECT_DIR|g" "$TEMPLATE_FILE" > "$TARGET_UNIT"

  echo "[2/5] Ensuring loginctl linger is enabled for $USER (allows launch immediately at boot)..."
  LINGER_STATE="$(loginctl show-user "$USER" -p Linger --value 2>/dev/null || echo "no")"
  if [ "$LINGER_STATE" != "yes" ]; then
    loginctl enable-linger "$USER" || {
      echo "Warning: Could not enable loginctl linger automatically; service will still launch at user login."
    }
  else
    echo "      Linger=yes already active (service starts automatically at machine boot)."
  fi

  echo "[3/5] Stopping any standalone manual instance to hand off port 127.0.0.1:8000 cleanly..."
  "$PROJECT_DIR/stop.sh" >/dev/null 2>&1 || true

  echo "[4/5] Reloading systemd --user and enabling $SERVICE_NAME..."
  systemctl --user daemon-reload
  systemctl --user enable --now "$SERVICE_NAME"

  echo "[5/5] Installing desktop launcher shortcut at $DESKTOP_FILE..."
  mkdir -p "$DESKTOP_DIR"
  cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=Hardware Observability Dashboard
Comment=Dell G15 5520 Local Real-Time Hardware Telemetry (127.0.0.1:8000)
Exec=xdg-open http://127.0.0.1:8000
Icon=utilities-system-monitor
Terminal=false
Categories=System;Monitor;
EOF

  echo ""
  echo "Waiting for http://127.0.0.1:8000/api/health..."
  for _ in $(seq 1 30); do
    if curl -fsS http://127.0.0.1:8000/api/health >/dev/null 2>&1; then
      echo "SUCCESS: $SERVICE_NAME is enabled for boot autostart and live at http://127.0.0.1:8000"
      systemctl --user --no-pager -l status "$SERVICE_NAME" | head -n 16
      return 0
    fi
    sleep 0.5
  done
  echo "Service started; check logs with: ./scripts/autostart.sh logs"
}

uninstall_service() {
  echo "Disabling and removing $SERVICE_NAME..."
  systemctl --user disable --now "$SERVICE_NAME" 2>/dev/null || true
  rm -f "$TARGET_UNIT" "$DESKTOP_FILE"
  systemctl --user daemon-reload
  echo "Autostart removed cleanly."
}

show_status() {
  echo "=== Boot Linger State ($USER) ==="
  loginctl show-user "$USER" -p Linger -p State 2>/dev/null || true
  echo ""
  echo "=== systemd --user Unit Status ==="
  systemctl --user --no-pager -l status "$SERVICE_NAME" || true
  echo ""
  echo "=== Live API Health ==="
  curl -fsS http://127.0.0.1:8000/api/health | python3 -c "import sys,json; d=json.load(sys.stdin); print('LIVE OK | bind:', d['bind_host'], d['bind_port'], '| sensors:', d['coverage']['successfully_monitored_sensors'], '/', d['coverage']['total_discovered_sensors'])" 2>/dev/null || echo "API not reachable on 127.0.0.1:8000"
}

case "$cmd" in
  install|enable)
    install_service
    ;;
  uninstall|disable|remove)
    uninstall_service
    ;;
  restart)
    systemctl --user restart "$SERVICE_NAME"
    show_status
    ;;
  logs)
    journalctl --user -u "$SERVICE_NAME" -n 80 --no-pager
    ;;
  status)
    show_status
    ;;
  *)
    echo "Usage: $0 {install|uninstall|status|restart|logs}"
    exit 2
    ;;
esac
