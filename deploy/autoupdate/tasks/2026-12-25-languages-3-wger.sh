#!/usr/bin/env bash
# Rebuild 🏋️ Fitness Coach (Docker) with the language chosen in the hub, Spanish included (2026-12-25). Run once by the
# auto-update, only where it is installed; by hand: bash deploy/wger/install.sh
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
systemctl --user cat wger >/dev/null 2>&1 || { echo "wger: not installed here"; exit 0; }
bash "$REPO/deploy/wger/install.sh"
