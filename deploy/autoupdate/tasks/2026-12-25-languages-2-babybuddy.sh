#!/usr/bin/env bash
# Rebuild 👶 Baby Buddy (Docker) with the language chosen in the hub, Spanish included (2026-12-25). Run once by the
# auto-update, only where it is installed; by hand: bash deploy/babybuddy/install.sh
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
systemctl --user cat babybuddy >/dev/null 2>&1 || { echo "babybuddy: not installed here"; exit 0; }
bash "$REPO/deploy/babybuddy/install.sh"
