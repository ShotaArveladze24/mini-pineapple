#!/usr/bin/env bash
# Back up database + photos into ./backups (keeps the last 14).
# Daily at 03:00:  (crontab -l; echo "0 3 * * * bash $PWD/deploy/backup.sh") | crontab -
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="$APP_DIR/data"
OUT_DIR="${BACKUP_DIR:-$APP_DIR/backups}"
STAMP="$(date +%Y%m%d_%H%M%S)"
TMP="$(mktemp -d)"
mkdir -p "$OUT_DIR"

# Consistent copy of SQLite while the app is running
"$APP_DIR/.venv/bin/python" - "$DATA_DIR/baby.db" "$TMP/baby.db" <<'EOF'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1]); dst = sqlite3.connect(sys.argv[2])
src.backup(dst); dst.close(); src.close()
EOF

tar -czf "$OUT_DIR/mini-pineapple_$STAMP.tar.gz" -C "$TMP" baby.db -C "$DATA_DIR" photos
rm -rf "$TMP"
ls -1t "$OUT_DIR"/mini-pineapple_*.tar.gz | tail -n +15 | xargs -r rm --
echo "Backup written: $OUT_DIR/mini-pineapple_$STAMP.tar.gz"
