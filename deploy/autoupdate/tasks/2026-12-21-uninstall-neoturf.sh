#!/usr/bin/env bash
# Uninstall NeoTurf Scotland (removed from the hub on 2026-12-21): stop and remove its user service, delete the
# downloaded patches (~/Webapp_PNC/neoturf-scotland, about 2 MB). Run once by the auto-update; by hand: bash <this file>.
set -uo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
NT_DIR="$(dirname "$REPO")/neoturf-scotland"
UNIT="$HOME/.config/systemd/user/neoturf.service"

systemctl --user disable --now neoturf.service 2>/dev/null || true
rm -f "$UNIT"
systemctl --user daemon-reload
systemctl --user reset-failed neoturf.service 2>/dev/null || true
# only the NeoTurfScotland download (its MAME/ and AP/ patch folders and git checkout): never another folder
if [ -d "$NT_DIR/MAME" ] && [ -d "$NT_DIR/AP" ] && [ -d "$NT_DIR/.git" ]; then
  rm -rf "$NT_DIR"
  echo "removed $NT_DIR"
elif [ -e "$NT_DIR" ]; then
  echo "left $NT_DIR: it does not look like the NeoTurfScotland download"
fi
if curl -s -o /dev/null -m 3 http://127.0.0.1:8016/; then echo "WARNING: something still answers on port 8016"; fi
echo "NeoTurf Scotland uninstalled"
