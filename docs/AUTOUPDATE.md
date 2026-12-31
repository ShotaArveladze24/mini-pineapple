# 🔄 Auto-update (GitHub → Raspberry Pi)

Changes pushed to this repository on GitHub reach the Pi by themselves within about 5 minutes: you can ask Claude
for a change from your phone, and it is installed on the Pi without using your PC.

## Install (once, on the Pi)

```
cd ~/Webapp_PNC/mini-pineapple && git pull && bash deploy/autoupdate/install.sh
```

It asks for the sudo password **once**, to allow a single command without a password: restarting Mini Pineapple
(`/etc/sudoers.d/pineapple-autoupdate`, nothing else). Without it everything else still works, and Mini Pineapple
waits for `sudo systemctl restart mini-pineapple` after its updates.

## What it does

The user timer `pineapple-autoupdate` runs `deploy/autoupdate/autoupdate.sh` every 5 minutes (and 2 minutes after
a restart). When GitHub has new commits it pulls them and restarts **only the apps whose files changed**:

| Changed | Done |
|---|---|
| `hub/` | restart `pineapple-hub` |
| `app/` | restart `mini-pineapple` (system service, through the sudo rule) |
| `requirements.txt` | update the packages of `.venv`, restart the hub and Mini Pineapple |
| `tpgjourney/`, `docscan/`, `tgtghistory/`, `ytaudio/`, `homeorg/`, `offerscout/`, `fundscout/`, `podcasts/` | restart that app (`tpg-journey`, `docscan`, `tgtg-history`, `yt-audio`, `home-organizer`, `offer-scout`, `funding-scout`, `podcast-player`) |
| `deploy/<one of those seven>/` or their `requirements.txt`, `deploy/ttsreader/`, `deploy/gameslobby/` | run that app's `install.sh` again (it restarts it) |
| `deploy/filewatcher/` | install the [File Watcher](FILEWATCHER.md) again |
| other setups (Mini Pineapple's own install, Docker apps, …) | not done: the log says **TO DO BY HAND** |

An app that is not installed on this Pi is left alone. Nothing new on GitHub: nothing happens, nothing is logged.

It never overwrites work done on the Pi: with files changed by hand or commits not on GitHub, it stops and logs
**NOT UPDATED** (once) until that is sorted out (`git status` in the repository folder).

**One-time tasks**: a script in `deploy/autoupdate/tasks/` (for example uninstalling an app) runs once on the Pi,
at the next check; `~/Webapp_PNC/.autoupdate-tasks-done` lists those done, and the log says how each went.

Apps kept in other repositories (the wger, OHLC Patterns and tgtg forks, EdgeEver, …) are not updated by it. When one of them
needs a new version, a one-time task does it (for example `2026-12-25-languages-*.sh`).

## Check

```
tail ~/Webapp_PNC/autoupdate.log                       # what it did
systemctl --user list-timers pineapple-autoupdate.timer  # when it runs next
bash ~/Webapp_PNC/mini-pineapple/deploy/autoupdate/autoupdate.sh   # check now
```

Stop it: `systemctl --user disable --now pineapple-autoupdate.timer` (and `sudo rm /etc/sudoers.d/pineapple-autoupdate`).
