#!/usr/bin/env bash
# Installs or updates Pomodoro Clock (https://github.com/topinii/pomodoro-clock) on this Pi, behind Pineapple Hub.
#
#   bash deploy/pomodoro/install.sh    install, or update to the latest version (safe to re-run)
#
# A static page (HTML, CSS, one script): nothing to build. serve.py gives its three files on 127.0.0.1:8011 only,
# so people reach it through the hub (Telegram login and Admin → Access). No sudo: user service "pomodoro".
# Docs: docs/POMODORO.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
POMO_DIR="${POMO_DIR:-$(dirname "$HUB_DIR")/pomodoro-clock}"   # next to the hub, where the hub looks for it
POMO_REPO="${POMO_REPO:-https://github.com/topinii/pomodoro-clock.git}"

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null || die "git is not installed."
command -v python3 >/dev/null || die "python3 is not installed."

if [ -d "$POMO_DIR/.git" ]; then
  say "Updating Pomodoro Clock in $POMO_DIR"
  git -C "$POMO_DIR" pull --ff-only --depth 1
else
  say "Downloading Pomodoro Clock into $POMO_DIR"
  git clone --depth 1 "$POMO_REPO" "$POMO_DIR"
fi
for f in index.html styles.css script.js; do
  [ -f "$POMO_DIR/$f" ] || die "The download has no $f."
done

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__POMO_DIR__|$POMO_DIR|g" -e "s|__SERVE__|$HERE/serve.py|g" "$HERE/pomodoro.service" \
  > "$UNITS/pomodoro.service"
systemctl --user daemon-reload
systemctl --user enable pomodoro.service >/dev/null
systemctl --user restart pomodoro.service

say "Checking it answers"
code=000
for _ in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8011/ || true)
  [ "$code" = 200 ] && break
  sleep 1
done
[ "$code" = 200 ] || die "Pomodoro Clock does not answer on 127.0.0.1:8011: journalctl --user -u pomodoro -n 30"
[ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8011/.git/config)" = 404 ] \
  || die "Files outside the app are reachable: check serve.py."
echo "Pomodoro Clock answers on 127.0.0.1:8011 (listening on 127.0.0.1 only)."

if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
  say "Restarting Pineapple Hub so it adds the 🍅 PomodoroClock button (in 🧰 Tools)"
  systemctl --user restart pineapple-hub
fi
cat <<MSG

Done. Open the hub, then 🧰 Tools → 🍅 PomodoroClock (the Admin sees it straight away). To let other people
use it, tick it in Admin → Access. Update later with the same command: bash deploy/pomodoro/install.sh
MSG
