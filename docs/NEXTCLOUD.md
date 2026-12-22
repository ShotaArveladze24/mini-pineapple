# ☁️ Nextcloud

**☁️ Nextcloud**, in the hub's **🧰 Tools** folder, is [Nextcloud](https://github.com/nextcloud) (AGPL-3.0): your own
cloud on the Pi, with files and folders, photos, sharing, and apps such as Calendar, Contacts, Notes, Deck and Talk
(install them from Nextcloud's **Apps** page, as admin). It runs unchanged from the official Docker images.

## Logging in

Nextcloud keeps its own accounts, separate from the hub. The first time, log in with the user **admin** and the
password the installer generated. See it on the Pi with:

```
grep ^NC_ADMIN_PASSWORD= ~/Webapp_PNC/nextcloud/.env
```

To let other people use it, tick ☁️ Nextcloud for them in Admin → Access **and** create a Nextcloud account for each
of them (avatar → **Accounts**, as admin). The Nextcloud logo (top left) goes back to the hub's apps page; there is no
floating 🍍 button, because it would cover Nextcloud's own menu.

Good to know:

- **only the web page works through the hub.** Nextcloud's phone and desktop apps (file sync, automatic photo
  upload), calendar and contacts sync (CalDAV/CardDAV) and WebDAV need to reach Nextcloud directly, without the
  hub's Telegram login, so they cannot connect;
- public share links need the hub login too (only people with hub access can open them);
- uploads go through the hub in 20 MB pieces, so large files work; the limit is the Pi's free disk space. The files
  are on the Pi's disk (SD card or SSD): keep an eye on the space (Nextcloud shows it at the bottom left of Files);
- heavy background jobs run at night (from 01:00 UTC).

## Install and update (on the Pi)

With the auto-update ([AUTOUPDATE.md](AUTOUPDATE.md)) it is installed by itself, once (task
`2026-12-22-install-nextcloud`; the first time it downloads about 1 GB of images). By hand:

```
cd ~/Webapp_PNC/mini-pineapple && git pull && bash deploy/nextcloud/install.sh
```

No sudo needed, but Docker must be installed and the Pi user must be in the docker group (as for World Monitor and
Note_Taker). The script:

- keeps its settings in `~/Webapp_PNC/nextcloud/.env` (private): the Nextcloud major version, the admin user and the
  generated passwords (admin and database), and the addresses Nextcloud accepts: localhost, this Pi's names and IP
  addresses (home network and Tailscale) and the hub's public address (`PUBLIC_URL` in Mini Pineapple's `.env`).
  More addresses: `NC_EXTRA_DOMAINS="name1 name2" bash deploy/nextcloud/install.sh`;
- starts `deploy/nextcloud/compose.yaml`: Nextcloud (open on 127.0.0.1:8018 only), PostgreSQL 17, Redis (cache and
  file locks) and the background jobs container, with memory caps;
- waits for Nextcloud to install itself, then sets it up for the hub: trusted addresses, https links, the logo to
  `/hub`, phone region CH, background jobs by cron, uploads in 20 MB pieces;
- installs the user service `nextcloud` and restarts the hub, which adds ☁️ Nextcloud to 🧰 Tools.

Re-running it updates Nextcloud **within its major version** (e.g. 35.0.4 → 35.0.6) and keeps all files. A new major
version (36, …) must be reached **one step at a time**: set `NC_VERSION=36` in `~/Webapp_PNC/nextcloud/.env`, run the
script, check it works, and only then the next one. The auto-update does not do this by itself: a change in
`deploy/nextcloud/` is logged as **TO DO BY HAND**.

| What | Where |
|---|---|
| Your files | `~/Webapp_PNC/nextcloud/nextcloud/data/<user>/files` |
| Nextcloud's program, settings (`config/config.php`) and apps | `~/Webapp_PNC/nextcloud/nextcloud` |
| Database | `~/Webapp_PNC/nextcloud/db` |
| Settings and passwords | `~/Webapp_PNC/nextcloud/.env` |
| Logs | `docker logs --tail 50 nextcloud` (and Nextcloud's Administration → Logging) |
| Nextcloud's command line | `docker exec -u www-data nextcloud php occ <command>` |

The folders belong to the containers' users (Nextcloud's `www-data`, PostgreSQL's `postgres`): read them through
Nextcloud, or with `sudo`. Backup: stop it (`systemctl --user stop nextcloud`), copy `~/Webapp_PNC/nextcloud` with
`sudo cp -a`, start it again.
