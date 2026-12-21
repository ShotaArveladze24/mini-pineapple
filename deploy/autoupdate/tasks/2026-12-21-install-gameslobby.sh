#!/usr/bin/env bash
# Install 🎲 GamesLobby (added to the hub on 2026-12-21, in place of NeoTurf Scotland). Run once by the
# auto-update; by hand: bash deploy/gameslobby/install.sh
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
# it uses port 8016, which NeoTurf Scotland had: make sure that one is gone first
systemctl --user disable --now neoturf.service 2>/dev/null || true
bash "$REPO/deploy/gameslobby/install.sh"
