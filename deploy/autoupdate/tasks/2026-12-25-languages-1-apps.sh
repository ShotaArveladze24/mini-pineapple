#!/usr/bin/env bash
# Update the apps kept in their own repositories to the version in English, Italian and Spanish (2026-12-25): PNC
# Organizer, GitHub Trending, Pineapple Diet, OHLC Patterns. Run once by the auto-update; by hand: bash <this file>
# (safe to re-run). A folder with changes made on the Pi, or an app that is not installed, is left alone.
set -uo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
APPS="$(dirname "$REPO")"
failed=0

installed() { systemctl --user cat "$1" >/dev/null 2>&1; }
problem() { echo "NOT UPDATED: $*"; failed=1; }
restart() {
  installed "$1" || return 0
  systemctl --user restart "$1"; sleep 3
  if systemctl --user is-active --quiet "$1"; then echo "restarted $1"
  else echo "NOT RUNNING: $1 (journalctl --user -u $1)"; failed=1; fi
}

update() {  # folder, branch, web service, bot service
  local dir="$APPS/$1" branch="$2" web="$3" bot="$4" before changed
  if [ ! -d "$dir/.git" ] || ! installed "$web"; then echo "$1: not installed here"; return; fi
  [ "$(git -C "$dir" rev-parse --abbrev-ref HEAD)" = "$branch" ] || { problem "$1 is not on branch $branch"; return; }
  git -C "$dir" diff --quiet HEAD || { problem "$1 has files changed by hand (git -C $dir status)"; return; }
  before="$(git -C "$dir" rev-parse HEAD)"
  git -C "$dir" fetch -q origin "$branch" && git -C "$dir" merge -q --ff-only FETCH_HEAD \
    || { problem "$1: git could not bring in the new version"; return; }
  changed="$(git -C "$dir" diff --name-only "$before" HEAD)"
  echo "$1: ${before:0:7} → $(git -C "$dir" rev-parse --short HEAD)"
  local req
  for req in $(grep -E '^requirements(-web)?\.txt$' <<<"$changed"); do
    "$dir/.venv/bin/pip" install --quiet --disable-pip-version-check -r "$dir/$req" || problem "$1: Python packages of $req"
  done
  restart "$web"
  # the bot only if something other than web pages, tests and docs changed
  if grep -vE '(^|/)(web|tests)/|\.md$|^$' <<<"$changed" | grep -q .; then restart "$bot"; fi
}

update pnc-organizer-bot main pnc-organizer-web pnc-organizer-bot
update scan_new_programs_rasp master scan-new-programs-web scan-new-programs-rasp
update pieapple-diet-bot master pieapple-diet-web pieapple-diet-bot
if installed ohlcpattern; then bash "$REPO/deploy/ohlcpattern/install.sh" || problem "ohlcpattern"; fi
exit $failed
