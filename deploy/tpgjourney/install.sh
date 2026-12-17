#!/usr/bin/env bash
# Installs or updates 🚌 TPG Journey behind Pineapple Hub (in the 🧰 Tools folder).
#
#   bash deploy/tpgjourney/install.sh    (safe to re-run)
#
# The code is tpgjourney/ in this repository (Python standard library only, no venv). It shows live TPG (Geneva)
# departures for each person's saved journeys and the best connection, from transport.opendata.ch (free, no key).
# Its folder ~/Webapp_PNC/tpg-journey (next to the hub) holds .env (the hub's shared secret) and tpgjourney.db.
# Listens on 127.0.0.1:8015 only. No sudo: user service "tpg-journey". Docs: docs/TPGJOURNEY.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
CODE="$HUB_DIR/tpgjourney"
TH_DIR="${TJ_DIR:-$(dirname "$HUB_DIR")/tpg-journey}"   # next to the hub, where the hub looks for it
PORT=8015

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

[ -x /usr/bin/python3 ] || die "/usr/bin/python3 is missing."
[ -f "$CODE/app.py" ] || die "$CODE/app.py is missing: run git pull in $HUB_DIR first."
mkdir -p "$TH_DIR"
touch "$TH_DIR/.env"
chmod 600 "$TH_DIR/.env"

if ! grep -q '^HUB_SECRET=.' "$TH_DIR/.env"; then
  if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
    say "Letting Pineapple Hub register the app (it writes the shared secret into $TH_DIR/.env)"
    systemctl --user restart pineapple-hub
    for _ in $(seq 1 30); do grep -q '^HUB_SECRET=.' "$TH_DIR/.env" && break; sleep 1; done
  fi
  grep -q '^HUB_SECRET=.' "$TH_DIR/.env" || die "The hub did not register TPG Journey. Is mini-pineapple up to \
date (git pull), is the hub running, and was the app deleted in Admin → Apps? See docs/TPGJOURNEY.md."
fi

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__DIR__|$TH_DIR|g" -e "s|__CODE__|$CODE|g" "$HERE/tpg-journey.service" \
  > "$UNITS/tpg-journey.service"
systemctl --user daemon-reload
systemctl --user enable tpg-journey.service >/dev/null
systemctl --user restart tpg-journey.service

say "Checking it answers"
code=000
for _ in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/health" || true)
  [ "$code" = 200 ] && break
  sleep 1
done
[ "$code" = 200 ] || die "TPG Journey did not start. Check: systemctl --user status tpg-journey"
[ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/")" = 403 ] \
  || die "TPG Journey answers without the hub's secret."
ss -ltn | grep -q "127.0.0.1:$PORT " || die "TPG Journey is not limited to 127.0.0.1:$PORT."
echo "TPG Journey answers on 127.0.0.1:$PORT, only to the hub."
echo
echo "Done. Open the hub, then 🧰 Tools → 🚌 TPG Journey. People other than the Admin need it ticked in"
echo "Admin → Access."
