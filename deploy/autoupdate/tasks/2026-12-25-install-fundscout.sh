#!/usr/bin/env bash
# Install 💰 Funding Scout (added to the hub on 2026-12-25). Run once by the auto-update; by hand:
# bash deploy/fundscout/install.sh
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
bash "$REPO/deploy/fundscout/install.sh"
