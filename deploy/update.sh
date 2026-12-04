#!/usr/bin/env bash
# Update Mini Pineapple to the latest version on GitHub and restart it.
# Run on the Pi from the project folder:  bash deploy/update.sh
# Your .env and data/ (database, photos, documents) are not in git, so they are kept.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -f data/baby.db ] && [ -x .venv/bin/python ]; then
  echo "==> Backing up before the update"
  bash deploy/backup.sh || echo "!! Backup failed - continuing with the update"
fi

echo "==> Downloading the latest version from GitHub"
git pull --ff-only

echo "==> Reinstalling dependencies and restarting the service"
bash deploy/install.sh
