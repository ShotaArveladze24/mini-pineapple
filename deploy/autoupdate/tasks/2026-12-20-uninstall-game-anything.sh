#!/usr/bin/env bash
# Uninstall Game-Anything (removed from the hub on 2026-12-20): stop and remove its user service, delete its games
# (~/Webapp_PNC/game-anything, about 90 MB). Run once by the auto-update; by hand: bash <this file>.
set -uo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
GA_DIR="$(dirname "$REPO")/game-anything"
UNIT="$HOME/.config/systemd/user/game-anything.service"

systemctl --user disable --now game-anything.service 2>/dev/null || true
rm -f "$UNIT"
systemctl --user daemon-reload
systemctl --user reset-failed game-anything.service 2>/dev/null || true
# only the Game-Anything download (its games/ folder and git checkout): never another folder
if [ -d "$GA_DIR/games" ] && [ -d "$GA_DIR/.git" ]; then
  rm -rf "$GA_DIR"
  echo "removed $GA_DIR"
elif [ -e "$GA_DIR" ]; then
  echo "left $GA_DIR: it does not look like the Game-Anything download"
fi
if curl -s -o /dev/null -m 3 http://127.0.0.1:8005/; then echo "WARNING: something still answers on port 8005"; fi
echo "Game-Anything uninstalled"
