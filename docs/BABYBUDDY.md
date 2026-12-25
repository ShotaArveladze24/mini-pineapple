# 👶 Baby Buddy

[Baby Buddy](https://github.com/babybuddy/babybuddy) (BSD-2-Clause, ~3,000 ⭐, maintained since 2017) is a care diary
for newborns, made for parents and caregivers: record **feedings** (breast left/right, bottle, solids, amounts),
**sleep** and naps, **nappy changes**, **tummy time**, **pumping**, **weight, height, head circumference, BMI**,
**temperature**, **medicine**, notes and photos. A **timer** runs while you feed or the baby sleeps. The dashboard
answers the questions of the first weeks: when was the last feed, which side, how long since the last nappy,
how much sleep today. **Reports** show the baby's rhythm over days and weeks (feeding pattern, sleep pattern,
growth charts) to share with the paediatrician. The interface is in **Italian** by default; a language chosen in the hub (at the
bottom of the apps page: Italian, English or Spanish) becomes the person's Baby Buddy language.

It is on the hub's **main page**, with the floating 🍍 Hub button.

**📖 Guida per neogenitori** (ours, in the menu and as 📖 in the phone's top bar, at `/guida/`): practical advice for the
first months, in Italian, English and Spanish, from the public recommendations of the WHO, the Italian Ministry of Health and the Italian
Society of Paediatrics. It covers breastfeeding, bottles, safe sleep, nappies, bath, umbilical cord, crying and colic,
fever, jaundice, growth, development, car and home safety, paediatrician/vaccines/documents, and the parents
themselves. A red box at the top says when to call 112 or the paediatrician; every topic says when to call, and has a
button to record the matching thing in Baby Buddy (feed, sleep, change, temperature…). A search box filters the topics.
The page is `deploy/babybuddy/pineapple/templates/pineapple/guide.html`; `pineapple/patch_nav.py` adds the menu link
while the image is built.

All the people the hub lets in share the same children and the same diary (that is how Baby Buddy works: a family
app). Give access in **Admin → Access** to the other parent, grandparents or the babysitter.

## Install / update on the Pi

```bash
cd ~/Webapp_PNC/mini-pineapple && git pull
bash deploy/babybuddy/install.sh
```

The script copies `deploy/babybuddy` into `~/Webapp_PNC/babybuddy`, lets the hub register the app (it writes `HUB_SECRET` into
`~/Webapp_PNC/babybuddy/.env`), builds the image — LinuxServer.io's `lscr.io/linuxserver/babybuddy` plus our `pineapple`
module — and starts it through the user service **`babybuddy`**, on `127.0.0.1:8009` only. The database (SQLite)
is in `~/Webapp_PNC/babybuddy/config`.

## How sign-in works

`pineapple/hub.py` refuses requests without the hub's secret and signs each person in as `hub-<telegram id>`
(the hub Admin is `hub-admin`). Everybody is a full Baby Buddy user; the hub Admin also sees Baby Buddy's settings
and users pages. Baby Buddy's default `admin` account has no usable password. `pineapple/settings.py` makes Italian
the default language; `hub.py` copies the hub's language (`X-Hub-Lang`) into the person's Baby Buddy settings.

## Useful commands

```bash
docker logs --tail 50 babybuddy           # its log
systemctl --user restart babybuddy        # restart
cp ~/Webapp_PNC/babybuddy/config/data/db.sqlite3 ~/babybuddy-backup.sqlite3   # backup of the diary
```

To remove it: `systemctl --user disable --now babybuddy`, `cd ~/Webapp_PNC/babybuddy && docker compose down`, delete
`~/Webapp_PNC/babybuddy` (this deletes the diary) and the app in Admin → Apps & bots.
