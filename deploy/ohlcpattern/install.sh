#!/usr/bin/env bash
# Installs or updates OHLC Patterns on this Pi, behind Pineapple Hub: the ohlcpattern library
# (https://github.com/tempusoneps/ohlcpattern, MIT) with a web page of our own (serve.py) on top.
#
#   bash deploy/ohlcpattern/install.sh    install, or update to the latest library (safe to re-run)
#
# The library goes in ~/ohlcpattern (next to the hub, where the hub looks for it), with a Python venv holding pandas
# in ~/ohlcpattern/.venv. serve.py listens on 127.0.0.1:8006 only, so people reach it through the hub (Telegram login
# and Admin → Access). No sudo: it runs as the user service "ohlcpattern". Docs: docs/OHLCPATTERN.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
HUB_DIR="$(cd "$HERE/../.." && pwd)"
OP_DIR="${OP_DIR:-$(dirname "$HUB_DIR")/ohlcpattern}"
OP_REPO="${OP_REPO:-https://github.com/tempusoneps/ohlcpattern.git}"
PORT=8006

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null || die "git is not installed."
command -v python3 >/dev/null || die "python3 is not installed."

if [ -d "$OP_DIR/.git" ]; then
  say "Updating the library in $OP_DIR"
  git -C "$OP_DIR" pull --ff-only --depth 1
else
  say "Downloading the ohlcpattern library into $OP_DIR (about 15 MB)"
  git clone --depth 1 "$OP_REPO" "$OP_DIR"
fi
[ -f "$OP_DIR/src/ohlcpattern/candlestick.py" ] || die "The download has no src/ohlcpattern/candlestick.py."

say "Python environment with pandas ($OP_DIR/.venv)"
# --system-site-packages: a pandas the system already has is used as it is; otherwise pip gets a ready-made wheel
[ -x "$OP_DIR/.venv/bin/python" ] || python3 -m venv --system-site-packages "$OP_DIR/.venv"
"$OP_DIR/.venv/bin/python" -m pip install --quiet --disable-pip-version-check --prefer-binary "pandas>=1.0"
"$OP_DIR/.venv/bin/python" -c "import sys; sys.path.insert(0, '$OP_DIR/src'); import ohlcpattern" \
  || die "The library does not import with this Python."

say "Installing the user service"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed -e "s|__DIR__|$OP_DIR|g" -e "s|__SERVE__|$HERE/serve.py|g" "$HERE/ohlcpattern.service" > "$UNITS/ohlcpattern.service"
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

Done. OHLC Patterns is in the 📁 OTHER folder of the hub's apps page, for the Admin. To let other people use it,
tick them in Admin → Access. Update later with the same command: bash deploy/ohlcpattern/install.sh
MSG
