# World Monitor behind Pineapple Hub

[World Monitor](https://github.com/koala73/worldmonitor) is an open-source live world dashboard: a map
with conflicts, earthquakes, fires, weather, shipping, flights, markets and news. The Pi runs it
unchanged, in Docker, and the hub shows it as the **🌍 World Monitor** tile in the **📚 Knowledge** folder.

```
phone ──▶ Hub (login, Admin → Access) ──▶ 127.0.0.1:8004 ──▶ World Monitor stack (Docker)
                                                              app · Redis · relay
           worldmonitor-seed.timer, every 30 min ──▶ scripts/run-seeders.sh ──▶ Redis
```

- World Monitor listens on `127.0.0.1:8004` only, so the only way in is through the hub's login,
  and only for the people ticked for it in **Admin → Access**. Its internal Redis proxy uses
  `127.0.0.1:8079`.
- It has no Telegram bot and no accounts of its own: everyone with access sees the same data.
  Panel layout and settings are kept in each browser.
- The hub adds its floating 🍍 Hub button to World Monitor's pages, to get back to the apps page.
- Licence: GNU AGPL v3. The Pi runs the published code and images without changes.

## Install on the Raspberry Pi 5

Needs: Docker with the compose plugin, Node.js 22.19 or newer (for the data refresh), and about
5 GB of free disk. The Pi already has Docker 29, Compose 5 and Node.js 22.23, and user ciccunitt is
in the `docker` group, so no sudo is needed.

**1. Only on a Pi without Docker** (skip on ours):

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER      # then log out and in again
```

**2. Install** (from a PC: `ssh ciccunitt@192.168.1.111`, then):

```bash
cd ~/Webapp_PNC/mini-pineapple && git pull --ff-only && bash deploy/worldmonitor/install.sh
```

The script:
1. downloads World Monitor into `~/Webapp_PNC/worldmonitor`, next to the hub;
2. writes `~/Webapp_PNC/worldmonitor/.env`, private (600). It holds the stack's random secrets, plus
   `WM_PORT=127.0.0.1:8004` and `WORLDMONITOR_PUBLIC_HTTPS=1`;
3. downloads the Docker images (arm64; a few minutes the first time);
4. installs and starts the user services `worldmonitor` (the Docker stack) and
   `worldmonitor-seed.timer` (data refresh);
5. checks that World Monitor answers and that it is open on this Pi only;
6. runs `npm ci`, then starts the first data refresh in the background (10–30 minutes);
7. restarts the hub, which adds the tile.

You can run the script again at any time: it updates World Monitor and keeps the existing secrets.

**3. Give access.** Open the hub, then 📚 Knowledge. As Admin, you see 🌍 World Monitor straight away.
People who log in with Telegram, you included, see it only once it is ticked for them in
🧰 Tools → Admin → 🔑 Access.

Right after installing, some panels stay empty until the first data refresh ends. Earthquakes,
weather and the other free sources need no key.

## Optional: more data sources

Free API keys unlock more panels: FRED, EIA, NASA FIRMS, Finnhub, ACLED, AISStream and others.
World Monitor's [SELF_HOSTING.md](https://github.com/koala73/worldmonitor/blob/main/SELF_HOSTING.md#-api-keys)
lists them. Add them to `~/Webapp_PNC/worldmonitor/.env`, one `KEY=value` per line, then:

```bash
systemctl --user restart worldmonitor
```

An LLM key (`OPENROUTER_API_KEY`, or `LLM_API_URL`, `LLM_API_KEY` and `LLM_MODEL` for a local model)
enables the AI summaries. That usage is billed by the provider.

## Day to day

| What | Command (on the Pi) |
|---|---|
| Update | `cd ~/Webapp_PNC/mini-pineapple && bash deploy/worldmonitor/install.sh` |
| Status | `systemctl --user status worldmonitor worldmonitor-seed.timer` and `docker ps` |
| App logs | `cd ~/Webapp_PNC/worldmonitor && docker compose logs --tail 50` |
| Last data refresh | `journalctl _SYSTEMD_USER_UNIT=worldmonitor-seed.service -n 40 --no-pager` |
| Refresh data now | `systemctl --user start --no-block worldmonitor-seed.service` |
| Stop / start | `systemctl --user stop worldmonitor` / `systemctl --user start worldmonitor` |

Admin → Apps & bots → World Monitor → Restart restarts the stack from the hub.

**Resources.** The images take about 2 GB of disk, and the running stack about 0.5–1 GB of RAM.
Redis is capped at 256 MB. The data refresh runs at low priority, with at most 10 minutes per source.

**Privacy.** The published images include World Monitor's own visitor statistics. Turning them off
means building the images on the Pi:

1. Add `VITE_ANALYTICS_ENABLED=false` to `~/Webapp_PNC/worldmonitor/.env`.
2. Run `cd ~/Webapp_PNC/worldmonitor && docker compose build && systemctl --user restart worldmonitor`. This takes a long time on a Pi.

The install script downloads the published images again, so repeat step 2 after each update.

## Uninstall

```bash
systemctl --user disable --now worldmonitor-seed.timer worldmonitor
cd ~/Webapp_PNC/worldmonitor && docker compose down -v      # -v deletes the downloaded data
docker image rm ghcr.io/koala73/worldmonitor-selfhosted:main ghcr.io/koala73/worldmonitor-ais-relay:main \
  ghcr.io/koala73/worldmonitor-redis-rest:main redis:7-alpine
rm ~/.config/systemd/user/worldmonitor*.{service,timer} && systemctl --user daemon-reload
rm -rf ~/Webapp_PNC/worldmonitor
```

Then delete the app in Admin → Apps & bots. The hub does not add it back.
