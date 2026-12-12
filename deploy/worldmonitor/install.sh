#!/usr/bin/env bash
# Installs or updates World Monitor (https://github.com/koala73/worldmonitor) on this Pi, behind Pineapple Hub.
#
#   bash deploy/worldmonitor/install.sh    install, or update to the latest version (safe to re-run)
#
# World Monitor runs as its own Docker stack (app, Redis, relay). Its page is opened on 127.0.0.1:8004 only,
# so people reach it through the hub (Telegram login and Admin → Access), never directly on the network.
# Needs Docker with the compose plugin (this user in the "docker" group) and Node.js 22.19 or newer for the
# data refresh. No sudo: the stack is managed by user services (worldmonitor, worldmonitor-seed.timer).
# Docs: docs/WORLDMONITOR.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
WM_DIR="${WM_DIR:-$(dirname "$HUB_DIR")/worldmonitor}"   # next to the hub, where the hub looks for it
WM_REPO="${WM_REPO:-https://github.com/koala73/worldmonitor.git}"
WM_PORT="127.0.0.1:8004"

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

# ------------------------------------------------------------------ checks
say "Checking Docker and Node.js"
command -v docker >/dev/null || die "Docker is not installed. See docs/WORLDMONITOR.md, step 1."
docker compose version >/dev/null 2>&1 || die "The Docker compose plugin is missing (sudo apt install docker-compose-plugin)."
docker info >/dev/null 2>&1 || die "This user cannot use Docker. Run: sudo usermod -aG docker $USER, then log out and in again."
command -v git >/dev/null || die "git is not installed."
command -v openssl >/dev/null || die "openssl is not installed."
NODE_OK=0
if command -v node >/dev/null; then
  node -e 'const [a,b]=process.versions.node.split(".").map(Number); process.exit(a>22||(a===22&&b>=19)?0:1)' && NODE_OK=1
fi
[ "$NODE_OK" = 1 ] || echo "WARNING: Node.js 22.19 or newer not found: the map works, but the data refresh is skipped."
FREE_GB=$(df -Pk "$(dirname "$WM_DIR")" | awk 'NR==2 {print int($4/1048576)}')
[ "$FREE_GB" -ge 5 ] || die "Only ${FREE_GB} GB free on disk; World Monitor needs about 5 GB."

# ------------------------------------------------------------------ code
if [ -d "$WM_DIR/.git" ]; then
  say "Updating $WM_DIR"
  git -C "$WM_DIR" pull --ff-only
else
  say "Downloading World Monitor into $WM_DIR"
  git clone --depth 1 "$WM_REPO" "$WM_DIR"
fi
cd "$WM_DIR"

# ------------------------------------------------------------------ settings (.env, private)
say "Writing settings"
umask 077
touch .env
chmod 600 .env
set_default() {  # adds KEY=value to .env unless KEY is already set
  grep -qE "^\s*$1=" .env || printf '%s=%s\n' "$1" "$2" >> .env
}
set_value() {  # sets KEY=value in .env, replacing an existing value
  if grep -qE "^\s*$1=" .env; then
    sed -i -E "s|^\s*$1=.*|$1=$2|" .env
  else
    printf '%s=%s\n' "$1" "$2" >> .env
  fi
}
for key in RELAY_SHARED_SECRET REDIS_PASSWORD REDIS_TOKEN WM_SESSION_SECRET WORLDMONITOR_RELAY_KEY; do
  set_default "$key" "$(openssl rand -hex 32)"
done
set_value WM_PORT "$WM_PORT"              # only this Pi: the hub forwards to it
set_default WORLDMONITOR_PUBLIC_HTTPS 1   # people use it over the hub's HTTPS address

# ------------------------------------------------------------------ images and services
say "Downloading the Docker images (the first time this takes a few minutes)"
docker compose pull

say "Installing the user services"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
NODE_DIR="$(dirname "$(command -v node 2>/dev/null || echo /usr/bin/node)")"
for unit in worldmonitor.service worldmonitor-seed.service worldmonitor-seed.timer; do
  sed -e "s|__WM_DIR__|$WM_DIR|g" -e "s|__NODE_DIR__|$NODE_DIR|g" "$HERE/$unit" > "$UNITS/$unit"
done
systemctl --user daemon-reload
systemctl --user enable worldmonitor.service >/dev/null
systemctl --user restart worldmonitor.service

say "Waiting for World Monitor to answer on $WM_PORT"
ok=0
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null "http://$WM_PORT/"; then ok=1; break; fi
  sleep 3
done
[ "$ok" = 1 ] || die "World Monitor did not answer. Check: docker compose -f $WM_DIR/docker-compose.yml logs --tail 50"
docker port worldmonitor | grep -q "^8080/tcp -> 127.0.0.1:8004$" \
  || die "World Monitor is open on the network instead of only on this Pi: $(docker port worldmonitor | tr '\n' ' ')"

# ------------------------------------------------------------------ data refresh
if [ "$NODE_OK" = 1 ]; then
  say "Installing the data refresh tools (npm ci; the first time this takes several minutes)"
  # World Monitor's package-lock.json is written by npm 11 (Node 24); npm 10 (Node 22) rejects it.
  NPM=(npm)
  [ "$(npm --version | cut -d. -f1)" -ge 11 ] || NPM=(npx --yes npm@11)
  nice -n 10 "${NPM[@]}" ci --no-audit --no-fund --loglevel=error
  systemctl --user enable --now worldmonitor-seed.timer >/dev/null
  systemctl --user start --no-block worldmonitor-seed.service
  echo "A data refresh is running in the background (the first one takes 10-30 minutes)."
fi

# ------------------------------------------------------------------ hub
say "Adding the 🌍 World Monitor tile to Pineapple Hub"
if systemctl --user is-active --quiet pineapple-hub; then
  systemctl --user restart pineapple-hub
  echo "Done. Open the hub, then 📚 Knowledge → 🌍 World Monitor. People who log in with Telegram need it ticked in Admin → Access."
else
  echo "Pineapple Hub is not running here; the tile appears at its next start."
fi
