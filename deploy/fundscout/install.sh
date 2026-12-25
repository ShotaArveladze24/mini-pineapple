#!/usr/bin/env bash
# Installs or updates 💰 Funding Scout behind Pineapple Hub (in the 📚 Knowledge folder).
#
#   bash deploy/fundscout/install.sh    (safe to re-run; calls, favourites and settings are kept)
#
# The code is fundscout/ in this repository (Python standard library). Its folder ~/Webapp_PNC/funding-scout (next to
# the hub) holds .env (the hub's shared secret, the mail password) and fundscout.db.
# Listens on 127.0.0.1:8021 only. No sudo: user service "funding-scout". Docs: docs/FUNDSCOUT.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
CODE="$HUB_DIR/fundscout"
FS_DIR="${FS_DIR:-$(dirname "$HUB_DIR")/funding-scout}"   # next to the hub, where the hub looks for it
PORT=8021

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

[ -x /usr/bin/python3 ] || die "/usr/bin/python3 is missing."
/usr/bin/python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || die "Python 3.11 or newer is needed."
[ -f "$CODE/app.py" ] || die "$CODE/app.py is missing: run git pull in $HUB_DIR first."
mkdir -p "$FS_DIR"
touch "$FS_DIR/.env"
chmod 600 "$FS_DIR/.env"

if ! grep -q '^HUB_SECRET=.' "$FS_DIR/.env"; then
  if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
    say "Letting Pineapple Hub register the app (it writes the shared secret into $FS_DIR/.env)"
    systemctl --user restart pineapple-hub
    for _ in $(seq 1 30); do grep -q '^HUB_SECRET=.' "$FS_DIR/.env" && break; sleep 1; done
  fi
  grep -q '^HUB_SECRET=.' "$FS_DIR/.env" || die "The hub did not register Funding Scout. Is mini-pineapple up to \
date (git pull), is the hub running, and was the app deleted in Admin → Apps? See docs/FUNDSCOUT.md."
fi

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__DIR__|$FS_DIR|g" -e "s|__CODE__|$CODE|g" "$HERE/funding-scout.service" > "$UNITS/funding-scout.service"
systemctl --user daemon-reload
systemctl --user enable funding-scout.service >/dev/null
systemctl --user restart funding-scout.service

say "Checking it answers"
code=000
for _ in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/health" || true)
  [ "$code" = 200 ] && break
  sleep 1
done
[ "$code" = 200 ] || die "Funding Scout did not start. Check: journalctl --user -u funding-scout -n 30"
[ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/")" = 403 ] \
  || die "Funding Scout answers without the hub's secret."
echo "Funding Scout answers on 127.0.0.1:$PORT, only to the hub."

if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
  say "Restarting Pineapple Hub so it shows the 💰 Funding Scout button (in 📚 Knowledge)"
  systemctl --user restart pineapple-hub
fi
echo
echo "Done. Open the hub, then 📚 Knowledge → 💰 Funding Scout. People other than the Admin need it ticked in"
echo "Admin → Access. Back up ~/Webapp_PNC/funding-scout (its database)."
