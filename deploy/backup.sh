#!/usr/bin/env bash
# Back up database + photos into ./backups. Afterwards, archives older than BACKUP_KEEP_DAYS days (8 by
# default, from .env) are deleted; the newest always stays. The app cleans them up on its schedule too.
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

EXTRA=()
if [ -f "$DATA_DIR/hub/hub.db" ]; then  # Pineapple Hub: users, apps, grants
  "$APP_DIR/.venv/bin/python" -c "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d)"     "$DATA_DIR/hub/hub.db" "$TMP/hub.db"
  EXTRA=(hub.db)
fi

tar -czf "$OUT_DIR/mini-pineapple_$STAMP.tar.gz" -C "$TMP" baby.db "${EXTRA[@]}" -C "$DATA_DIR" photos
rm -rf "$TMP"
echo "Backup written: $OUT_DIR/mini-pineapple_$STAMP.tar.gz"

# Clean-up after the backup: archives older than BACKUP_KEEP_DAYS days, never the newest one
KEEP_DAYS="${BACKUP_KEEP_DAYS:-$(grep -E '^BACKUP_KEEP_DAYS=[0-9]+$' "$APP_DIR/.env" 2>/dev/null | cut -d= -f2 || true)}"
KEEP_DAYS="${KEEP_DAYS:-8}"
NEWEST="$(ls -1t "$OUT_DIR"/mini-pineapple_*.tar.gz | head -n 1)"
find "$OUT_DIR" -maxdepth 1 -type f -name 'mini-pineapple_*.tar.gz' -mmin +$((KEEP_DAYS * 1440)) \
  ! -path "$NEWEST" -print -delete | sed 's|^|Deleted (older than '"$KEEP_DAYS"' days): |'
