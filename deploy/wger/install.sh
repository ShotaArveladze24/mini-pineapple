#!/usr/bin/env bash
# Installs or updates the wger fitness coach on this Pi, behind Pineapple Hub: our fork of wger
# (https://github.com/ShotaArveladze24/wger, branch "pineapple", from wger-project/wger, AGPL-3.0) with the coach:
# plan wizard for beginners/intermediates, YouTube videos per exercise, YouTube playlists, Italian.
#
#   bash deploy/wger/install.sh    install, or update to the latest fork (safe to re-run)
#
# The fork goes in ~/Webapp_PNC/wger (next to the hub, where the hub looks for it). It runs in Docker (wger, PostgreSQL, Redis,
# nginx) on 127.0.0.1:8008 only, so people reach it through the hub, which signs them in (Admin → Access). The first
# start downloads ~1,000 exercises and their pictures from wger.de (10-20 minutes). Needs Docker with the compose
# plugin and about 3 GB of free disk. No sudo: the stack is started by the user service "wger".
# Docs: docs/WGER.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
WG_DIR="${WG_DIR:-$(dirname "$HUB_DIR")/wger}"
WG_REPO="${WG_REPO:-https://github.com/ShotaArveladze24/wger.git}"
WG_BRANCH="${WG_BRANCH:-pineapple}"
PORT=8008
STACK="$WG_DIR/extras/pineapple"

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null || die "git is not installed."
command -v docker >/dev/null || die "Docker is not installed."
docker compose version >/dev/null 2>&1 || die "The Docker compose plugin is missing (sudo apt install docker-compose-plugin)."
docker info >/dev/null 2>&1 || die "This user cannot use Docker. Run: sudo usermod -aG docker $USER, then log out and in again."
free_kb=$(df -Pk "$(dirname "$WG_DIR")" | awk 'NR==2 {print $4}')
[ "$free_kb" -gt 3000000 ] || die "Less than 3 GB of free disk space."

if [ -d "$WG_DIR/.git" ]; then
  say "Updating wger in $WG_DIR (from $WG_REPO, branch $WG_BRANCH)"
  git -C "$WG_DIR" fetch --quiet --depth 1 origin "$WG_BRANCH"
  git -C "$WG_DIR" reset --quiet --hard FETCH_HEAD    # tracked files only: .env and prod.env stay
else
  say "Downloading wger into $WG_DIR"
  git clone --quiet --depth 1 --branch "$WG_BRANCH" "$WG_REPO" "$WG_DIR"
fi
[ -f "$STACK/docker-compose.yml" ] || die "The download has no extras/pineapple: is $WG_REPO the fork, branch $WG_BRANCH?"

if [ ! -f "$STACK/prod.env" ]; then
  say "Creating the settings file (extras/pineapple/prod.env) with a new secret key"
  key=$(python3 -c 'import secrets; print(secrets.token_urlsafe(50))')
  sed "s|^SECRET_KEY=.*|SECRET_KEY=$key|" "$STACK/prod.env.example" > "$STACK/prod.env"
  chmod 600 "$STACK/prod.env"
fi

if ! grep -q '^HUB_SECRET=.' "$WG_DIR/.env" 2>/dev/null; then
  say "Letting Pineapple Hub register the app (it writes the shared secret into $WG_DIR/.env)"
  systemctl --user restart pineapple-hub
  for _ in $(seq 1 30); do grep -q '^HUB_SECRET=.' "$WG_DIR/.env" 2>/dev/null && break; sleep 1; done
  grep -q '^HUB_SECRET=.' "$WG_DIR/.env" 2>/dev/null || die "The hub did not register wger. Is mini-pineapple up to \
date (git pull) and was the wger button deleted in Admin → Apps? See docs/WGER.md."
fi
chmod 600 "$WG_DIR/.env"

say "Building the wger image (first time: downloads wger/server, about 1 GB)"
(cd "$STACK" && docker compose build --pull)

say "Installing and starting the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__DIR__|$WG_DIR|g" "$HERE/wger.service" > "$UNITS/wger.service"
systemctl --user daemon-reload
systemctl --user enable wger.service >/dev/null
systemctl --user restart wger.service

say "Waiting for wger (the first start downloads the exercises: 10-20 minutes)"
code=000
for _ in $(seq 1 240); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/robots.txt" || true)
  [ "$code" = 403 ] && break
  sleep 5
done
[ "$code" = 403 ] || die "wger does not answer on 127.0.0.1:$PORT. Check: cd $STACK && docker compose logs --tail 50 web"
# With the hub's secret (read here, never printed) the site must answer
secret=$(grep '^HUB_SECRET=' "$WG_DIR/.env" | head -1 | cut -d= -f2-)
code=$(curl -s -o /dev/null -w '%{http_code}' -H "X-Hub-Secret: $secret" -H "X-Hub-User: 0" -H "X-Hub-Admin: 1" \
  "http://127.0.0.1:$PORT/en/coach/" || true)
unset secret
[ "$code" = 200 ] || die "wger answered $code to the hub. Check: cd $STACK && docker compose logs --tail 50 web"
docker compose -f "$STACK/docker-compose.yml" port nginx 80 | grep -q "^127.0.0.1:$PORT$" \
  || die "wger is open on the network instead of only on this Pi."
echo "wger answers on 127.0.0.1:$PORT (403 without the hub, 200 through it)."

if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
  say "Restarting Pineapple Hub"
  systemctl --user restart pineapple-hub
fi
cat <<MSG

Done. 🏋️ Fitness Coach is on the hub's apps page (main page), for the Admin. To let other people use it, tick them
in Admin → Access. The exercise pictures and the coach videos keep arriving for a few minutes after the first start.
Update later with the same command: bash deploy/wger/install.sh
MSG
