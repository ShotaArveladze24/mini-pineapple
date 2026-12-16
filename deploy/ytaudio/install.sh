#!/usr/bin/env bash
# Installs or updates 🎧 YT Audio behind Pineapple Hub (in the 📁 Tools folder).
#
#   bash deploy/ytaudio/install.sh    (safe to re-run; also updates yt-dlp)
#
# The code is ytaudio/ in this repository (Python standard library). It runs yt-dlp (github.com/yt-dlp/yt-dlp) to
# fetch only the audio of a YouTube video and ffmpeg to make it a small .m4a, then plays it in the browser.
# Its folder ~/Webapp_PNC/yt-audio (next to the hub) holds .env (the hub's shared secret), venv/ (yt-dlp),
# library/ (the audio files) and ytaudio.db. yt-dlp uses Node.js for YouTube's JavaScript checks.
# Listens on 127.0.0.1:8014 only. No sudo: user services "yt-audio" and "yt-audio-update.timer" (weekly yt-dlp
# update). Docs: docs/YTAUDIO.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
CODE="$HUB_DIR/ytaudio"
YA_DIR="${YA_DIR:-$(dirname "$HUB_DIR")/yt-audio}"   # next to the hub, where the hub looks for it
PORT=8014

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

[ -x /usr/bin/python3 ] || die "/usr/bin/python3 is missing."
[ -f "$CODE/app.py" ] || die "$CODE/app.py is missing: run git pull in $HUB_DIR first."
command -v ffmpeg >/dev/null || die "ffmpeg is missing: sudo apt install ffmpeg"
command -v node >/dev/null || die "Node.js is missing (yt-dlp needs it for YouTube): sudo apt install nodejs"
node_major=$(node -p 'process.versions.node.split(".")[0]')
[ "$node_major" -ge 20 ] || die "Node.js $node_major is too old for yt-dlp (20 or newer is needed)."
python3 -c 'import venv, ensurepip' 2>/dev/null || die "python3-venv is missing: sudo apt install python3-venv"

mkdir -p "$YA_DIR"
touch "$YA_DIR/.env"
chmod 600 "$YA_DIR/.env"

say "Installing yt-dlp in $YA_DIR/venv"
[ -x "$YA_DIR/venv/bin/pip" ] || python3 -m venv "$YA_DIR/venv"
"$YA_DIR/venv/bin/pip" install --quiet --upgrade --disable-pip-version-check pip "yt-dlp[default]"
echo "yt-dlp $("$YA_DIR/venv/bin/yt-dlp" --version)"

if ! grep -q '^HUB_SECRET=.' "$YA_DIR/.env"; then
  if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
    say "Letting Pineapple Hub register the app (it writes the shared secret into $YA_DIR/.env)"
    systemctl --user restart pineapple-hub
    for _ in $(seq 1 30); do grep -q '^HUB_SECRET=.' "$YA_DIR/.env" && break; sleep 1; done
  fi
  grep -q '^HUB_SECRET=.' "$YA_DIR/.env" || die "The hub did not register YT Audio. Is mini-pineapple up to \
date (git pull), is the hub running, and was the app deleted in Admin → Apps? See docs/YTAUDIO.md."
fi

say "Installing the user services"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
for unit in yt-audio.service yt-audio-update.service yt-audio-update.timer; do
  sed -e "s|__DIR__|$YA_DIR|g" -e "s|__CODE__|$CODE|g" "$HERE/$unit" > "$UNITS/$unit"
done
systemctl --user daemon-reload
systemctl --user enable yt-audio.service >/dev/null
systemctl --user enable --now yt-audio-update.timer >/dev/null
systemctl --user restart yt-audio.service

say "Checking it answers"
code=000
for _ in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/health" || true)
  [ "$code" = 200 ] && break
  sleep 1
done
[ "$code" = 200 ] || die "YT Audio did not start. Check: systemctl --user status yt-audio"
[ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/")" = 403 ] \
  || die "YT Audio answers without the hub's secret."
ss -ltn | grep -q "127.0.0.1:$PORT " || die "YT Audio is not limited to 127.0.0.1:$PORT."
echo "YT Audio answers on 127.0.0.1:$PORT, only to the hub."
echo
echo "Done. Open the hub, then 📁 Tools → 🎧 YT Audio. People other than the Admin need it ticked in"
echo "Admin → Access."
