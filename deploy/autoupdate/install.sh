#!/usr/bin/env bash
# Install the Pineapple auto-update (once, on the Pi, from this repository's folder):
#
#   bash deploy/autoupdate/install.sh
#
# - user timer "pineapple-autoupdate": every 5 minutes, pull what is new on GitHub and restart the apps it changed
#   (deploy/autoupdate/autoupdate.sh; log in ~/Webapp_PNC/autoupdate.log);
# - asks for the sudo password ONCE, to allow exactly one command without a password: restarting Mini Pineapple
#   (/etc/sudoers.d/pineapple-autoupdate), and to keep user services running after logout (linger).
#   Say no (Ctrl-C at the password) and everything else still works: Mini Pineapple then waits for a manual restart.
# Remove: systemctl --user disable --now pineapple-autoupdate.timer; sudo rm /etc/sudoers.d/pineapple-autoupdate
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
UNITS="$HOME/.config/systemd/user"
mkdir -p "$UNITS"
sed "s#__REPO__#$REPO#g" "$REPO/deploy/autoupdate/autoupdate.service" > "$UNITS/pineapple-autoupdate.service"
cp "$REPO/deploy/autoupdate/autoupdate.timer" "$UNITS/pineapple-autoupdate.timer"
systemctl --user daemon-reload
systemctl --user enable --now pineapple-autoupdate.timer >/dev/null
[ "${1:-}" = "--units" ] && exit 0

git -C "$REPO" fetch -q origin || { echo "!! GitHub is not reachable from the Pi"; exit 1; }
echo "==> Auto-update timer on: every 5 minutes (systemctl --user list-timers pineapple-autoupdate.timer)"

SYSTEMCTL="$(command -v systemctl)"
RULE="$(id -un) ALL=(root) NOPASSWD: $SYSTEMCTL restart mini-pineapple"
if [ "$(sudo -n cat /etc/sudoers.d/pineapple-autoupdate 2>/dev/null)" != "$RULE" ]; then
  echo "==> One sudo password, to allow restarting Mini Pineapple without it (only that command):"
  TMP="$(mktemp)"; echo "$RULE" > "$TMP"
  if sudo visudo -cf "$TMP" >/dev/null && sudo install -m 0440 -o root -g root "$TMP" /etc/sudoers.d/pineapple-autoupdate; then
    echo "    allowed: $RULE"
  else
    echo "!! not allowed: Mini Pineapple will need 'sudo systemctl restart mini-pineapple' after its updates"
  fi
  rm -f "$TMP"
  sudo -n loginctl enable-linger "$(id -un)" 2>/dev/null || true
fi

echo "==> First check now"
bash "$REPO/deploy/autoupdate/autoupdate.sh"
echo "Done. What it did: tail ~/Webapp_PNC/autoupdate.log   (nothing new on GitHub = no line)"
