#!/usr/bin/env bash
# Install the File Watcher (2026-12-31). Run once by the auto-update; by hand: bash deploy/filewatcher/install.sh
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
bash "$REPO/deploy/filewatcher/install.sh"
