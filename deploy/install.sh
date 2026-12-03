#!/usr/bin/env bash
# Install Mini Pineapple as a systemd service on Raspberry Pi OS.
# Run from the project folder:  bash deploy/install.sh
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_USER="${SUDO_USER:-$USER}"
PORT="${PORT:-8000}"

echo "==> Installing system packages"
sudo apt-get update
sudo apt-get install -y python3-venv python3-pip

echo "==> Creating virtualenv in $APP_DIR/.venv"
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --upgrade pip
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"

if [ ! -f "$APP_DIR/.env" ]; then
  cp "$APP_DIR/.env.example" "$APP_DIR/.env"
  echo "!! Created .env from the example - edit it (token, password) and re-run this script."
fi
chmod 600 "$APP_DIR/.env"
mkdir -p "$APP_DIR/data"

echo "==> Installing systemd service (user: $APP_USER, port: $PORT)"
sed -e "s|__USER__|$APP_USER|g" -e "s|__DIR__|$APP_DIR|g" -e "s|__PORT__|$PORT|g" \
  "$APP_DIR/deploy/mini-pineapple.service" | sudo tee /etc/systemd/system/mini-pineapple.service > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable mini-pineapple
sudo systemctl restart mini-pineapple

sleep 3
sudo systemctl --no-pager status mini-pineapple | head -n 12 || true
IP="$(hostname -I | awk '{print $1}')"
echo
echo "==> Done. Open http://$IP:$PORT  (or http://$(hostname).local:$PORT)"
echo "    Logs: journalctl -u mini-pineapple -f"
