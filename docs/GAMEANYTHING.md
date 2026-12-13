# Game-Anything behind Pineapple Hub

[Game-Anything](https://github.com/HKUDS/Game-Anything) (HKUDS, MIT licence) is mainly a toolkit that lets AI
coding assistants make learning games. It also ships 16 ready-made browser games (sorting algorithms, music
theory, courtroom evidence, ecology, orbits…). The hub opens those games as the app **🎮 Game-Anything**.

```
hub 127.0.0.1:8100 ──▶ serve.py 127.0.0.1:8005 ──▶ ~/Webapp_PNC/game-anything/games/<game>/game/
```

- `deploy/gameanything/install.sh` downloads only what the games need (a sparse, shallow clone of about 90 MB: each
  game's `game/` folder, its `ga.json`, one cover picture and the licence texts) into `~/Webapp_PNC/game-anything`, next to
  the hub. No Node.js and no build.
- `deploy/gameanything/serve.py` (Python standard library) runs as the user service `game-anything` on
  `127.0.0.1:8005`. It serves:
  - `/` a page listing the games, with their cover, English description and length;
  - `/play/<game>` the game, in a frame under a slim top bar with **🍍 Hub** (back to the apps page) and
    **← Games**; a game page opened on its own is sent there, so the Hub link is always on screen and never
    covers the game's own buttons;
  - `/<game>/…` the files of that game's `game/` folder (what the frame loads);
  - `/cover/<game>`, `/LICENSE` and `/NOTICES`.

  Nothing else: no `.git`, no `.env` (where the hub writes `HUB_SECRET`), no hidden files, no folder listings,
  no path outside a game's folder.
- The hub's floating button is off for this app (the games fill the screen, and a corner button would hide
  their controls); the top bar above does that job.
- Progress and settings are kept in each player's browser (localStorage), not on the Pi.
- Games open in English (`?lang=en`); each game's own language button switches to Chinese.

## Install or update

```bash
cd ~/Webapp_PNC/mini-pineapple && git pull && bash deploy/gameanything/install.sh
```

It restarts the hub, which adds Game-Anything inside the **📁 Other** folder of the apps page (for the Admin). Give other people access in
Admin → Access.

## Remove

```bash
systemctl --user disable --now game-anything
rm ~/.config/systemd/user/game-anything.service && systemctl --user daemon-reload
rm -rf ~/Webapp_PNC/game-anything
```

and delete the app in Admin → Apps & bots.
