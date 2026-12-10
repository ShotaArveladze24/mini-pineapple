#!/usr/bin/env bash
# Update Mini Pineapple to the latest version on GitHub and restart it.
# Run on the Pi from the project folder:  bash deploy/update.sh
# Your .env and data/ (database, photos, documents) are not in git, so they are kept.
# Only "sudo systemctl restart mini-pineapple" needs sudo, unless the service setup itself changed.
set -euo pipefail

main() {  # wrapped in a function so bash reads the whole script before "git pull" may replace it
  cd "$(dirname "$0")/.."

  if [ -f data/baby.db ] && [ -x .venv/bin/python ]; then
    echo "==> Backing up before the update"
    bash deploy/backup.sh || echo "!! Backup failed - continuing with the update"
  fi

  echo "==> Downloading the latest version from GitHub"
  local before
  before="$(git rev-parse HEAD)"
  git pull --ff-only

  if [ ! -x .venv/bin/python ] || git diff --name-only "$before" HEAD | grep -qE '^deploy/(install\.sh|mini-pineapple\.service)$'; then
    echo "==> Service setup changed: running the full install"
    bash deploy/install.sh
    return
  fi

  echo "==> Updating Python packages"
  .venv/bin/pip install --quiet --disable-pip-version-check -r requirements.txt

  echo "==> Restarting the app"
  sudo systemctl restart mini-pineapple
  if systemctl --user cat pineapple-hub >/dev/null 2>&1; then
    echo "==> Restarting Pineapple Hub"
    systemctl --user restart pineapple-hub
  fi
  sleep 3
  systemctl is-active --quiet mini-pineapple && echo "==> Running $(git log --oneline -1)" \
    || { echo "!! The app did not start - see: journalctl -u mini-pineapple -n 50"; exit 1; }
}

main "$@"
exit
