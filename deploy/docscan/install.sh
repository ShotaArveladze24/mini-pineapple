#!/usr/bin/env bash
# Installs or updates 📄 DocScan on this Pi, behind Pineapple Hub: take photos of documents, and the Pi crops,
# straightens, resizes and compresses them into a PDF named after the time it was made, with tags, notes and position.
#
#   bash deploy/docscan/install.sh    install, or update after a git pull (safe to re-run)
#
# The code is docscan/ in this repository. Its data goes in ~/Webapp_PNC/docscan (next to the hub, where the hub looks for it):
# ~/Webapp_PNC/docscan/data/files/<person>/*.pdf, the list in ~/Webapp_PNC/docscan/data/docscan.db, and a Python venv in ~/Webapp_PNC/docscan/.venv
# (Pillow, OpenCV for finding the sheet, pypdf). It listens on 127.0.0.1:8010 only, so people reach it through the hub
# (Telegram login and Admin → Access); each person sees only their own documents. No sudo: it runs as the user
# service "docscan". Docs: docs/DOCSCAN.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
CODE="$HUB_DIR/docscan"
DS_DIR="${DS_DIR:-$(dirname "$HUB_DIR")/docscan}"
PORT=8010

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v python3 >/dev/null || die "python3 is not installed."
[ -f "$CODE/app.py" ] || die "$CODE/app.py is missing: run git pull in $HUB_DIR first."
mkdir -p "$DS_DIR/data"
touch "$DS_DIR/.env"
chmod 600 "$DS_DIR/.env"

say "Python environment ($DS_DIR/.venv)"
[ -x "$DS_DIR/.venv/bin/python" ] || python3 -m venv "$DS_DIR/.venv"
PIP=("$DS_DIR/.venv/bin/python" -m pip install --quiet --disable-pip-version-check --prefer-binary)
"${PIP[@]}" "fastapi>=0.115" "uvicorn>=0.30" "python-multipart>=0.0.9" "pillow>=10.0" "pypdf>=4.0"
# Optional: without OpenCV the sheet is not cropped automatically; without pillow-heif iPhone HEIC files are refused
"${PIP[@]}" "opencv-python-headless>=4.8" || echo "OpenCV could not be installed: automatic cropping will be off."
"${PIP[@]}" "pillow-heif>=0.16" || echo "pillow-heif could not be installed: HEIC photos will not be accepted."
"$DS_DIR/.venv/bin/python" -c "import sys; sys.path.insert(0, '$CODE'); import app, scan; \
print('Automatic cropping:', 'on' if scan.has_opencv() else 'OFF')" || die "DocScan does not import with this Python."

if ! grep -q '^HUB_SECRET=.' "$DS_DIR/.env"; then
  if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
    say "Letting Pineapple Hub register the app (it writes the shared secret into $DS_DIR/.env)"
    systemctl --user restart pineapple-hub
    for _ in $(seq 1 30); do grep -q '^HUB_SECRET=.' "$DS_DIR/.env" && break; sleep 1; done
  fi
  grep -q '^HUB_SECRET=.' "$DS_DIR/.env" || die "The hub did not register DocScan. Is mini-pineapple up to date \
(git pull), is the hub running, and was the DocScan button deleted in Admin → Apps? See docs/DOCSCAN.md."
fi

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__DIR__|$DS_DIR|g" -e "s|__CODE__|$CODE|g" "$HERE/docscan.service" > "$UNITS/docscan.service"
systemctl --user daemon-reload
systemctl --user enable docscan.service >/dev/null
systemctl --user restart docscan.service

say "Checking it answers"
code=000
for _ in $(seq 1 30); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/" || true)
  [ "$code" = 403 ] && break
  sleep 1
done
[ "$code" = 403 ] || die "DocScan answered $code without the hub secret (expected 403): \
journalctl _SYSTEMD_USER_UNIT=docscan.service -n 30"
secret=$(grep '^HUB_SECRET=' "$DS_DIR/.env" | head -1 | cut -d= -f2-)
code=$(curl -s -o /dev/null -w '%{http_code}' -H "X-Hub-Secret: $secret" -H "X-Hub-User: 0" \
  "http://127.0.0.1:$PORT/api/info" || true)
unset secret
[ "$code" = 200 ] || die "DocScan answered $code to the hub: journalctl _SYSTEMD_USER_UNIT=docscan.service -n 30"
ss -ltn "sport = :$PORT" | grep -q "127.0.0.1:$PORT" || die "DocScan is open on the network instead of only on this Pi."
echo "DocScan answers on 127.0.0.1:$PORT, only through the hub."

say "Restarting Pineapple Hub so it shows the 📄 DocScan button"
systemctl --user restart pineapple-hub
cat <<MSG

Done. 📄 DocScan is on the hub's apps page (main page), for the Admin. To let other people use it, tick them in
Admin → Access: each person sees only their own documents. PDFs are kept in $DS_DIR/data/files.
Update later: cd $HUB_DIR && git pull && bash deploy/docscan/install.sh
MSG
