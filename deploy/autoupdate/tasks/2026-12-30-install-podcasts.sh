#!/usr/bin/env bash
# Install 🎙️ Podcasts (added to the hub on 2026-12-30). Run once by the auto-update; by hand:
# bash deploy/podcasts/install.sh
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
bash "$REPO/deploy/podcasts/install.sh"
