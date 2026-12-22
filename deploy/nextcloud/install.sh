#!/usr/bin/env bash
# Installs or updates Nextcloud (https://github.com/nextcloud, AGPL-3.0) as ☁️ Nextcloud behind Pineapple Hub.
#
#   bash deploy/nextcloud/install.sh    install, or update within the same major version (safe to re-run; files kept)
#
# Runs the official Docker images (arm64) with deploy/nextcloud/compose.yaml: Nextcloud, PostgreSQL, Redis and the
# background jobs. Open on 127.0.0.1:8018 only, so people reach it through the hub. Files, settings and database are
# in ~/Webapp_PNC/nextcloud. Nextcloud keeps its own login: the admin password is generated once into
# ~/Webapp_PNC/nextcloud/.env (private) and never printed. No sudo (the user must be in the docker group): user
# service "nextcloud". Major upgrades: one at a time, see docs/NEXTCLOUD.md. Docs: docs/NEXTCLOUD.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
NC_DIR="${NC_DIR:-$(dirname "$HUB_DIR")/nextcloud}"   # next to the hub, where the hub looks for it
COMPOSE="$HERE/compose.yaml"
PORT=8018
dc() { docker compose -f "$COMPOSE" --project-directory "$NC_DIR" "$@"; }
occ() { docker exec -u www-data nextcloud php occ "$@"; }

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v docker >/dev/null || die "Docker is not installed."
docker compose version >/dev/null 2>&1 || die "The Docker compose plugin is missing (sudo apt install docker-compose-plugin)."
docker info >/dev/null 2>&1 || die "This user cannot use Docker. Run: sudo usermod -aG docker $USER, then log out and in again."

mkdir -p "$NC_DIR/nextcloud" "$NC_DIR/db"
cd "$NC_DIR"

# ------------------------------------------------------------------ settings (.env, private)
touch .env
chmod 600 .env
set_default() {  # adds KEY=value to .env unless KEY is already set
  grep -qE "^\s*$1=" .env || printf '%s=%s\n' "$1" "$2" >> .env
}
set_value() {  # sets KEY=value in .env, replacing an existing value
  if grep -qE "^\s*$1=" .env; then sed -i -E "s|^\s*$1=.*|$1=$2|" .env; else printf '%s=%s\n' "$1" "$2" >> .env; fi
}
newpass() { python3 -c 'import secrets; print(secrets.token_urlsafe(24))'; }
set_default NC_VERSION 35          # the major version: raise it by one at a time (docs/NEXTCLOUD.md)
set_default NC_ADMIN_USER admin
grep -qE '^\s*NC_ADMIN_PASSWORD=.+' .env || set_value NC_ADMIN_PASSWORD "$(newpass)"
grep -qE '^\s*NC_DB_PASSWORD=.+' .env || set_value NC_DB_PASSWORD "$(newpass)"

# The addresses people use for the hub: its public address (PUBLIC_URL of Mini Pineapple), this Pi's names and IPs
public_host=$(sed -n 's/^PUBLIC_URL=//p' "$HUB_DIR/.env" 2>/dev/null | head -1 | sed -E 's#^[a-z]+://##; s#[/:].*##')
# this Pi's own addresses, without Docker's internal networks (docker0, br-…)
if command -v ip >/dev/null; then
  own_ips=$(ip -o addr show scope global | awk '$2 !~ /^(docker|br-|veth)/ {sub(/\/.*/, "", $4); print $4}' || true)
else
  own_ips=$(hostname -I 2>/dev/null || true)
fi
domains="localhost $(hostname) $(hostname).local ${own_ips} ${public_host} ${NC_EXTRA_DOMAINS:-}"
domains=$(printf '%s\n' $domains | awk 'NF && !seen[$0]++' | tr '\n' ' ' | sed 's/ $//')
set_value NC_DOMAINS "\"$domains\""
say "Nextcloud $(sed -n 's/^NC_VERSION=//p' .env), for: $domains"

say "Downloading the images (first time: about 1 GB)"
dc pull -q

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__NC_DIR__|$NC_DIR|g" -e "s|__COMPOSE__|$COMPOSE|g" "$HERE/nextcloud.service" > "$UNITS/nextcloud.service"
systemctl --user daemon-reload
systemctl --user enable nextcloud.service >/dev/null
systemctl --user restart nextcloud.service

say "Waiting for Nextcloud to be ready (the first time it installs itself: a few minutes)"
ok=0
for _ in $(seq 1 300); do
  if occ status --output=json 2>/dev/null | grep -q '"installed":true' \
     && [ "$(curl -s -o /dev/null -w '%{http_code}' -m 10 http://127.0.0.1:$PORT/status.php || true)" = 200 ]; then
    ok=1; break
  fi
  sleep 3
done
[ "$ok" = 1 ] || die "Nextcloud did not become ready. Check: docker logs --tail 80 nextcloud"
docker port nextcloud | grep -q "^80/tcp -> 127.0.0.1:$PORT$" \
  || die "Nextcloud is open on the network instead of only on this Pi: $(docker port nextcloud | tr '\n' ' ')"

say "Settings for the hub"
i=0
for d in $domains; do occ config:system:set trusted_domains $i --value="$d" >/dev/null; i=$((i + 1)); done
while occ config:system:get trusted_domains $i >/dev/null 2>&1; do   # drop addresses no longer in the list
  occ config:system:delete trusted_domains $i >/dev/null; i=$((i + 1))
done
[ -n "$public_host" ] && occ config:system:set overwrite.cli.url --value="https://$public_host" >/dev/null
occ config:system:set logo_url --value="/hub" >/dev/null                   # the logo goes back to the hub
occ config:system:set default_phone_region --value="CH" >/dev/null
occ config:system:set maintenance_window_start --type=integer --value=1 >/dev/null   # heavy jobs at night (UTC)
occ config:system:set memcache.local --value='\OC\Memcache\APCu' >/dev/null
occ config:app:set files max_chunk_size --value=20971520 >/dev/null     # uploads in 20 MB pieces through the hub
occ background:cron >/dev/null
occ db:add-missing-indices >/dev/null 2>&1 || true
occ maintenance:repair --include-expensive >/dev/null 2>&1 || true
echo "Nextcloud $(occ status --output=json | sed -n 's/.*"versionstring":"\([^"]*\)".*/\1/p') answers on 127.0.0.1:$PORT (only on this Pi)."

if systemctl --user is-active --quiet pineapple-hub; then
  say "Restarting Pineapple Hub so it adds the ☁️ Nextcloud button (in 🧰 Tools)"
  systemctl --user restart pineapple-hub
fi
cat <<MSG

Done. Open the hub, then 🧰 Tools → ☁️ Nextcloud, and log in to Nextcloud with the user
"$(sed -n 's/^NC_ADMIN_USER=//p' .env)" and the password you see with:

    grep ^NC_ADMIN_PASSWORD= $NC_DIR/.env

Create the other people's accounts in Nextcloud (Users, as admin). Update later with: bash deploy/nextcloud/install.sh
MSG
