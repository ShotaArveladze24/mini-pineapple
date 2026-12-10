#!/usr/bin/env bash
# Install (or reinstall) Pineapple Hub as a service of the Pi user and put it on the public address.
# Run from the mini-pineapple folder:  bash deploy/hub-install.sh
# Needs no sudo: user services keep running after logout because "linger" is on (loginctl enable-linger).
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${HUB_PORT:-8100}"
UNIT_DIR="$HOME/.config/systemd/user"

echo "==> Installing the pineapple-hub user service (port $PORT)"
mkdir -p "$UNIT_DIR"
sed -e "s|__DIR__|$APP_DIR|g" -e "s|__PORT__|$PORT|g" "$APP_DIR/deploy/pineapple-hub.service" > "$UNIT_DIR/pineapple-hub.service"
systemctl --user daemon-reload
systemctl --user enable pineapple-hub >/dev/null
systemctl --user restart pineapple-hub
for _ in $(seq 1 20); do
  curl -fsS "http://127.0.0.1:$PORT/hub/healthz" >/dev/null 2>&1 && break
  sleep 1
done
curl -fsS "http://127.0.0.1:$PORT/hub/healthz" >/dev/null || { echo "!! The hub did not start: journalctl --user -u pineapple-hub -n 50"; exit 1; }
echo "==> Hub running on 127.0.0.1:$PORT"

if [ "${SKIP_TAILSCALE:-0}" != "1" ] && command -v tailscale >/dev/null; then
  echo "==> Pointing the public address (Tailscale Funnel 443 and 8443) to the hub"
  tailscale funnel --bg --https=443 "http://127.0.0.1:$PORT" >/dev/null
  tailscale funnel --bg --https=8443 "http://127.0.0.1:$PORT" >/dev/null
  tailscale funnel status | sed -n '1,12p'
fi
