#!/usr/bin/env bash
# Installs or updates Tabboz Simulator (https://github.com/andreax79/tabboz, GPL-3.0) on this Pi, behind
# Pineapple Hub.
#
#   bash deploy/tabboz/install.sh    install, or update to the latest version (safe to re-run)
#
# The game is a ready-made WebAssembly build (no compiling): a small Python server (serve.py) gives its files
# on 127.0.0.1:8005 only, so people reach it through the hub (Telegram login and Admin → Access).
# No sudo: it runs as the user service "tabboz". Docs: docs/TABBOZ.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
TB_DIR="${TB_DIR:-$(dirname "$HUB_DIR")/tabboz}"   # next to the hub, where the hub looks for it
TB_REPO="${TB_REPO:-https://github.com/andreax79/tabboz.git}"

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null || die "git is not installed."
command -v python3 >/dev/null || die "python3 is not installed."

if [ -d "$TB_DIR/.git" ]; then
  say "Updating $TB_DIR"
  git -C "$TB_DIR" pull --ff-only
else
  say "Downloading Tabboz Simulator into $TB_DIR"
  git clone --depth 1 "$TB_REPO" "$TB_DIR"
fi
[ -f "$TB_DIR/index.html" ] && [ -f "$TB_DIR/zarrosim.wasm" ] || die "The download has no web build (index.html, zarrosim.wasm)."

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__TB_DIR__|$TB_DIR|g" -e "s|__SERVE__|$HERE/serve.py|g" "$HERE/tabboz.service" > "$UNITS/tabboz.service"
systemctl --user daemon-reload
systemctl --user enable tabboz.service >/dev/null
systemctl --user restart tabboz.service

say "Checking it answers"
for _ in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8005/ || true)
  [ "$code" = 200 ] && break
  sleep 1
done
[ "$code" = 200 ] || die "Tabboz does not answer on 127.0.0.1:8005: journalctl --user -u tabboz -n 30"
echo "Tabboz Simulator answers on 127.0.0.1:8005."

if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
  say "Restarting Pineapple Hub so it adds the 🛵 Tabboz Simulator button"
  systemctl --user restart pineapple-hub
fi
cat <<MSG

Done. Open the hub's apps page: Tabboz Simulator is there for the Admin. To let other people play,
tick them in Admin → Access. Update later with the same command: bash deploy/tabboz/install.sh
MSG
