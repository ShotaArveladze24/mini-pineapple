#!/usr/bin/env bash
# Install ⛳ NeoTurf Scotland (added to the hub on 2026-12-20). Run once by the auto-update; by hand:
# bash deploy/neoturf/install.sh
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
bash "$REPO/deploy/neoturf/install.sh"
