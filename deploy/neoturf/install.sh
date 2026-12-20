#!/usr/bin/env bash
# Installs or updates ⛳ NeoTurf Scotland behind Pineapple Hub (in the 📁 Other folder).
#
#   bash deploy/neoturf/install.sh    install, or update the patches to their latest version (safe to re-run)
#
# The page is neoturf/ in this repository: it patches your own Neo Turf Masters ROMs in the browser with the IPS
# patches of github.com/dericmiller/NeoTurfScotland (Scotland course). The Pi downloads that repository into
# ~/Webapp_PNC/neoturf-scotland (no licence file: this repository does not copy it). No ROMs are on the Pi.
# serve.py listens on 127.0.0.1:8016 only. No sudo: user service "neoturf". Docs: docs/NEOTURF.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
CODE="$HUB_DIR/neoturf"
NT_DIR="${NT_DIR:-$(dirname "$HUB_DIR")/neoturf-scotland}"   # next to the hub, where the hub looks for it
NT_REPO="${NT_REPO:-https://github.com/dericmiller/NeoTurfScotland.git}"
PORT=8016

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null || die "git is not installed."
[ -x /usr/bin/python3 ] || die "/usr/bin/python3 is missing."
[ -f "$CODE/serve.py" ] || die "$CODE/serve.py is missing: run git pull in $HUB_DIR first."

if [ -d "$NT_DIR/.git" ]; then
  say "Updating the NeoTurfScotland patches in $NT_DIR"
  git -C "$NT_DIR" pull -q --ff-only --depth 1
else
  say "Downloading the NeoTurfScotland patches into $NT_DIR"
  git clone -q --depth 1 "$NT_REPO" "$NT_DIR"
fi
for f in MAME/200-c1.ips MAME/200-c2.ips MAME/200-m1.ips MAME/200-p1.ips MAME/200-v2.ips MAME/200-v4.ips \
         AP/crom0.ips AP/m1rom.ips AP/prom.ips AP/vroma0.ips; do
  [ -f "$NT_DIR/$f" ] || die "The download has no $f."
done

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__DIR__|$NT_DIR|g" -e "s|__CODE__|$CODE|g" "$HERE/neoturf.service" > "$UNITS/neoturf.service"
systemctl --user daemon-reload
systemctl --user enable neoturf.service >/dev/null
systemctl --user restart neoturf.service

say "Checking it answers"
code=000
for _ in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/" || true)
  [ "$code" = 200 ] && break
  sleep 1
done
[ "$code" = 200 ] || die "NeoTurf Scotland does not answer on 127.0.0.1:$PORT: journalctl --user -u neoturf -n 30"
[ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/patches/MAME/200-p1.ips")" = 200 ] \
  || die "The patches are not served: journalctl --user -u neoturf -n 30"
[ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/.git/config")" = 404 ] \
  || die "Files outside the app are reachable: check serve.py."
echo "NeoTurf Scotland answers on 127.0.0.1:$PORT (listening on 127.0.0.1 only)."

if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
  say "Restarting Pineapple Hub so it adds the ⛳ NeoTurf Scotland button (in 📁 Other)"
  systemctl --user restart pineapple-hub
fi
cat <<MSG

Done. Open the hub, then 📁 Other → ⛳ NeoTurf Scotland (the Admin sees it straight away). To let other people
use it, tick it in Admin → Access. Update the patches later with: bash deploy/neoturf/install.sh
MSG
