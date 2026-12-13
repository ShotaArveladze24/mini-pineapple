#!/usr/bin/env bash
# Installs or updates DeutschPath (https://github.com/sjelodari/DeutschPath, AGPL-3.0: a German learning app with
# a book reader, vocabulary, grammar, AI chat scenarios and writing feedback, using Google Gemini) on this Pi,
# behind Pineapple Hub.
#
#   bash deploy/deutschpath/install.sh    install, or update to the latest DeutschPath (safe to re-run)
#
# It goes in ~/Webapp_PNC/deutschpath, next to the hub. Three user services, no sudo:
#   deutschpath-api  the FastAPI backend         127.0.0.1:8107  (backend/.venv, data in backend/deutschpath.db)
#   deutschpath-web  the Next.js frontend         127.0.0.1:8207  (built here, once per new version: a few minutes)
#   deutschpath      serve.py, the hub's address  127.0.0.1:8007  (🍍 Hub bar, one profile per person, no /shutdown)
# The Gemini API key is set by the Admin in DeutschPath → Settings. Docs: docs/DEUTSCHPATH.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
DP_DIR="${DP_DIR:-$(dirname "$HUB_DIR")/deutschpath}"
DP_REPO="${DP_REPO:-https://github.com/sjelodari/DeutschPath.git}"
PATCH_VERSION=1   # raise when the patches below change, so the frontend is built again

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null || die "git is not installed."
command -v python3 >/dev/null || die "python3 is not installed."
NODE="$(command -v node || true)"
[ -n "$NODE" ] || die "Node.js is not installed (DeutschPath's frontend needs Node.js 20 or newer)."
"$NODE" -e 'process.exit(+process.versions.node.split(".")[0] >= 20 ? 0 : 1)' \
  || die "Node.js $("$NODE" --version) is too old: DeutschPath needs 20 or newer."

if [ -d "$DP_DIR/.git" ]; then
  say "Updating DeutschPath in $DP_DIR"
  git -C "$DP_DIR" checkout -- frontend/src   # drop our patches; they are made again below
  git -C "$DP_DIR" pull --ff-only
else
  say "Downloading DeutschPath into $DP_DIR"
  git clone --depth 1 "$DP_REPO" "$DP_DIR"
fi
[ -f "$DP_DIR/backend/main.py" ] && [ -f "$DP_DIR/frontend/package.json" ] || die "The download is not DeutschPath."

say "Backend: Python environment ($DP_DIR/backend/.venv)"
[ -x "$DP_DIR/backend/.venv/bin/python" ] || python3 -m venv "$DP_DIR/backend/.venv"
"$DP_DIR/backend/.venv/bin/python" -m pip install --quiet --disable-pip-version-check --prefer-binary \
  -r "$DP_DIR/backend/requirements.txt"
if [ ! -f "$DP_DIR/backend/.env" ]; then
  # The Admin pastes the Gemini key in DeutschPath → Settings, which writes it here
  printf 'GEMINI_API_KEY=\nFRONTEND_URL=http://127.0.0.1:8207\n' > "$DP_DIR/backend/.env"
  chmod 600 "$DP_DIR/backend/.env"
fi

say "Frontend: adapting it to the hub"
# - the API is reached through serve.py at /dpapi, and the user ID is a word serve.py replaces with the person's
# - the shutdown guard (it stops the servers whenever a tab closes) and the "Turn off" button are taken out
printf 'NEXT_PUBLIC_API_URL=/dpapi\nNEXT_PUBLIC_USER_ID=__HUBUSER__\n' > "$DP_DIR/frontend/.env.production.local"
python3 - "$DP_DIR/frontend/src/components/layout" <<'PY'
import sys
from pathlib import Path
d = Path(sys.argv[1])
(d / "ShutdownGuard.tsx").write_text('"use client";\n\n// Taken out for Pineapple Hub: the servers are shared and '
                                     'stay on.\nexport function ShutdownGuard() {\n  return null;\n}\n')
nav = d / "TabNav.tsx"
src = nav.read_text(encoding="utf-8")
old = 'title="Turn off DeutschPath"'
if old in src:
    nav.write_text(src.replace(old, old + "\n          hidden", 1), encoding="utf-8")
else:
    print("WARNING: the Turn off button was not found in TabNav.tsx; it stays visible but does nothing.")
PY

COMMIT="$(git -C "$DP_DIR" rev-parse HEAD)"
STAMP="$DP_DIR/frontend/.hub_build"
if [ "$(cat "$STAMP" 2>/dev/null)" != "$COMMIT:$PATCH_VERSION" ] || [ ! -f "$DP_DIR/frontend/.next/BUILD_ID" ]; then
  say "Frontend: installing packages and building (several minutes on the Pi)"
  systemctl --user stop deutschpath-web.service 2>/dev/null || true
  (cd "$DP_DIR/frontend" && npm ci --no-audit --no-fund --loglevel=error \
    && NEXT_TELEMETRY_DISABLED=1 NODE_OPTIONS=--max-old-space-size=3072 "$NODE" node_modules/next/dist/bin/next build) \
    || die "The frontend build failed (see above)."
  echo "$COMMIT:$PATCH_VERSION" > "$STAMP"
else
  say "Frontend: already built for this version"
fi

say "Installing the user services"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
for unit in deutschpath deutschpath-api deutschpath-web; do
  sed -e "s|__DIR__|$DP_DIR|g" -e "s|__SERVE__|$HERE/serve.py|g" -e "s|__PY__|$(command -v python3)|g" \
      -e "s|__NODE__|$NODE|g" "$HERE/$unit.service" > "$UNITS/$unit.service"
done
systemctl --user daemon-reload
systemctl --user enable deutschpath-api.service deutschpath-web.service deutschpath.service >/dev/null
systemctl --user restart deutschpath-api.service deutschpath-web.service deutschpath.service

say "Checking it answers"
ok=""
for _ in $(seq 1 60); do
  web=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:8207/" || true)
  api=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:8107/settings" || true)
  front=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:8007/" || true)
  # / redirects to /dashboard (307); 403 from the front door: already behind the hub (HUB_SECRET set)
  case "$web:$api:$front" in 2??:200:2??|2??:200:3??|2??:200:403|3??:200:2??|3??:200:3??|3??:200:403) ok=1; break;; esac
  sleep 2
done
[ -n "$ok" ] || die "DeutschPath does not answer (frontend $web, backend $api, front door $front):
  journalctl --user -u deutschpath -u deutschpath-api -u deutschpath-web -n 40"
echo "DeutschPath answers on 127.0.0.1:8007."

if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
  say "Restarting Pineapple Hub so it adds the 🇩🇪 DeutschPath button"
  systemctl --user restart pineapple-hub
fi
cat <<MSG

Done. DeutschPath is in the 📚 Knowledge folder of the hub's apps page, for the Admin.
- Paste a Gemini API key (free at https://aistudio.google.com/apikey) in DeutschPath → Settings: only the Admin can.
- To let other people use it, tick them in Admin → Access. Each person has their own words, books and progress.
Update later with the same command: bash deploy/deutschpath/install.sh
MSG
