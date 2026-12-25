# 🏋️ Fitness Coach (wger)

Our fork of [wger](https://github.com/wger-project/wger) (AGPL-3.0), the open-source workout manager:
[ShotaArveladze24/wger](https://github.com/ShotaArveladze24/wger), branch **`pineapple`** (wger 2.7 + a coach).
It is in the **📁 Other** folder of the hub's apps page.

What the coach adds to wger (menu **Coach**):

| | |
|---|---|
| **Create my plan** | Level (beginner / intermediate), goal (build muscle, get stronger, get fit), where you train (no equipment, dumbbells at home, gym), 2–5 days a week, 4–12 weeks. Creates a normal wger routine (sets, reps, rest, RiR) from 50 curated exercises, with a page showing form cues and a video for each exercise. |
| **Exercise videos** | 100 curated YouTube videos (an English and an Italian one for each of the 50 exercises). Anybody can add videos to any of wger's ~1,000 exercises, by YouTube search or by pasting a link. wger's own exercise pages get a "▶ YouTube videos" button. |
| **My playlists** | Personal YouTube playlists, played on the page or opened on YouTube. "Make a playlist with all the videos" turns a plan into a playlist. |
| **Italian and Spanish** | wger is translated into both; the coach too, with exercise names and cues in both. Pages open in the language chosen in the hub (at the bottom of the apps page); without a choice they follow the browser or wger's language menu. |

Everything else is wger: training calendar, workout logs, gym mode, body weight, measurements, nutrition plans.

## Install / update on the Pi

```bash
cd ~/Webapp_PNC/mini-pineapple && git pull
bash deploy/wger/install.sh
```

The script:
1. clones (or updates) the fork into `~/Webapp_PNC/wger`;
2. creates `~/Webapp_PNC/wger/extras/pineapple/prod.env` (settings, with a new secret key);
3. restarts the hub so it registers the app and writes `HUB_SECRET` into `~/Webapp_PNC/wger/.env`;
4. builds the image (`wger/server:2.7.0` plus our files) and starts the Docker stack — wger (gunicorn),
   PostgreSQL 16, Redis and nginx — through the user service **`wger`**, on `127.0.0.1:8008` only;
5. checks it answers 403 without the hub and 200 through it.

The first start downloads ~1,000 exercises and their pictures from wger.de (10–20 minutes); the coach videos are
attached as soon as the exercises are there. About 2 GB of disk (images + database).

Then give people access in **Admin → Access** (new apps are only visible to the Admin).

## How sign-in works

The hub sends `X-Hub-Secret`, `X-Hub-User` (Telegram ID), `X-Hub-Name` and `X-Hub-Admin`. The fork's
`wger/coach/hub.py` refuses requests without the right secret and signs each person in as the wger user
`hub-<telegram id>` (the hub Admin is `hub-admin`, a wger superuser who can also edit exercises). wger's own login,
registration and guest accounts are off; the default `admin` account has no usable password.

## Useful commands

```bash
cd ~/Webapp_PNC/wger/extras/pineapple
docker compose ps                                    # the four containers
docker compose logs --tail 50 web                    # wger's log
docker compose exec web python3 manage.py coach-seed # attach the curated videos again
systemctl --user restart wger                        # restart the stack
```

Data lives in the Docker volumes `wger-pineapple_postgres-data` (database) and `wger-pineapple_media`
(exercise pictures). To remove everything: `systemctl --user disable --now wger`, then
`cd ~/Webapp_PNC/wger/extras/pineapple && docker compose down -v`, then delete `~/Webapp_PNC/wger` and the app in Admin → Apps & bots.
