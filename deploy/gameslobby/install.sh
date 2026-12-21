#!/usr/bin/env bash
# Installs or updates 🎲 GamesLobby behind Pineapple Hub (in the 📁 Other folder).
#
#   bash deploy/gameslobby/install.sh    install, or update to the latest version (safe to re-run)
#
# GamesLobby (github.com/zDarius21/GamesLobby, MIT) is a phone app (Expo / React Native): Sudoku, chess, Italian and
# French card games, solitaires and daily puzzles, against the computer. The Pi builds its web version:
# - downloads it into ~/Webapp_PNC/gameslobby/app and installs its packages (npm, without running their scripts),
#   plus Expo's web packages; downloads the Piacentine cards (not in the repository);
# - adds deploy/gameslobby/web/ (its Metro config with a web stand-in for push notifications);
# - builds the web pages into ~/Webapp_PNC/gameslobby/site (the old site stays until the new one is ready).
# deploy/gameslobby/serve.py serves them on 127.0.0.1:8016 only, to the hub alone. No sudo: user service
# "gameslobby". Needs Node.js 20 or newer. The first build takes a few minutes. Docs: docs/GAMESLOBBY.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
GL_DIR="${GL_DIR:-$(dirname "$HUB_DIR")/gameslobby}"   # next to the hub, where the hub looks for it
GL_REPO="${GL_REPO:-https://github.com/zDarius21/GamesLobby.git}"
APP="$GL_DIR/app"
PORT=8016

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null || die "git is not installed."
[ -x /usr/bin/python3 ] || die "/usr/bin/python3 is missing."
command -v node >/dev/null && command -v npm >/dev/null || die "Node.js is missing: sudo apt install nodejs npm"
node_major=$(node -p 'process.versions.node.split(".")[0]')
[ "$node_major" -ge 20 ] || die "Node.js $node_major is too old for GamesLobby (20 or newer is needed)."

mkdir -p "$GL_DIR"
touch "$GL_DIR/.env"
chmod 600 "$GL_DIR/.env"

if [ -d "$APP/.git" ]; then
  say "Updating GamesLobby in $APP"
  git -C "$APP" reset -q --hard   # drops only what the last build added to its files (it is added again below)
  git -C "$APP" pull -q --ff-only
else
  say "Downloading GamesLobby into $APP"
  git clone -q --depth 1 "$GL_REPO" "$APP"
fi
[ -f "$APP/package.json" ] && [ -f "$APP/app.json" ] || die "The download has no package.json."

cd "$APP"
say "Installing its packages (npm, a few minutes the first time)"
npm ci --ignore-scripts --no-audit --no-fund --loglevel=error
# Expo's web packages, at the versions this Expo release expects
web_pkgs=$(node -e "const b=require('expo/bundledNativeModules.json');
  console.log(['react-native-web','react-dom','@expo/metro-runtime'].map(k=>k+'@'+b[k]).join(' '))")
npm install --no-save --ignore-scripts --no-audit --no-fund --loglevel=error $web_pkgs

say "Downloading the Piacentine cards"
node scripts/fetch-piacentine.mjs | tail -1
[ "$(ls assets/cards/piacentine/*.webp 2>/dev/null | wc -l)" -ge 40 ] || die "The Piacentine cards did not download."

say "Building the web version"
mkdir -p pineapple-web
cp "$HERE/web/expo-notifications.js" pineapple-web/
cp "$HERE/web/metro.config.js" metro.config.js
rm -rf dist-web
EXPO_OFFLINE=1 CI=1 npx expo export --platform web --output-dir dist-web >"$GL_DIR/build.log" 2>&1 \
  || { tail -20 "$GL_DIR/build.log"; die "The web build failed (whole log: $GL_DIR/build.log)."; }
[ -f dist-web/index.html ] || die "The web build made no index.html (log: $GL_DIR/build.log)."
rm -rf "$GL_DIR/site.old"
[ -d "$GL_DIR/site" ] && mv "$GL_DIR/site" "$GL_DIR/site.old"
mv dist-web "$GL_DIR/site"
rm -rf "$GL_DIR/site.old"
echo "Built: $(du -sh "$GL_DIR/site" | cut -f1)"
if [ "${GL_KEEP_MODULES:-0}" != 1 ]; then
  rm -rf node_modules   # ~0.9 GB, only needed to build: the next update installs them again (from npm's cache)
fi
cd "$HUB_DIR"

if ! grep -q '^HUB_SECRET=.' "$GL_DIR/.env"; then
  if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
    say "Letting Pineapple Hub register the app (it writes the shared secret into $GL_DIR/.env)"
    systemctl --user restart pineapple-hub
    for _ in $(seq 1 30); do grep -q '^HUB_SECRET=.' "$GL_DIR/.env" && break; sleep 1; done
  fi
  grep -q '^HUB_SECRET=.' "$GL_DIR/.env" || die "The hub did not register GamesLobby. Is mini-pineapple up to \
date (git pull), is the hub running, and was the app deleted in Admin → Apps? See docs/GAMESLOBBY.md."
fi

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__DIR__|$GL_DIR|g" -e "s|__SERVE__|$HERE/serve.py|g" "$HERE/gameslobby.service" > "$UNITS/gameslobby.service"
systemctl --user daemon-reload
systemctl --user enable gameslobby.service >/dev/null
systemctl --user restart gameslobby.service

say "Checking it answers"
secret="$(grep '^HUB_SECRET=' "$GL_DIR/.env" | head -1 | cut -d= -f2-)"
code=000
for _ in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w '%{http_code}' -H "X-Hub-Secret: $secret" "http://127.0.0.1:$PORT/" || true)
  [ "$code" = 200 ] && break
  sleep 1
done
[ "$code" = 200 ] || die "GamesLobby did not start. Check: journalctl --user -u gameslobby -n 30"
[ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/")" = 403 ] \
  || die "GamesLobby answers without the hub's secret."
echo "GamesLobby answers on 127.0.0.1:$PORT, only to the hub."

if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
  say "Restarting Pineapple Hub so it shows the 🎲 GamesLobby button (in 📁 Other)"
  systemctl --user restart pineapple-hub
fi
cat <<MSG

Done. Open the hub, then 📁 Other → 🎲 GamesLobby (the Admin sees it straight away). To let other people play,
tick it in Admin → Access. Update later with the same command: bash deploy/gameslobby/install.sh
MSG
