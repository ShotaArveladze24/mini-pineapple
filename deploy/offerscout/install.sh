#!/usr/bin/env bash
# Installs or updates 🏷️ Offer Scout behind Pineapple Hub (in the 🧰 Tools folder).
#
#   bash deploy/offerscout/install.sh    (safe to re-run; products, offers and keys are kept)
#
# The code is offerscout/ in this repository. Its folder ~/Webapp_PNC/offer-scout (next to the hub) holds .env
# (hub secret, API keys, Telegram bot), offerscout.db and venv/ (the official `anthropic` SDK).
# Listens on 127.0.0.1:8020 only. No sudo: user service "offer-scout". Docs: docs/OFFERSCOUT.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
CODE="$HUB_DIR/offerscout"
OS_DIR="${OS_DIR:-$(dirname "$HUB_DIR")/offer-scout}"
PORT=8020

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || die "Python 3.11 or newer is needed."
python3 -c 'import venv, ensurepip' 2>/dev/null || die "python3-venv is missing: sudo apt install python3-venv"
python3 -c 'import zoneinfo; zoneinfo.ZoneInfo("Europe/Zurich")' 2>/dev/null || die "Time zones missing: sudo apt install tzdata"
[ -f "$CODE/app.py" ] || die "$CODE/app.py is missing: run git pull in $HUB_DIR first."
mkdir -p "$OS_DIR"
touch "$OS_DIR/.env"
chmod 600 "$OS_DIR/.env"

say "Python packages (the Anthropic SDK)"
[ -x "$OS_DIR/venv/bin/pip" ] || python3 -m venv "$OS_DIR/venv"
"$OS_DIR/venv/bin/pip" install -q --upgrade pip >/dev/null
"$OS_DIR/venv/bin/pip" install -q -r "$HERE/requirements.txt"
"$OS_DIR/venv/bin/python" -c 'import anthropic' || die "The anthropic package did not install."

# The hub's public address, for the link in the Telegram messages
public_url=$(sed -n 's/^PUBLIC_URL=//p' "$HUB_DIR/.env" 2>/dev/null | head -1 | tr -d "'\"" || true)
if [ -n "$public_url" ]; then
  grep -v '^HUB_URL=' "$OS_DIR/.env" > "$OS_DIR/.env.tmp" || true
  echo "HUB_URL=$public_url" >> "$OS_DIR/.env.tmp"
  chmod 600 "$OS_DIR/.env.tmp"
  mv "$OS_DIR/.env.tmp" "$OS_DIR/.env"
fi

if ! grep -q '^HUB_SECRET=.' "$OS_DIR/.env"; then
  if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
    say "Letting Pineapple Hub register the app (it writes the shared secret into $OS_DIR/.env)"
    systemctl --user restart pineapple-hub
    for _ in $(seq 1 30); do grep -q '^HUB_SECRET=.' "$OS_DIR/.env" && break; sleep 1; done
  fi
  grep -q '^HUB_SECRET=.' "$OS_DIR/.env" || die "The hub did not register Offer Scout. Is mini-pineapple up to date \
(git pull), is the hub running, and was the app deleted in Admin → Apps? See docs/OFFERSCOUT.md."
fi

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__DIR__|$OS_DIR|g" -e "s|__CODE__|$CODE|g" "$HERE/offer-scout.service" > "$UNITS/offer-scout.service"
systemctl --user daemon-reload
systemctl --user enable offer-scout.service >/dev/null
systemctl --user restart offer-scout.service

say "Checking it answers"
code=000
for _ in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/health" || true)
  [ "$code" = 200 ] && break
  sleep 1
done
[ "$code" = 200 ] || die "Offer Scout did not start. Check: journalctl --user -u offer-scout -n 30"
[ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/")" = 403 ] \
  || die "Offer Scout answers without the hub's secret."
echo "Offer Scout answers on 127.0.0.1:$PORT, only to the hub."

if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
  say "Restarting Pineapple Hub so it shows the 🏷️ Offer Scout button (in 🧰 Tools)"
  systemctl --user restart pineapple-hub
fi
cat <<'MSG'

Done. Open the hub, then 🧰 Tools → 🏷️ Offer Scout:
- Open the product → 📥 Importa risultati: copy the request for another Claude session, import the .json it makes.
  (Or, in ⚙️ Settings, choose Claude or Gemini with an API key for automatic morning searches.)
  Until a key is there, no search runs.
- Telegram (optional): hub Admin → Apps → Offer Scout → Telegram bot (the hub's own bot works).
- "Lavatrice a carica dall'alto" (max 1000 CHF) is already there.
MSG
