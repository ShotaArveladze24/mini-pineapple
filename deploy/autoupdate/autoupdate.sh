#!/usr/bin/env bash
# Pineapple auto-update. Run by the user timer "pineapple-autoupdate" every 5 minutes: when GitHub has new commits on
# this repository's branch, pull them and restart only the apps whose files changed. Nothing happens when there is
# nothing new. Log: ~/Webapp_PNC/autoupdate.log (the folder next to this repository). Docs: docs/AUTOUPDATE.md
#
#   bash deploy/autoupdate/autoupdate.sh          check now (what the timer does)
#
# It never overwrites work done on the Pi: with local changes or local commits it stops and says so in the log.
set -uo pipefail

main() {  # in a function, so bash reads the whole script before "git merge" may replace it
  local repo log before after changed branch
  repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
  log="${AUTOUPDATE_LOG:-$(dirname "$repo")/autoupdate.log}"
  exec 9>"${XDG_RUNTIME_DIR:-/tmp}/pineapple-autoupdate.lock"
  flock -n 9 || return 0                       # the previous run is still going
  cd "$repo" || return 0
  say() { echo "$(date '+%F %T') $*" >> "$log"; }
  say_once() { tail -n 1 "$log" 2>/dev/null | grep -qF -- "$*" || say "$*"; }  # a waiting problem: logged once

  # one-time tasks (deploy/autoupdate/tasks/*.sh, e.g. uninstalling an app): each runs once on this Pi
  run_tasks() {
    local done_file task id
    done_file="$(dirname "$repo")/.autoupdate-tasks-done"
    touch "$done_file"
    for task in "$repo"/deploy/autoupdate/tasks/*.sh; do
      [ -f "$task" ] || continue
      id="$(basename "$task" .sh)"
      grep -qxF "$id" "$done_file" && continue
      if timeout 1800 bash "$task" >>"$log" 2>&1; then say "task done: $id"
      else say "TASK FAILED: $id (bash $task)"; fi
      echo "$id" >> "$done_file"   # done or failed: not tried again (the log says which)
    done
  }
  run_tasks

  branch="$(git rev-parse --abbrev-ref HEAD)"
  git fetch -q origin "$branch" 2>>"$log" || { say_once "GitHub not reachable: trying again later"; return 0; }
  before="$(git rev-parse HEAD)"; after="$(git rev-parse "origin/$branch")"
  [ "$before" = "$after" ] && return 0
  if ! git merge-base --is-ancestor "$before" "$after"; then
    say_once "NOT UPDATED: the Pi has commits that are not on GitHub (see: git -C $repo status)"; return 0
  fi
  if ! git diff --quiet || ! git diff --cached --quiet; then
    say_once "NOT UPDATED: files changed by hand on the Pi (see: git -C $repo status)"; return 0
  fi
  git merge -q --ff-only "$after" 2>>"$log" || { say "NOT UPDATED: git merge failed"; return 0; }
  changed="$(git diff --name-only "$before" "$after")"
  say "updated ${before:0:7} → ${after:0:7}: $(git log --format=%s -1 "$after")"

  has() { grep -qE "$1" <<<"$changed"; }
  user_unit() { systemctl --user cat "$1" >/dev/null 2>&1; }
  restart() {  # a user service, only if it is installed on this Pi
    user_unit "$1" || return 0
    if systemctl --user restart "$1"; then
      sleep 3; say "restarted $1: $(systemctl --user is-active "$1")"
    else say "RESTART FAILED: $1 (journalctl --user -u $1)"; fi
  }
  reinstall() {  # an app whose setup (service, packages) changed: its own install script, which also restarts it
    local name="$1" unit="$2"
    user_unit "$unit" || return 0
    if timeout 1800 bash "deploy/$name/install.sh" >>"$log" 2>&1; then say "reinstalled $name"
    else say "REINSTALL FAILED: $name (bash deploy/$name/install.sh)"; fi
  }

  # Mini Pineapple and the hub share the Python packages of .venv
  if has '^requirements\.txt$' && [ -x .venv/bin/pip ]; then
    .venv/bin/pip install --quiet --disable-pip-version-check -r requirements.txt >>"$log" 2>&1 \
      && say "Python packages updated" || say "PACKAGES FAILED: .venv/bin/pip install -r requirements.txt"
  fi
  if has '^(hub/|requirements\.txt$)'; then restart pineapple-hub; fi
  if has '^(app/|requirements\.txt$)'; then
    if sudo -n "$(command -v systemctl)" restart mini-pineapple 2>>"$log"; then say "restarted mini-pineapple"
    else say "MINI PINEAPPLE NOT RESTARTED (needs: sudo systemctl restart mini-pineapple)"; fi
  fi

  # the apps with a folder of their own: a new setup reinstalls, new code restarts
  local app unit
  for pair in tpgjourney:tpg-journey docscan:docscan tgtghistory:tgtg-history ytaudio:yt-audio ttsreader:tts-reader gameslobby:gameslobby homeorg:home-organizer offerscout:offer-scout fundscout:funding-scout podcasts:podcast-player filewatcher:pineapple-filewatcher.timer; do
    app="${pair%%:*}"; unit="${pair#*:}"
    if has "^(deploy/$app/|$app/requirements)"; then reinstall "$app" "$unit"
    elif has "^$app/"; then restart "$unit"; fi
  done

  # this updater itself: new timer or service files
  if has '^deploy/autoupdate/autoupdate\.(service|timer)$'; then
    bash deploy/autoupdate/install.sh --units >>"$log" 2>&1 && say "auto-update timer updated"
  fi
  # setups that need a person (sudo, Docker, big downloads): only said in the log
  local manual
  manual="$(grep -E '^deploy/(install\.sh|mini-pineapple\.service|hub-install\.sh|pineapple-hub\.service|(babybuddy|deutschpath|edgeever|nextcloud|ohlcpattern|pomodoro|wger|worldmonitor)/)' <<<"$changed" \
            | sed -E 's#^deploy/([^/]+)/.*#\1#; s#^deploy/##' | sort -u | tr '\n' ' ')"
  [ -n "$manual" ] && say "TO DO BY HAND (setup changed): $manual— see the docs of each"
  run_tasks
  return 0
}

main "$@"
