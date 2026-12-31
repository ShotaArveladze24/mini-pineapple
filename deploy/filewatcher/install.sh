#!/usr/bin/env bash
# Installs or updates the File Watcher (every day at 07:45 it imports the JSON files of Claude's scheduled tasks).
#
#   bash deploy/filewatcher/install.sh    (safe to re-run; the key and the list of imported files are kept)
#
# Its folder is ~/Webapp_PNC/file-watcher. No sudo: user timer "pineapple-filewatcher". Docs: docs/FILEWATCHER.md
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
CODE="$HUB_DIR/filewatcher"
DIR="${FW_DIR:-$(dirname "$HUB_DIR")/file-watcher}"
/usr/bin/python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || { echo "ERROR: Python 3.11 is needed." >&2; exit 1; }
mkdir -p "$DIR/inbox"
chmod 700 "$DIR"
[ -f "$DIR/key" ] || ssh-keygen -q -t ed25519 -N "" -C "raspberry-file-watcher" -f "$DIR/key"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__DIR__|$DIR|g" -e "s|__CODE__|$CODE|g" "$HERE/pineapple-filewatcher.service" > "$UNITS/pineapple-filewatcher.service"
cp "$HERE/pineapple-filewatcher.timer" "$UNITS/"
systemctl --user daemon-reload
systemctl --user enable pineapple-filewatcher.timer >/dev/null
systemctl --user restart pineapple-filewatcher.timer
echo "The File Watcher runs every day at 07:45. The Raspberry's public key, to add once to the private repository"
echo "(GitHub → pineapple-inbox → Settings → Deploy keys, without write access):"
cat "$DIR/key.pub"
