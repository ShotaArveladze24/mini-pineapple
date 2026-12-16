#!/usr/bin/env bash
# Installs or updates 🛍️ TGTG History behind Pineapple Hub (in the 📁 Other folder).
#
#   bash deploy/tgtghistory/install.sh    (safe to re-run)
#
# The code is tgtghistory/ in this repository (Python standard library only, no venv). It shows the Too Good To Go
# notifications the tgtg scanner sent on Telegram, from the database its sent_log.py writes
# (~/tgtg-data/sent_notifications.db, or TGTG_SENT_DB=... bash deploy/tgtghistory/install.sh). It only reads it.
# Its folder ~/Webapp_PNC/tgtg-history (next to the hub) holds only .env, where the hub writes the shared secret.
# Listens on 127.0.0.1:8013 only. No sudo: user service "tgtg-history". Docs: docs/TGTGHISTORY.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
CODE="$HUB_DIR/tgtghistory"
TH_DIR="${TH_DIR:-$(dirname "$HUB_DIR")/tgtg-history}"   # next to the hub, where the hub looks for it
DB="${TGTG_SENT_DB:-$HOME/tgtg-data/sent_notifications.db}"
PORT=8013

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

[ -x /usr/bin/python3 ] || die "/usr/bin/python3 is missing."
[ -f "$CODE/app.py" ] || die "$CODE/app.py is missing: run git pull in $HUB_DIR first."
[ -f "$DB" ] || say "Note: $DB does not exist yet; the page will say so until the scanner sends a notification."
mkdir -p "$TH_DIR"
touch "$TH_DIR/.env"
chmod 600 "$TH_DIR/.env"

if ! grep -q '^HUB_SECRET=.' "$TH_DIR/.env"; then
  if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
    say "Letting Pineapple Hub register the app (it writes the shared secret into $TH_DIR/.env)"
    systemctl --user restart pineapple-hub
    for _ in $(seq 1 30); do grep -q '^HUB_SECRET=.' "$TH_DIR/.env" && break; sleep 1; done
  fi
  grep -q '^HUB_SECRET=.' "$TH_DIR/.env" || die "The hub did not register TGTG History. Is mini-pineapple up to \
date (git pull), is the hub running, and was the app deleted in Admin → Apps? See docs/TGTGHISTORY.md."
fi

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__DIR__|$TH_DIR|g" -e "s|__CODE__|$CODE|g" -e "s|__DB__|$DB|g" "$HERE/tgtghistory.service" \
  > "$UNITS/tgtg-history.service"
systemctl --user daemon-reload
systemctl --user enable tgtg-history.service >/dev/null
systemctl --user restart tgtg-history.service

say "Checking it answers"
code=000
for _ in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/health" || true)
  [ "$code" = 200 ] && break
  sleep 1
done
[ "$code" = 200 ] || die "TGTG History did not start. Check: systemctl --user status tgtg-history"
[ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/")" = 403 ] \
  || die "TGTG History answers without the hub's secret."
ss -ltn | grep -q "127.0.0.1:$PORT " || die "TGTG History is not limited to 127.0.0.1:$PORT."
echo "TGTG History answers on 127.0.0.1:$PORT, only to the hub."
echo
echo "Done. Open the hub, then 📁 Other → 🛍️ TGTG History. People other than the Admin need it ticked in"
echo "Admin → Access."
