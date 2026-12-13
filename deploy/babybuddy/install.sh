#!/usr/bin/env bash
# Installs or updates Baby Buddy on this Pi, behind Pineapple Hub. Baby Buddy (https://github.com/babybuddy/babybuddy,
# BSD-2-Clause) is a care diary for newborns: feedings, sleep, nappies, tummy time, growth, temperature, medicine,
# with charts that show the baby's rhythm. It runs in Docker (LinuxServer.io's image plus our small "pineapple"
# module: Italian by default, sign-in through the hub) on 127.0.0.1:8009 only.
#
#   bash deploy/babybuddy/install.sh    install, or update to the latest Baby Buddy (safe to re-run)
#
# Files and data: ~/Webapp_PNC/babybuddy (database in ~/Webapp_PNC/babybuddy/config). No sudo: user service "babybuddy".
# Docs: docs/BABYBUDDY.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
BB_DIR="${BB_DIR:-$(dirname "$HUB_DIR")/babybuddy}"
PORT=8009

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v docker >/dev/null || die "Docker is not installed."
docker compose version >/dev/null 2>&1 || die "The Docker compose plugin is missing (sudo apt install docker-compose-plugin)."
docker info >/dev/null 2>&1 || die "This user cannot use Docker. Run: sudo usermod -aG docker $USER, then log out and in again."

say "Copying the Baby Buddy files into $BB_DIR"
mkdir -p "$BB_DIR/config"
rm -rf "$BB_DIR/pineapple"
cp -r "$HERE/pineapple" "$HERE/Dockerfile" "$HERE/docker-compose.yml" "$BB_DIR/"
touch "$BB_DIR/.env"
chmod 600 "$BB_DIR/.env"

if ! grep -q '^HUB_SECRET=.' "$BB_DIR/.env"; then
  say "Letting Pineapple Hub register the app (it writes the shared secret into $BB_DIR/.env)"
  systemctl --user restart pineapple-hub
  for _ in $(seq 1 30); do grep -q '^HUB_SECRET=.' "$BB_DIR/.env" && break; sleep 1; done
  grep -q '^HUB_SECRET=.' "$BB_DIR/.env" || die "The hub did not register Baby Buddy. Is mini-pineapple up to date \
(git pull) and was the Baby Buddy button deleted in Admin → Apps? See docs/BABYBUDDY.md."
fi
grep -q '^PUID=' "$BB_DIR/.env" || printf 'PUID=%s\nPGID=%s\n' "$(id -u)" "$(id -g)" >> "$BB_DIR/.env"

say "Building the image (first time: downloads Baby Buddy, about 600 MB)"
(cd "$BB_DIR" && docker compose build --pull)

say "Installing and starting the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__DIR__|$BB_DIR|g" "$HERE/babybuddy.service" > "$UNITS/babybuddy.service"
systemctl --user daemon-reload
systemctl --user enable babybuddy.service >/dev/null
systemctl --user restart babybuddy.service

say "Waiting for Baby Buddy"
code=000
for _ in $(seq 1 120); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/" || true)
  [ "$code" = 403 ] && break
  sleep 3
done
[ "$code" = 403 ] || die "Baby Buddy does not answer on 127.0.0.1:$PORT. Check: docker logs --tail 50 babybuddy"
secret=$(grep '^HUB_SECRET=' "$BB_DIR/.env" | head -1 | cut -d= -f2-)
# Signed in, it shows the dashboard (or the welcome page while no child is added); never the login page
answer=$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' -H "X-Hub-Secret: $secret" -H "X-Hub-User: 0" \
  -H "X-Hub-Admin: 1" "http://127.0.0.1:$PORT/dashboard/" || true)
unset secret
case "$answer" in
  "200 "*|"302 "*/welcome/) ;;
  *) die "Baby Buddy answered '$answer' to the hub. Check: docker logs --tail 50 babybuddy" ;;
esac
docker port babybuddy 8000 | grep -q "^127.0.0.1:$PORT$" || die "Baby Buddy is open on the network instead of only on this Pi."

say "Disabling the password of Baby Buddy's default admin account (people sign in through the hub)"
docker exec babybuddy sh -c 'cd /app/www/public && SECRET_KEY="$(cat /config/.secretkey)" \
  DJANGO_SETTINGS_MODULE=pineapple.settings s6-setuidgid abc python3 manage.py shell -c "
from django.contrib.auth.models import User
for u in User.objects.filter(username=\"admin\"):
    u.set_unusable_password(); u.save(update_fields=[\"password\"]); print(\"admin password disabled\")
"' 2>/dev/null | grep -v "^$" || true

if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
  say "Restarting Pineapple Hub"
  systemctl --user restart pineapple-hub
fi
cat <<MSG

Done. 👶 Baby Buddy is on the hub's apps page (main page), for the Admin. To let other people use it (the other
parent, grandparents), tick them in Admin → Access: everybody shares the same children and diary.
Update later with the same command: bash deploy/babybuddy/install.sh
MSG
