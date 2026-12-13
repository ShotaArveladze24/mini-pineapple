#!/usr/bin/env bash
# Installs or updates EdgeEver (https://github.com/tianma-if/edgeever, AGPL-3.0) as 📝 Note_Taker behind
# Pineapple Hub.
#
#   bash deploy/edgeever/install.sh    install, or update to the newest release (safe to re-run; notes are kept)
#
# Runs the project's official Docker image (amd64/arm64), open on 127.0.0.1:8012 only, so people reach it
# through the hub. Notes, pictures and attachments are in ~/Webapp_PNC/edgeever/data. EdgeEver keeps its own login: the
# administrator password is generated once into ~/Webapp_PNC/edgeever/.env (private) and never printed.
# No sudo: user service "edgeever". Docs: docs/NOTETAKER.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
EE_DIR="${EE_DIR:-$(dirname "$HUB_DIR")/edgeever}"   # next to the hub, where the hub looks for it
COMPOSE="$HERE/compose.yaml"
dc() { docker compose -f "$COMPOSE" --project-directory "$EE_DIR" "$@"; }

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v docker >/dev/null || die "Docker is not installed."
docker compose version >/dev/null 2>&1 || die "The Docker compose plugin is missing (sudo apt install docker-compose-plugin)."
docker info >/dev/null 2>&1 || die "This user cannot use Docker. Run: sudo usermod -aG docker $USER, then log out and in again."
[ "$(id -u)" = 1000 ] || say "Note: the container writes ~/Webapp_PNC/edgeever/data as UID 1000; this user is $(id -u)."

mkdir -p "$EE_DIR/data"
cd "$EE_DIR"

# ------------------------------------------------------------------ settings (.env, private)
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
set_default EDGE_EVER_AUTH_USERNAME admin
grep -qE '^\s*EDGE_EVER_AUTH_PASSWORD=.+' .env \
  || set_default EDGE_EVER_AUTH_PASSWORD "$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"

# The newest release (a pinned version, as the project recommends); re-running the script updates it
tag=$(curl -fsSL -m 20 https://api.github.com/repos/tianma-if/edgeever/releases/latest 2>/dev/null \
      | sed -n 's/^ *"tag_name": *"\([^"]*\)".*/\1/p' | head -1 || true)
if [ -n "$tag" ]; then
  set_value EDGE_EVER_VERSION "$tag"
else
  set_default EDGE_EVER_VERSION latest
fi
say "EdgeEver version: $(sed -n 's/^EDGE_EVER_VERSION=//p' .env)"

say "Downloading the image (first time: a few hundred MB)"
dc pull

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__EE_DIR__|$EE_DIR|g" -e "s|__COMPOSE__|$COMPOSE|g" "$HERE/edgeever.service" > "$UNITS/edgeever.service"
systemctl --user daemon-reload
systemctl --user enable edgeever.service >/dev/null
systemctl --user restart edgeever.service

say "Checking it answers"
ok=0
for _ in $(seq 1 90); do
  [ "$(curl -s -o /dev/null -w '%{http_code}' -m 5 http://127.0.0.1:8012/api/health || true)" = 200 ] && { ok=1; break; }
  sleep 2
done
[ "$ok" = 1 ] || die "EdgeEver did not answer. Check: docker logs --tail 50 edgeever"
docker port edgeever | grep -q "^8787/tcp -> 127.0.0.1:8012$" \
  || die "EdgeEver is open on the network instead of only on this Pi: $(docker port edgeever | tr '\n' ' ')"
echo "EdgeEver answers on 127.0.0.1:8012 (only on this Pi)."

if systemctl --user is-active --quiet pineapple-hub; then
  say "Restarting Pineapple Hub so it adds the 📝 Note_Taker button (in 📚 Knowledge)"
  systemctl --user restart pineapple-hub
fi
cat <<MSG

Done. Open the hub, then 📚 Knowledge → 📝 Note_Taker, and log in to EdgeEver with the user
"$(sed -n 's/^EDGE_EVER_AUTH_USERNAME=//p' .env)" and the password you see with:

    grep ^EDGE_EVER_AUTH_PASSWORD= $EE_DIR/.env

Back up the notes by copying $EE_DIR/data. Update later with: bash deploy/edgeever/install.sh
MSG
