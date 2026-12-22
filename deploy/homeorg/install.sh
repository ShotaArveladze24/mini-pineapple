#!/usr/bin/env bash
# Installs or updates 🏠 Home Organizer behind Pineapple Hub (in the 🧰 Tools folder).
#
#   bash deploy/homeorg/install.sh    (safe to re-run; the inventory is kept)
#
# The code is homeorg/ in this repository (Python standard library). Its folder ~/Webapp_PNC/home-organizer (next to
# the hub) holds .env (the hub's shared secret), homeorg.db (houses, places, items) and photos/ + thumbs/.
# Listens on 127.0.0.1:8019 only. No sudo: user service "home-organizer". Docs: docs/HOMEORG.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
CODE="$HUB_DIR/homeorg"
HO_DIR="${HO_DIR:-$(dirname "$HUB_DIR")/home-organizer}"   # next to the hub, where the hub looks for it
PORT=8019

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

[ -x /usr/bin/python3 ] || die "/usr/bin/python3 is missing."
/usr/bin/python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || die "Python 3.11 or newer is needed."
[ -f "$CODE/app.py" ] || die "$CODE/app.py is missing: run git pull in $HUB_DIR first."
mkdir -p "$HO_DIR"
touch "$HO_DIR/.env"
chmod 600 "$HO_DIR/.env"

if ! grep -q '^HUB_SECRET=.' "$HO_DIR/.env"; then
  if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
    say "Letting Pineapple Hub register the app (it writes the shared secret into $HO_DIR/.env)"
    systemctl --user restart pineapple-hub
    for _ in $(seq 1 30); do grep -q '^HUB_SECRET=.' "$HO_DIR/.env" && break; sleep 1; done
  fi
  grep -q '^HUB_SECRET=.' "$HO_DIR/.env" || die "The hub did not register Home Organizer. Is mini-pineapple up to \
date (git pull), is the hub running, and was the app deleted in Admin → Apps? See docs/HOMEORG.md."
fi

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__DIR__|$HO_DIR|g" -e "s|__CODE__|$CODE|g" "$HERE/home-organizer.service" > "$UNITS/home-organizer.service"
systemctl --user daemon-reload
systemctl --user enable home-organizer.service >/dev/null
systemctl --user restart home-organizer.service

say "Checking it answers"
code=000
for _ in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/health" || true)
  [ "$code" = 200 ] && break
  sleep 1
done
[ "$code" = 200 ] || die "Home Organizer did not start. Check: journalctl --user -u home-organizer -n 30"
[ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/")" = 403 ] \
  || die "Home Organizer answers without the hub's secret."
echo "Home Organizer answers on 127.0.0.1:$PORT, only to the hub."

if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
  say "Restarting Pineapple Hub so it shows the 🏠 Home Organizer button (in 🧰 Tools)"
  systemctl --user restart pineapple-hub
fi
echo
echo "Done. Open the hub, then 🧰 Tools → 🏠 Home Organizer. People other than the Admin need it ticked in"
echo "Admin → Access. Back up ~/Webapp_PNC/home-organizer (database and photos)."
