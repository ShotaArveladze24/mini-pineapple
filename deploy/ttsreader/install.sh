#!/usr/bin/env bash
# Installs or updates 🗣️ TTS Reader behind Pineapple Hub (in the 🧰 Tools folder).
#
#   bash deploy/ttsreader/install.sh    install, or update to the latest version (safe to re-run)
#
# The app is github.com/AndreaBonn/text-to-speech (GPL-3.0), unchanged: documents (PDF, EPUB, DOCX, TXT, MD,
# HTML) or pasted text read aloud, paragraph by paragraph, and saved as MP3. Voices: 7 online (Microsoft Edge,
# free, no key) and 1 offline (Piper "Paola", ~60 MB, downloaded at its first use into ~/piper-voices).
# The Pi downloads it into ~/Webapp_PNC/tts-reader, with its Python packages in venv/ there.
# deploy/ttsreader/serve.py runs it on 127.0.0.1:8017 only, for the hub alone, one reader per person.
# No sudo: user service "tts-reader". Needs ffmpeg (pandoc is optional). Docs: docs/TTSREADER.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
TTS_DIR="${TTS_DIR:-$(dirname "$HUB_DIR")/tts-reader}"   # next to the hub, where the hub looks for it
TTS_REPO="${TTS_REPO:-https://github.com/AndreaBonn/text-to-speech.git}"
PORT=8017

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null || die "git is not installed."
command -v ffmpeg >/dev/null || die "ffmpeg is missing: sudo apt install ffmpeg"
command -v pandoc >/dev/null || echo "Note: pandoc is not installed (optional, better Markdown): sudo apt install pandoc"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || die "Python 3.10 or newer is needed."
python3 -c 'import venv, ensurepip' 2>/dev/null || die "python3-venv is missing: sudo apt install python3-venv"

if [ -d "$TTS_DIR/.git" ]; then
  say "Updating TTS Reader in $TTS_DIR"
  git -C "$TTS_DIR" pull -q --ff-only
else
  say "Downloading TTS Reader into $TTS_DIR"
  git clone -q --depth 1 "$TTS_REPO" "$TTS_DIR"
fi
[ -f "$TTS_DIR/src/app.py" ] && [ -f "$TTS_DIR/requirements.txt" ] || die "The download has no src/app.py."
touch "$TTS_DIR/.env"
chmod 600 "$TTS_DIR/.env"

say "Installing its Python packages in $TTS_DIR/venv (the first time takes a few minutes)"
[ -x "$TTS_DIR/venv/bin/pip" ] || python3 -m venv "$TTS_DIR/venv"
# the app's packages without its test tools (playwright, pytest), plus waitress to serve it
grep -vE '^(playwright|pytest)' "$TTS_DIR/requirements.txt" > "$TTS_DIR/venv/requirements-run.txt"
"$TTS_DIR/venv/bin/pip" install --quiet --disable-pip-version-check --upgrade pip
"$TTS_DIR/venv/bin/pip" install --quiet --disable-pip-version-check -r "$TTS_DIR/venv/requirements-run.txt" waitress
"$TTS_DIR/venv/bin/python" -c 'import flask, edge_tts, piper, fitz, waitress' || die "The Python packages did not install."

if ! grep -q '^HUB_SECRET=.' "$TTS_DIR/.env"; then
  if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
    say "Letting Pineapple Hub register the app (it writes the shared secret into $TTS_DIR/.env)"
    systemctl --user restart pineapple-hub
    for _ in $(seq 1 30); do grep -q '^HUB_SECRET=.' "$TTS_DIR/.env" && break; sleep 1; done
  fi
  grep -q '^HUB_SECRET=.' "$TTS_DIR/.env" || die "The hub did not register TTS Reader. Is mini-pineapple up to \
date (git pull), is the hub running, and was the app deleted in Admin → Apps? See docs/TTSREADER.md."
fi

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__DIR__|$TTS_DIR|g" -e "s|__SERVE__|$HERE/serve.py|g" "$HERE/tts-reader.service" > "$UNITS/tts-reader.service"
systemctl --user daemon-reload
systemctl --user enable tts-reader.service >/dev/null
systemctl --user restart tts-reader.service

say "Checking it answers"
secret="$(grep '^HUB_SECRET=' "$TTS_DIR/.env" | head -1 | cut -d= -f2-)"
code=000
for _ in $(seq 1 30); do
  code=$(curl -s -o /dev/null -w '%{http_code}' -H "X-Hub-Secret: $secret" "http://127.0.0.1:$PORT/" || true)
  [ "$code" = 200 ] && break
  sleep 1
done
[ "$code" = 200 ] || die "TTS Reader did not start. Check: journalctl --user -u tts-reader -n 30"
[ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/")" = 403 ] \
  || die "TTS Reader answers without the hub's secret."
echo "TTS Reader answers on 127.0.0.1:$PORT, only to the hub."

if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
  say "Restarting Pineapple Hub so it shows the 🗣️ TTS Reader button (in 🧰 Tools)"
  systemctl --user restart pineapple-hub
fi
cat <<MSG

Done. Open the hub, then 🧰 Tools → 🗣️ TTS Reader (the Admin sees it straight away). To let other people use it,
tick it in Admin → Access. Update later with the same command: bash deploy/ttsreader/install.sh
MSG
