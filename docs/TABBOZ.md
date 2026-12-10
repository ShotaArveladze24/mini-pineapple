# Tabboz Simulator behind Pineapple Hub

[Tabboz Simulator](https://github.com/andreax79/tabboz) (GPL-3.0, by Andrea Bonomi and others; web port by
andreax79) runs in the browser as a WebAssembly build inside a Windows 98-style desktop. The repository ships
the build ready (`index.html`, `zarrosim.js`, `zarrosim.wasm`, `resources/`), so nothing is compiled on the Pi.

```
Hub 127.0.0.1:8100 ──▶ tabboz user service: deploy/tabboz/serve.py on 127.0.0.1:8005 ──▶ ~/tabboz (git clone)
```

- `serve.py` (standard library only) serves just the game's files: never `.git`, `.env` (where the hub writes
  its link key) or the Windows build, and no directory listings. It listens on `127.0.0.1` only, so people
  reach the game only through the hub (Telegram login and Admin → Access).
- The hub shows it on the apps page as **🛵 Tabboz Simulator** and adds its floating **🍍 Hub** button in the
  bottom-left corner, back to the apps page.
- Save games live in the browser (local storage), per person and device; nothing is stored on the Pi.

## Install or update

```bash
cd ~/mini-pineapple && git pull && bash deploy/tabboz/install.sh
```

It clones (or updates) `~/tabboz`, installs and starts the user service `tabboz`, checks that it answers and
restarts the hub, which then adds the app (for the Admin; tick other people in Admin → Access).

## Remove

```bash
systemctl --user disable --now tabboz
rm ~/.config/systemd/user/tabboz.service && systemctl --user daemon-reload
rm -rf ~/tabboz
```

and delete the app in Admin → Apps & bots.
