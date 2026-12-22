#!/usr/bin/env bash
# Install ☁️ Nextcloud (added to the hub on 2026-12-22). Run once by the auto-update; by hand:
# bash deploy/nextcloud/install.sh (needs Docker and this user in the docker group)
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
bash "$REPO/deploy/nextcloud/install.sh"
