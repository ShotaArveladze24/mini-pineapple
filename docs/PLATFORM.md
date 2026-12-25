# Pineapple Hub: one address and one login for all the apps

The Pi runs several apps (Mini Pineapple, Pieapple Diet, and more to come). **Pineapple Hub**
(`hub/` in this repo) sits in front of them:

```
phone ──https──▶ Tailscale Funnel ──▶ Hub 127.0.0.1:8100 ──▶ Mini Pineapple 127.0.0.1:8000
                 (443 and 8443)       login, app picker,  ──▶ Pieapple Diet  127.0.0.1:8001
                                      Admin menu          ──▶ PNC Organizer  127.0.0.1:8002
                                                          ──▶ GitHub Trending 127.0.0.1:8003
                                                          ──▶ World Monitor  127.0.0.1:8004 (Docker)
                                                          ──▶ OHLC Patterns  127.0.0.1:8006 (Yahoo Finance, watchlists)
                                                          ──▶ DeutschPath    127.0.0.1:8007 (FastAPI + Next.js)
                                                          ──▶ Fitness Coach  127.0.0.1:8008 (wger in Docker)
                                                          ──▶ Baby Buddy     127.0.0.1:8009 (Docker)
                                                          ──▶ DocScan        127.0.0.1:8010
                                                          ──▶ PomodoroClock  127.0.0.1:8011 (static page)
                                                          ──▶ Note_Taker     127.0.0.1:8012 (EdgeEver in Docker)
                                                          ──▶ TGTG History   127.0.0.1:8013 (reads the tgtg scanner's database)
                                                          ──▶ YT Audio       127.0.0.1:8014 (yt-dlp + ffmpeg, audio library)
                                                          ──▶ TPG Journey    127.0.0.1:8015 (live TPG departures, transport.opendata.ch)
                                                          ──▶ GamesLobby     127.0.0.1:8016 (web build of a phone app: card games, chess, puzzles)
                                                          ──▶ TTS Reader     127.0.0.1:8017 (text-to-speech, Edge and Piper voices)
                                                          ──▶ Nextcloud      127.0.0.1:8018 (Docker: Nextcloud, PostgreSQL, Redis)
                                                          ──▶ Home Organizer 127.0.0.1:8019 (where things are kept: houses, places, photos)
                                                          ──▶ Offer Scout    127.0.0.1:8020 (daily offer search agents)
                                                          ──▶ Funding Scout  127.0.0.1:8021 (calls for funding, UN agencies)
                                                          ──▶ next app       127.0.0.1:8022 …
```

- The hub owns every path under `/hub`. Every other path goes to the app the user is in,
  so each app keeps its own URLs and needs almost no changes.
- **One app at a time per person.** At every login the person chooses the app to use from the
  app list; the 🔀 Apps button inside each app brings them back to choose another. The choice
  is kept on the person, not on the browser, so all their tabs and devices follow it. Different
  people can use different apps at the same time.
- **The apps page is a 3 × 3 grid**: up to 6 apps, then a row of three folders (`/hub/folder/<name>`):
  **🧰 Tools** (PNC Organizer, DocScan, PomodoroClock, YT Audio, TPG Journey, TTS Reader, Nextcloud, Home Organizer, Offer Scout and, for the Admin, the **Admin menu**), **📚 Knowledge** (GitHub Trending,
  World Monitor, OHLC Patterns, DeutschPath, Note_Taker, Funding Scout) and **📁 Other** (Fitness Coach, TGTG History, GamesLobby, and any app beyond the first 6).
  Each app's place is "Where on the apps page" in Admin → Apps & bots. `/hub/other` still leads to Other.
- **No service workers.** All the apps share one address, so a service worker installed by one app (World
  Monitor and EdgeEver ship one, for the whole address) would sit in front of every app's pages and keep copies of
  them. When a browser asks for a service worker script (`Service-Worker: script`), the hub answers with a tiny
  one that clears those caches and removes itself, so the apps work normally online and phones drop workers they
  installed earlier.
- `/hub/open/<app>/<page>` opens a page of a given app (useful in bot messages; Mini
  Pineapple's `PUBLIC_URL` is `https://<pi>/hub/open/mini-pineapple`).

## Login

- **People** log in with their **Telegram ID**. The hub sends a 6-digit code to that ID on
  Telegram. The code is valid for 10 minutes and dies after 5 wrong tries. A new one can be
  asked after a minute. A login lasts 30 days.
- An ID nobody added gets the same answer as everyone else and no message, so the login
  page does not reveal who has access.
- Telegram lets a bot write only to people who pressed **Start** in it. So the bot that
  sends the codes (Admin → Login) should be one everybody already uses. Sending codes does
  not disturb the app that owns the bot.
- **The Admin** logs in with the password `HUB_ADMIN_PASSWORD` from this repo's `.env`. When
  it is not set, `APP_PASSWORD` is used, the password Mini Pineapple had until now.
  Wrong passwords are limited to 5 every 15 minutes per address, and 30 an hour from all
  addresses together. Wrong codes are also limited to 15 an hour per Telegram ID, from any address.
- The hub's pages (login, app list, Admin menu) and its Telegram messages are in **English,
  Italian or Spanish**. They follow the browser's language until the person picks one at the bottom of the apps page.
  The choice is **the person's own, kept in their account, and every app follows it**, on all their devices ("Same as
  the phone" forgets it). One picked on the login page is kept in that browser and becomes the person's when they log
  in, if they have none yet. How apps learn it: "Adding an app", point 4. Texts live in
  `hub/locales/it.json` and `es.json`; check them with `.venv/bin/python -m hub.i18n_check`.

## Security

- **Sessions are kept on the Pi.** The `hub_session` cookie holds only a random id (signed, `HttpOnly`,
  `SameSite=Lax`, `Secure`). A session ends when its person logs out, is removed or switched off, when the Admin
  password changes, or after `HUB_SESSION_DAYS` (30). A copied cookie stops working at the same moment. Admin →
  Login → **Sign out every other device** ends every session but your own.
- **All the apps share the hub's address**, so a script in any app page runs as if it were on the hub. To keep
  that from reaching the hub, the hub uses the request headers that browsers add to say how a page or file was
  asked for (Fetch Metadata):
  - Hub pages (`/hub/...`, Admin menu included) answer only when the browser opens them as a page: not to scripts,
    hidden frames or pictures. So an app page cannot read the Admin menu, send its forms, or switch the person to
    another app in a hidden frame and read that app.
  - The hub's forms are accepted only from the hub's own pages.
  - `/hub/static`, `/hub/icon`, `/hub/healthz` and `/hub/api` (for the apps' bots) stay loadable.
  - Hub pages also send `Cross-Origin-Opener-Policy: same-origin`, so a window an app opens on a hub page cannot
    reach into it.
  - What is left: a malicious app page could still open another app in a new window when the person taps
    something. Only add apps you trust; each app checks the hub's secret and refuses visitors that skip the hub.
- An app's answers cannot set or replace the hub's cookies (`hub_session`, `hub_tid`, `hub_lang`), and cannot
  send `Clear-Site-Data` or `Service-Worker-Allowed`. Service-worker scripts are answered with one that removes
  itself.
- Other headers on hub pages: `X-Frame-Options: DENY`, a `Content-Security-Policy` (no framing, forms only to the
  hub, no plugins), `nosniff`, `no-store`. Every HTTPS answer also sends HSTS.
- `data/hub` (the database with every app's link key, and the signing key) is private to the Pi user (700/600).
- `HUB_COOKIE_SECURE` is `true` by default (the hub is reached over HTTPS). Set it to `false` only to test over
  plain http on another computer. Browsers accept secure cookies on `http://localhost`.
- Tests: `.venv/bin/python hub/tests/test_security.py`.

## Admin menu (`/hub/admin`, in the Tools folder)

- **Access**: one table with every person and every app. Tick or untick the apps each person
  may use, block or unblock them, remove them; give access to one or more new Telegram IDs at
  once (people already listed keep their other apps). It also lists the IDs that an app's own
  `.env` allows but the hub does not know yet, with a button to add them. The web apps follow
  at the person's next click; the bots of Pieapple Diet, PNC Organizer and GitHub Trending
  within a minute (step 5 below). Mini Pineapple's bot also keeps its own approvals.
- **Users**: add a person by Telegram ID. Their name comes from Telegram if left empty. An
  optional welcome message also proves the ID is right, or explains that they must press
  Start first.
  - Access: give **All apps** (including apps added later) or tick individual apps.
  - Bulk actions apply to the ticked people, or to everyone when nobody is ticked: give
    all apps, block, unblock.
  - Changes apply at the person's next click.
- **Apps & bots**: shows each app's status: running, and "hub only" when the app refuses
  visitors that skip the hub.
  - **Name, emoji and picture**: in each app's Settings. A picture (PNG, JPEG, WebP or GIF, up to 8 MB)
    replaces the emoji on the apps page and in the Admin menu. It is redrawn as a 256 × 256 PNG in
    `data/hub/icons/<app>.png` and shown only to logged-in people; "Remove the picture" brings the
    emoji back.
  - **Telegram bot**: paste a new @BotFather token. It is checked with Telegram, then
    written only to the app's own `.env`. It is never stored in the hub and never shown
    again in full.
  - **Restart** restarts the app's services. `user:` services need no password. A system
    service needs a sudoers rule, and the page shows the exact command.
  - **Link key**: `HUB_SECRET`, written to the app's `.env`. It proves to the app that a
    request comes from the hub.
  - **Add an app**: give its local address, folder and services.
- **Login**: which bot sends the codes; the Admin's own Telegram ID and name.
- **Activity**: logins, failed code deliveries, every Admin change.

## First start on the Pi

All the apps live in one folder on the Pi, `~/Webapp_PNC` (moved there from the home folder on 13 December
2026): the hub's own folder `mini-pineapple` and, next to it, one folder per app. The hub and every install
script find an app's folder next to the hub's, so a new app goes in `~/Webapp_PNC` too.

On its first start the hub registers the apps it finds next to it:
- `~/Webapp_PNC/mini-pineapple` on port 8000;
- `~/Webapp_PNC/pieapple-diet-bot` on port 8001.

It writes their link keys and chooses Mini Pineapple's bot for the login codes. It also adds
the people the bots already allow, for the apps they already use:
- Mini Pineapple: approved private chats with the "parent" role, plus
  `TELEGRAM_ALLOWED_CHAT_IDS`;
- the diet bot: `OWNER_TELEGRAM_ID` and `EXTRA_TELEGRAM_IDS`.

Apps added to the hub later (`LATER_APPS` in `hub/core.py`: PNC Organizer, GitHub Trending, World Monitor, OHLC Patterns, DeutschPath, Fitness Coach, Baby Buddy, DocScan, PomodoroClock, Note_Taker, TGTG History, YT Audio, TPG Journey, TTS Reader, GamesLobby, Nextcloud, Home Organizer, Offer Scout, Funding Scout) are
registered once, at the first start after their folder appears next to the hub, with a new link
key in their `.env` and access for the people their bot's `.env` already allows. An app the Admin
deletes is not added back.

```
bash deploy/hub-install.sh          # in ~/Webapp_PNC/mini-pineapple: hub service + Funnel → hub
bash deploy/install-web.sh          # in ~/Webapp_PNC/pieapple-diet-bot: diet web app on 8001
```

Both are services of the Pi user (`systemctl --user …`, no sudo, kept running by linger).
`deploy/update.sh` restarts the hub too. The hub's database is `data/hub/hub.db`, included
in `deploy/backup.sh`.

## Adding an app

An app only has to:
1. listen on `127.0.0.1:<its own port>`;
2. when `HUB_SECRET` is set in its `.env`, accept only requests whose `X-Hub-Secret` header
   matches (constant-time compare). Otherwise it answers 403 with the header
   `X-Hub-Required: 1`; `/static` may stay open;
3. read who is logged in from `X-Hub-User` (Telegram ID; `0` = the Admin without a linked
   ID), `X-Hub-Name` (URL-encoded) and `X-Hub-Admin` (`1`/`0`);
4. follow the person's language. Only when they chose one, the hub adds the header `X-Hub-Lang` (`it`, `en` or `es`),
   puts that language first in `Accept-Language`, marks HTML pages with `<html data-hub-lang="es">` and makes
   `navigator.language` answer it. So an app that already follows the browser needs nothing; our own pages read
   `document.documentElement.dataset.hubLang || navigator.language`;
5. show a **🔀 Apps** link to `/hub`, and send "log out" to `/hub/logout`. If it cannot, tick
   "floating 🍍 Hub button" in the Admin menu instead;
6. optionally, let its Telegram bot answer the people the Admin menu allows: ask
   `GET http://127.0.0.1:8100/hub/api/apps/<app>/telegram-ids` with the header
   `X-Hub-Secret: <its HUB_SECRET>` (about once a minute). The answer is
   `{"app": "<app>", "telegram_ids": [...]}`: active people with access to the app, plus the
   Admin's linked Telegram ID. A wrong or missing key gets 403. The bots of Pieapple Diet
   (`access_control.py`), PNC Organizer (`taskbot/hub_access.py`) and GitHub Trending
   (`hub_access.py`) do this.

A third-party app that cannot check `X-Hub-Secret` can still sit behind the hub if it listens on
`127.0.0.1` only, so nothing but the hub reaches it: World Monitor does this
(see [WORLDMONITOR.md](WORLDMONITOR.md)). OHLC Patterns and DeutschPath sit
behind a small front server of ours that checks `X-Hub-Secret` and shows its own 🍍 Hub bar
(see [OHLCPATTERN.md](OHLCPATTERN.md) and [DEUTSCHPATH.md](DEUTSCHPATH.md)). Tick the floating 🍍 Hub button for them:
the hub adds it, in the bottom-left corner, to every page it forwards. Fitness Coach (our wger fork) checks
`X-Hub-Secret` itself and signs each person in to wger from `X-Hub-User` (see [WGER.md](WGER.md)); Baby Buddy does
the same through a small module of ours (see [BABYBUDDY.md](BABYBUDDY.md)). DocScan (ours) checks `X-Hub-Secret` and
keeps each person's documents apart by `X-Hub-User` (see [DOCSCAN.md](DOCSCAN.md)).

Then add it in Admin → Apps & bots. The hub never forwards its own cookie or a client's
`X-Hub-*` headers to the apps.

## Going back

Remove `HUB_SECRET` from an app's `.env` and restart it: Mini Pineapple goes back to its
`APP_PASSWORD` login, the diet app to Telegram Login. Then point Funnel at the app again, for
example `tailscale funnel --bg --https=443 http://127.0.0.1:8000`.
