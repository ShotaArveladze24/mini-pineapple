#!/usr/bin/env bash
# Install 🏠 Home Organizer (added to the hub on 2026-12-22). Run once by the auto-update; by hand:
# bash deploy/homeorg/install.sh
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
bash "$REPO/deploy/homeorg/install.sh"
