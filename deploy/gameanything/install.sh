#!/usr/bin/env bash
# Installs or updates the Game-Anything games (https://github.com/HKUDS/Game-Anything, MIT) on this Pi, behind
# Pineapple Hub.
#
#   bash deploy/gameanything/install.sh    install, or update to the latest games (safe to re-run)
#
# Only the 16 ready-made browser games are downloaded (no AI tools, no Node.js, nothing to build). A small Python
# server (serve.py) gives them, with a page listing them, on 127.0.0.1:8005 only, so people reach them through
# the hub (Telegram login and Admin → Access). No sudo: it runs as the user service "game-anything".
# Docs: docs/GAMEANYTHING.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
GA_DIR="${GA_DIR:-$(dirname "$HUB_DIR")/game-anything}"   # next to the hub, where the hub looks for it
GA_REPO="${GA_REPO:-https://github.com/HKUDS/Game-Anything.git}"
# What is checked out: the games, their covers and the licence texts
SPARSE=(/LICENSE /THIRD_PARTY_NOTICES.md '/games/*/ga.json' '/games/*/game/'
        '/games/*/store/hub-cover.en.webp' '/games/*/store/keyart-3x4.png')

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null || die "git is not installed."
command -v python3 >/dev/null || die "python3 is not installed."

if [ -d "$GA_DIR/.git" ]; then
  say "Updating the games in $GA_DIR"
  git -C "$GA_DIR" sparse-checkout set --no-cone "${SPARSE[@]}"
  git -C "$GA_DIR" pull --ff-only --depth 1
else
  say "Downloading the Game-Anything games into $GA_DIR (about 90 MB)"
  git clone --depth 1 --filter=blob:none --no-checkout "$GA_REPO" "$GA_DIR"
  git -C "$GA_DIR" sparse-checkout set --no-cone "${SPARSE[@]}"
  git -C "$GA_DIR" checkout
fi
ls "$GA_DIR"/games/*/game/index.html >/dev/null 2>&1 || die "The download has no games (games/*/game/index.html)."

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__GA_DIR__|$GA_DIR|g" -e "s|__SERVE__|$HERE/serve.py|g" "$HERE/game-anything.service" \
  > "$UNITS/game-anything.service"
systemctl --user daemon-reload
systemctl --user enable game-anything.service >/dev/null
systemctl --user restart game-anything.service

say "Checking it answers"
code=000
for _ in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8005/ || true)
  [ "$code" = 200 ] && break
  sleep 1
done
[ "$code" = 200 ] || die "The games do not answer on 127.0.0.1:8005: journalctl --user -u game-anything -n 30"
echo "Game-Anything answers on 127.0.0.1:8005 ($(ls -d "$GA_DIR"/games/*/game | wc -l) games)."

if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
  say "Restarting Pineapple Hub so it adds the 🎮 Game-Anything button"
  systemctl --user restart pineapple-hub
fi
cat <<MSG

Done. Open the hub's apps page: Game-Anything is there for the Admin. To let other people play,
tick them in Admin → Access. Update later with the same command: bash deploy/gameanything/install.sh
MSG
