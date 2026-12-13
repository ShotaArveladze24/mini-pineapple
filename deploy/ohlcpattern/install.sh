#!/usr/bin/env bash
# Installs or updates OHLC Patterns on this Pi, behind Pineapple Hub: our fork of the ohlcpattern library
# (https://github.com/ShotaArveladze24/ohlcpattern, from tempusoneps/ohlcpattern, MIT), whose webapp/ adds Yahoo Finance
# ticker search and price downloads, the pattern chart and watchlist folders.
#
#   bash deploy/ohlcpattern/install.sh    install, or update to the latest library (safe to re-run)
#
# The fork goes in ~/Webapp_PNC/ohlcpattern (next to the hub, where the hub looks for it), with a Python venv (pandas, yfinance)
# in ~/Webapp_PNC/ohlcpattern/.venv. webapp/serve.py listens on 127.0.0.1:8006 only, so people reach it through the hub (Telegram
# login and Admin → Access). Watchlists: ~/Webapp_PNC/ohlcpattern/data/webapp.db. No sudo: it runs as the user service
# "ohlcpattern". An older install from the original repository is switched to the fork. Docs: docs/OHLCPATTERN.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
OP_DIR="${OP_DIR:-$(dirname "$HUB_DIR")/ohlcpattern}"
OP_REPO="${OP_REPO:-https://github.com/ShotaArveladze24/ohlcpattern.git}"
OP_BRANCH="${OP_BRANCH:-master}"
PORT=8006

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null || die "git is not installed."
command -v python3 >/dev/null || die "python3 is not installed."

if [ -d "$OP_DIR/.git" ]; then
  say "Updating OHLC Patterns in $OP_DIR (from $OP_REPO)"
  git -C "$OP_DIR" remote set-url origin "$OP_REPO"   # an install from the original repository moves to the fork
  git -C "$OP_DIR" fetch --quiet --depth 1 origin "$OP_BRANCH"
  git -C "$OP_DIR" reset --quiet --hard FETCH_HEAD    # tracked files only: .env, .venv and data/ stay
else
  say "Downloading OHLC Patterns into $OP_DIR (about 15 MB)"
  git clone --depth 1 --branch "$OP_BRANCH" "$OP_REPO" "$OP_DIR"
fi
[ -f "$OP_DIR/webapp/serve.py" ] || die "The download has no webapp/serve.py: is $OP_REPO the fork with the web app?"

say "Python environment with pandas and yfinance ($OP_DIR/.venv)"
# --system-site-packages: a pandas the system already has is used as it is; otherwise pip gets a ready-made wheel
[ -x "$OP_DIR/.venv/bin/python" ] || python3 -m venv --system-site-packages "$OP_DIR/.venv"
"$OP_DIR/.venv/bin/python" -m pip install --quiet --disable-pip-version-check --prefer-binary \
  -r "$OP_DIR/webapp/requirements.txt"
"$OP_DIR/.venv/bin/python" -c "import sys; sys.path[:0] = ['$OP_DIR/src', '$OP_DIR/webapp']; import ohlcpattern, yfinance, analysis, market, store" \
  || die "The web app does not import with this Python."

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__DIR__|$OP_DIR|g" "$HERE/ohlcpattern.service" > "$UNITS/ohlcpattern.service"
systemctl --user daemon-reload
systemctl --user enable ohlcpattern.service >/dev/null
systemctl --user restart ohlcpattern.service

say "Checking it answers"
code=000
for _ in $(seq 1 30); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/" || true)
  [ "$code" = 200 ] || [ "$code" = 403 ] && break   # 403: already behind the hub (HUB_SECRET set)
  sleep 1
done
[ "$code" = 200 ] || [ "$code" = 403 ] \
  || die "OHLC Patterns does not answer on 127.0.0.1:$PORT: journalctl --user -u ohlcpattern -n 30"
echo "OHLC Patterns answers on 127.0.0.1:$PORT."

if systemctl --user is-active --quiet pineapple-hub 2>/dev/null; then
  say "Restarting Pineapple Hub so it adds the 🕯 OHLC Patterns button"
  systemctl --user restart pineapple-hub
fi
cat <<MSG

Done. OHLC Patterns is in the 📚 Knowledge folder of the hub's apps page, for the Admin. To let other people use it,
tick them in Admin → Access. Update later with the same command: bash deploy/ohlcpattern/install.sh
MSG
