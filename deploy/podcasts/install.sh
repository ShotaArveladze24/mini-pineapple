#!/usr/bin/env bash
# Installs or updates 🎙️ Podcasts behind Pineapple Hub (in the 🧰 Tools folder).
#
#   bash deploy/podcasts/install.sh    (safe to re-run; sources, playlists and audio are kept)
#
# The code is podcasts/ in this repository (Python standard library). Its folder ~/Webapp_PNC/podcast-player (next to
# the hub) holds .env (the hub's shared secret), podcasts.db and library/ (the audio). For YouTube it uses the yt-dlp of
# 🎧 YT Audio, which is updated every week; podcasts work without it.
# Listens on 127.0.0.1:8022 only. No sudo: user service "podcast-player". Docs: docs/PODCASTS.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
CODE="$HUB_DIR/podcasts"
PP_DIR="${PP_DIR:-$(dirname "$HUB_DIR")/podcast-player}"   # next to the hub, where the hub looks for it
PORT=8022

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

[ -x /usr/bin/python3 ] || die "/usr/bin/python3 is missing."
/usr/bin/python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || die "Python 3.11 or newer is needed."
[ -f "$CODE/app.py" ] || die "$CODE/app.py is missing: run git pull in $HUB_DIR first."
command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null || die "ffmpeg is missing: sudo apt install ffmpeg"
[ -x "$(dirname "$HUB_DIR")/yt-audio/venv/bin/yt-dlp" ] \
  || echo "Note: YouTube links need yt-dlp from 🎧 YT Audio: bash deploy/ytaudio/install.sh"
mkdir -p "$PP_DIR"
touch "$PP_DIR/.env"
chmod 600 "$PP_DIR/.env"

if ! grep -q '^HUB_SECRET=.' "$PP_DIR/.env"; then
  if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
    say "Letting Pineapple Hub register the app (it writes the shared secret into $PP_DIR/.env)"
    systemctl --user restart pineapple-hub
    for _ in $(seq 1 30); do grep -q '^HUB_SECRET=.' "$PP_DIR/.env" && break; sleep 1; done
  fi
  grep -q '^HUB_SECRET=.' "$PP_DIR/.env" || die "The hub did not register Podcasts. Is mini-pineapple up to \
date (git pull), is the hub running, and was the app deleted in Admin → Apps? See docs/PODCASTS.md."
fi

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__DIR__|$PP_DIR|g" -e "s|__CODE__|$CODE|g" "$HERE/podcast-player.service" > "$UNITS/podcast-player.service"
systemctl --user daemon-reload
systemctl --user enable podcast-player.service >/dev/null
systemctl --user restart podcast-player.service

say "Checking it answers"
code=000
for _ in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/health" || true)
  [ "$code" = 200 ] && break
  sleep 1
done
[ "$code" = 200 ] || die "Podcasts did not start. Check: journalctl --user -u podcast-player -n 30"
[ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/")" = 403 ] \
  || die "Podcasts answers without the hub's secret."
echo "Podcasts answers on 127.0.0.1:$PORT, only to the hub."
echo
echo "Done. Open the hub, then 🧰 Tools → 🎙️ Podcasts. People other than the Admin need it ticked in"
echo "Admin → Access."
