# 🍍 Mini Pineapple

A private baby tracker for a Raspberry Pi 5: a **web app** plus the Telegram bot **@Mini_Pineapple_gva_bot**, sharing one database.

| Feature | Web | Telegram |
|---|---|---|
| Feeding (breast timer with side suggestion, bottles), diapers, sleep, pumping | Care page: a section for milk and diapers (proposes the last quantity and 10 minutes ago, trends over 7/14/30 days) and the milk pump (start, stop, quantity), timers for breast and sleep, 24-hour strip, 7-day table | `/menu` (one-tap buttons), `/feed`, `/bottle 90`, `/diaper wet`, `/sleep`, `/wake`, `/sleep @13:10 @14:40`, `/last`, `/day` |
| **Trends**: sleep (total, night/naps, number of sleeps, longest stretch, average), feeds per day and interval, diapers per day | Trends page (7/14/30 days): averages, sleep-pattern strips, charts, day-by-day table | `/stats`, `/stats 14` |
| **Daily diary**: your notes with a mood, plus everything logged that day (care, meds, temperatures, appointments, growth, milestones, vaccines, photos) | Diary page per day, printable | `/diary`, `/diary yesterday`, `/diary 😊 First walk in the park` |
| Weight, height, head circumference, **WHO percentiles** (0–24 months) | Growth page: WHO charts P3–P97, percentile per value | `/weight 4.2`, `/height 55`, `/head 37`, `/growth` |
| Medicines: daily (vitamin D…) and as-needed (fever…), dose by weight, interval and 24 h checks | Meds page | `/meds`, `/give fever`, reminder with ✅ button |
| Measurements: temperatures, symptoms, **printable summary for the pediatrician** | Health → Measurements + Summary | `/temp 38.2`, `/symptom cough`, `/health` |
| Vaccinations (Swiss plan 2026: basic, complementary, RSV antibody) | Vaccines page: plan from birth date, product/lot, printable record | `/vaccines`, `/vaccinated 12` |
| Medical & bureaucratic appointments and deadlines, with reminders | Calendar page | `/event`, `/deadline`, `/events`, `/today`, `/done 3` |
| **Google Calendar import** (one way, every 20 minutes, no API key) | Settings → Google Calendar: paste the calendar's secret iCal link; events show in the Calendar page with a 📅 Google tag | — |
| Milestones linked to photos | Milestones page | photo with caption `#milestone First smile`, `/milestone …` |
| Documents (insurance card, birth certificate…) | Docs page, by category | send a PDF/file, or a photo with caption `#doc Insurance card`; `/docs`, `/doc 3` |
| Photos + **weekly family digest** for grandparents | Gallery, hide photos from family | send pictures; family chats get Sunday's digest |
| Stock (diapers, wipes, formula) with low-stock alert | Stock page, −/+ buttons, diapers auto-decrease | `/stock`, `/stock diapers +50` |
| Video playlists (YouTube, Instagram, TikTok, Vimeo, any link) | Videos page, embedded players | send a link → pick a playlist; `/playlists`, `/videos name` |
| Knowledge repositories (notes, advice, procedures) | Knowledge page, full-text search | `/kb fever`, `/article 7`, `/note Repo \| Title \| text` |
| **ToDo List**: Inbox, Today, Next, Search with labels, Favorites (saved searches), Projects (folders and sub-folders) | ToDo List pages, quick-add box with a + menu | Telegram reminder with a ✅ Done button |
| **Doctors**: contacts (phone, email, website, address), visit log with notes, next visits | Doctors page; visits are Calendar appointments (pick the doctor in the Calendar too) | `/doctors [name]` |
| **Finance**: expenses by category, medical-insurance status (to submit / submitted / reimbursed), receipts, report and CSV | Finance pages (Expenses, Report, Categories) | `/expense 45.50 pharmacy paracetamol`, `/expenses`, `/finance year`, `/submitted` |
| **Backups** on the Raspberry Pi: data every day, photos/videos/documents every week; restore without overwriting | Settings → Backups | — |

**Website:** a ☰ button opens the side menu with every section (Settings and Log out at the bottom). Trends and
Milestones sit in the **Progresses** group; Photos, Docs, Knowledge and Videos in the **Multimedia**
group. Home shows tiles, two per row on a phone; tap anywhere on a tile to open that page. The less-used pages
(Milestones, Photos, Videos, Knowledge) are grouped in the **More** card at the bottom of Home. The website can be shown in **English, Italian or
Spanish** (the language each person chose in the hub; for the others Settings → Language); the Telegram bot always answers in English.

Telegram reminders: appointments and deadlines, vaccination visits 14 days ahead, daily medicines, an optional feed reminder,
low stock, plus a morning summary at 08:00. **Parents** get everything. **Family** chats (approved as "family" in Settings) only
receive the weekly photo digest.

**Google Calendar:** in Google Calendar on a computer, open Settings → *Settings for my calendars* → your calendar →
*Integrate calendar*, copy the **Secret address in iCal format** and paste it in Settings → 📅 Google Calendar (one link
per line for several calendars). The app downloads it every 20 minutes. It works one way: change Google events in Google
(they are read-only here), and events added here are not sent to Google. Optionally choose a Telegram reminder for them.
Keep the link private; the app shows it only shortened. Delete its line and save to disconnect: future imported events go.

**ToDo List:** type a task and press Enter; it goes to the **Inbox** unless you pick a folder. The **+** button adds a
description, date (and time), priority, Telegram reminder, labels, deadline, place, folder or attachments; *Extract tasks*
turns a pasted list into one task per line. Shortcuts while typing: `@label`, `#Folder`, `!!1`–`!!4` (or `p1`–`p4`)
priority, `!` reminder, `{friday}` / `{20/12}` deadline, ↓ description. **Today** shows what is due today (date or
deadline) plus anything overdue; **Next** the next 10 tasks after today, closest first, then by priority. **Search**
combines words, labels (all must match), folder, priority, date and status, and manages labels; save a search to
**Favorites**. **Projects** are folders that can contain sub-folders. A task with a **deadline** also appears in the
**Calendar** (✅ tag): the task is the master copy, *Done* works from either side (and with `/done` on Telegram), and the
reminder is the task's own, sent once on Telegram with a ✅ Done button.

**Doctors:** one card per doctor with tap-to-call, email, website and map links. On a doctor's page *Add a visit* puts an
appointment in the Calendar (with the usual Telegram reminder); a date in the past is logged as a visit already done.
Each visit has a notes field for what the doctor said. Appointments already in the Calendar (also from Google Calendar)
can be linked to a doctor. Deleting a doctor keeps the visits in the Calendar.

**Calendar export:** every upcoming entry has **📅 Google** (opens Google Calendar with the event filled in: tap Save),
**⬇ .ics** (Apple Calendar, Outlook…) and **💬 WhatsApp** (opens WhatsApp with the appointment and an "add to Google
Calendar" link: pick the chat or group). WhatsApp's own group *Events* cannot be created from outside the app. When the
category is *medical*, the appointment form offers the doctor (optional).

**Finance:** add an expense with amount, date, category and description (more: paid to, doctor, receipt photo/PDF,
notes). Categories marked 🏥 (doctors, pharmacy, hospital by default) are flagged **to submit** to the medical insurance;
tick the bills and *Mark as submitted* once sent, then set the reimbursed amount. Categories and the currency (CHF by
default) are editable. The report shows totals by category and by month, the insurance situation and the net cost, for
any period, with CSV (Excel) export and print. On Telegram: `/expense 45.50 pharmacy paracetamol` (category by name,
`#insurance` to flag it, a date like `yesterday` or `12/11` first or last), a photo or PDF of the bill with that caption
saves the receipt too; `/expenses`, `/finance [month|lastmonth|year|lastyear|all]`, `/submitted [ids|all]`.

**WhatsApp:** Photos → *📤 Share this week's photos* shows the week's photos (the same ones the Telegram family digest
sends, 🔒 hidden ones excluded) with the caption in the site language. Untick photos, edit the text, tap **Share on
WhatsApp** and pick the family group in the phone's share menu: it is sent from your own WhatsApp (no bot, no WhatsApp
account rules broken). It needs the https address, e.g. the Tailscale one. On a computer, *Download photos* gives a zip to
drag into WhatsApp Web. Every week at the family digest time the parents get a Telegram message with the link (switch
it off on that page).

**Backups:** every day at 03:00 the app writes all its data to `data/backups/data-….json.gz`, and every week
the photos, documents and attachments to `media-….zip`. Backups older than 8 days (`BACKUP_KEEP_DAYS`) are deleted after
every backup and on the backup schedule, also the `backups/mini-pineapple_….tar.gz` archives of `deploy/backup.sh`; the
newest of each kind always stays, and uploaded files are never deleted automatically. Settings → Backups lists them, makes one now, downloads,
uploads and restores. Every record has a permanent unique id, so a restore **only adds what is missing**: existing records
and files are never overwritten (a data backup of the current state is made first). The backups live on the same memory
card: download one now and then, or point `BACKUP_DIR` in `.env` to a USB drive. Optional `.env` settings: `BACKUP_DIR`,
`BACKUP_HOUR`, `BACKUP_KEEP_DAYS` (8), `ARCHIVE_DIR` (where `deploy/backup.sh` writes, default `backups/`).

> Medical features are planning aids, not medical advice. Dosing values must come from your pediatrician or the package leaflet.
> The vaccination plan follows the Swiss Vaccination Plan 2026 (FOPH/BAG & EKIF). Percentiles use the WHO Child Growth Standards.

## Bot command examples

```
/menu                   → persistent buttons: 🍼 Feed · 🧷 Diaper · 😴 Sleep · 👶 Status · 📊 Today
/breast left            → starts the timer, /stop ends it   (/breast right 12 @06:10 logs a past feed)
/bottle 90 m -30m       → 90 ml breast milk, 30 minutes ago
/sleep @13:10 @14:40    → logs a finished nap in one go
/stats                  → last 7 days: sleep, feeds, diapers + daily averages
/diary 😊 Grandma came  → adds a note to today's diary; /diary shows the whole day
/weight 4350            → 4.35 kg today (grams or kg both work)
/event 12/12/2026 10:30 Pediatrician visit #medical
/deadline 31/12/2026 Register birth at the commune #bureaucratic
/temp 38.4 after nap
/give fever             → logs the weight-based dose, warns if too early
/stock diapers +50
```

**Coming from BabyBot?** Import its data in Settings → Care, or run
`.venv/bin/python -m app.import_babybot /var/lib/babybot/babybot.db`, then stop BabyBot (`sudo systemctl disable --now babybot`).

**Reaching the website from outside home:** see [docs/INTERNET_ACCESS.md](docs/INTERNET_ACCESS.md).

## Install on the Raspberry Pi 5

Requires Raspberry Pi OS (Bookworm or newer, 64-bit), which already has Python 3.11+.

1. **Get the code onto the Pi.** Choose one:

   **A. From GitHub (recommended, easy updates).** The repository is private, so the Pi must sign in to GitHub once.
   On the Pi (`ssh pi@raspberrypi.local`):
   ```bash
   sudo apt update && sudo apt install -y git gh
   gh auth login          # GitHub.com → HTTPS → Yes (authenticate Git) → Login with a web browser
   git clone https://github.com/ShotaArveladze24/mini-pineapple.git ~/Webapp_PNC/mini-pineapple
   cp ~/Webapp_PNC/mini-pineapple/.env.example ~/Webapp_PNC/mini-pineapple/.env
   ```
   `gh auth login` shows an 8-character code: open <https://github.com/login/device> on your phone or PC, enter it and approve.
   `.env` is not on GitHub (it holds the token), so you create it here and fill it in at step 2.

   **B. Copy from your PC** (Windows PowerShell). This also copies your `.env` with the token:
   ```powershell
   tar -czf $env:TEMP\mini-pineapple.tgz --exclude=.venv --exclude=.git --exclude=mini-pineapple/data --exclude=__pycache__ -C E:\CLAUDE_Projects mini-pineapple
   scp $env:TEMP\mini-pineapple.tgz pi@raspberrypi.local:~/
   ssh pi@raspberrypi.local "tar -xzf mini-pineapple.tgz"
   ```
   Use `--exclude=mini-pineapple/data`, not `--exclude=data`: the short form would also drop `app/data/who_lms.json` (WHO curves).
2. **Fill in `.env`** on the Pi (`nano ~/Webapp_PNC/mini-pineapple/.env`, save with Ctrl+O, Enter, exit with Ctrl+X):
   - `TELEGRAM_BOT_TOKEN`: the token from @BotFather
   - `APP_PASSWORD`: the web login password (**change `change-me`**)
   - `TZ_NAME` (default `Europe/Zurich`), `DAILY_DIGEST_HOUR`
   - `PUBLIC_URL`, e.g. `http://raspberrypi.local:8000` (used for links in bot messages)
3. **Install and start the service:**
   ```bash
   cd ~/Webapp_PNC/mini-pineapple && bash deploy/install.sh
   ```
4. Open `http://raspberrypi.local:8000` and log in.
5. **Pair Telegram:** open @Mini_Pineapple_gva_bot and send `/start`. The bot says the chat is private. Then go to **Settings → Telegram** in the web app and click **Approve**. Repeat for your partner, family members or a group chat. Only approved chats can use the bot and receive reminders.

**Automatic start:** `install.sh` registers a systemd service (`systemctl enable`), so the app starts by itself at every boot
and restarts within 5 seconds if it crashes. You don't need to log in or keep a terminal open. Test it with `sudo reboot`
and open the site again after about a minute.

**Updating later:**
- Installed from GitHub (A): run `cd ~/Webapp_PNC/mini-pineapple && bash deploy/update.sh`. It backs up the data, downloads the latest
  version with `git pull`, reinstalls dependencies and restarts the service. `.env` and `data/` are kept.
- Copied from the PC (B): repeat step 1B, adding `--exclude=mini-pineapple/.env` to the `tar` line so the `.env` on the Pi
  is kept, then run `bash deploy/install.sh` again.

Useful commands:

```bash
systemctl status mini-pineapple        # is it running? enabled at boot?
journalctl -u mini-pineapple -f        # live logs
sudo systemctl restart mini-pineapple  # after editing .env or updating the code
bash deploy/backup.sh                  # backup DB + photos to ./backups (deletes those older than 8 days)
```

**Daily backup:** add `0 3 * * * bash /home/pi/mini-pineapple/deploy/backup.sh` with `crontab -e`, and copy `backups/` to another disk or cloud now and then. An SD card is not a safe place for your only copy of baby photos.

> Only one copy of the bot can run per token. Stop the app on your PC before starting it on the Pi (and the old `babybot` project if it uses the same token).

## Remote access and the other apps (Pineapple Hub)

On the Pi, Mini Pineapple runs behind **Pineapple Hub** (`hub/`), which gives all the apps on the Pi — Mini Pineapple,
[Pieapple Diet](https://github.com/ShotaArveladze24/pieapple-diet-bot) and the next ones — one public address (Tailscale
Funnel) and one login:

- people log in with their **Telegram ID** and a code the bot sends them; the Admin with the password (`APP_PASSWORD`,
  or `HUB_ADMIN_PASSWORD` if set);
- after logging in they choose an app; the **🔀** button (top right, and Apps in the menu) switches app;
- the **Admin menu** (`/hub/admin`) lists the people and the apps each one may open, and holds each app's Telegram bot.

When `HUB_SECRET` is in `.env` (written by the hub), Mini Pineapple accepts only requests coming through the hub; remove it
to go back to the password login. Install: `bash deploy/hub-install.sh`. Details, and how to add an app: [docs/PLATFORM.md](docs/PLATFORM.md).

The hub also opens **🌍 World Monitor** (a live world map, run in Docker): install it with
`bash deploy/worldmonitor/install.sh`, see [docs/WORLDMONITOR.md](docs/WORLDMONITOR.md).
**🕯 OHLC Patterns** searches Yahoo Finance tickers, finds candlestick patterns and keeps watchlists (`bash deploy/ohlcpattern/install.sh`,
see [docs/OHLCPATTERN.md](docs/OHLCPATTERN.md)), and **🇩🇪 DeutschPath** teaches German with Gemini
(`bash deploy/deutschpath/install.sh`, see [docs/DEUTSCHPATH.md](docs/DEUTSCHPATH.md)).
On the main page, **🏋️ Fitness Coach** (our fork of wger) makes workout plans for beginners and intermediates, with
YouTube videos for the exercises, playlists and Italian (`bash deploy/wger/install.sh`, see [docs/WGER.md](docs/WGER.md)),
and **👶 Baby Buddy** is a care diary for newborns, in Italian (`bash deploy/babybuddy/install.sh`, see
[docs/BABYBUDDY.md](docs/BABYBUDDY.md)), and **📄 DocScan** (ours, in `docscan/`) turns photos of documents into
small PDFs kept on the Pi, named by date and time, with tags, notes and position, a page editor and sharing to
WhatsApp (`bash deploy/docscan/install.sh`, see
[docs/DOCSCAN.md](docs/DOCSCAN.md)). In 🧰 Tools there is also **🍅 PomodoroClock**, a Pomodoro timer
(`bash deploy/pomodoro/install.sh`, see [docs/POMODORO.md](docs/POMODORO.md)). In 📚 Knowledge, **📝 Note_Taker** is
[EdgeEver](https://github.com/tianma-if/edgeever), a notes and knowledge-base app, in Docker
(`bash deploy/edgeever/install.sh`, see [docs/NOTETAKER.md](docs/NOTETAKER.md)). In 📁 Other, **🛍️ TGTG History** lists the
Too Good To Go offers the tgtg scanner sent on Telegram (`bash deploy/tgtghistory/install.sh`, see
[docs/TGTGHISTORY.md](docs/TGTGHISTORY.md)). In 🧰 Tools, **🎧 YT Audio** turns YouTube videos into small audio files on the Pi
([yt-dlp](https://github.com/yt-dlp/yt-dlp) + ffmpeg) and plays them in the browser, to save mobile data
(`bash deploy/ytaudio/install.sh`, see [docs/YTAUDIO.md](docs/YTAUDIO.md)). Also in 🧰 Tools, **🚌 TPG Journey** shows live TPG (Geneva) departures
for your saved journeys, with platforms, and the best connection (`bash deploy/tpgjourney/install.sh`, see
[docs/TPGJOURNEY.md](docs/TPGJOURNEY.md)). In 🧰 Tools, **🗣️ TTS Reader**
([AndreaBonn/text-to-speech](https://github.com/AndreaBonn/text-to-speech)) reads documents and texts aloud and
saves them as MP3 (`bash deploy/ttsreader/install.sh`, see [docs/TTSREADER.md](docs/TTSREADER.md)). In 📁 Other,
**🎲 GamesLobby** ([zDarius21/GamesLobby](https://github.com/zDarius21/GamesLobby), a phone app whose web version the
Pi builds) has Italian and French card games, chess, Sudoku, solitaires and daily puzzles against the computer
(`bash deploy/gameslobby/install.sh`, see [docs/GAMESLOBBY.md](docs/GAMESLOBBY.md)). In 🧰 Tools, **☁️ Nextcloud**
([nextcloud](https://github.com/nextcloud)) is your own cloud on the Pi: files, photos, calendar, contacts and sharing, in
Docker (`bash deploy/nextcloud/install.sh`, see [docs/NEXTCLOUD.md](docs/NEXTCLOUD.md)). Also in 🧰 Tools, **🏠 Home
Organizer** (ours, in `homeorg/`) tells where things are kept: objects and documents with photos and details, each
classified as House › Room › Place (GVA, TVK…) (`bash deploy/homeorg/install.sh`, see [docs/HOMEORG.md](docs/HOMEORG.md)).
**🏷️ Offer Scout** (ours, in `offerscout/`) has AI agents (Claude or Gemini, with web search) look every morning for
offers on the products you set, in online shops delivering to Switzerland and in Geneva shops, until you switch a
product off (`bash deploy/offerscout/install.sh`, see [docs/OFFERSCOUT.md](docs/OFFERSCOUT.md)).
**🎙️ Podcasts** (ours, in `podcasts/`, in 🧰 Tools) plays podcasts and YouTube channels as audio, downloads new episodes
every morning, with playlists and favourites (`bash deploy/podcasts/install.sh`, see [docs/PODCASTS.md](docs/PODCASTS.md)).

**💰 Funding Scout** (ours, in `fundscout/`, in 📚 Knowledge) lists calls for funding that UN agencies can apply to
(200k–5M USD at first; topics and budget set by the Admin), found by another AI session and imported as JSON files,
with personal favourites to send by e-mail (`bash deploy/fundscout/install.sh`, see [docs/FUNDSCOUT.md](docs/FUNDSCOUT.md)).

**🔄 Auto-update:** once installed on the Pi (`bash deploy/autoupdate/install.sh`), what is pushed to GitHub is
pulled every 5 minutes and only the apps it changed are restarted: see [docs/AUTOUPDATE.md](docs/AUTOUPDATE.md).

## Running on a PC (for testing)

```powershell
cd E:\CLAUDE_Projects\mini-pineapple
py -3.13 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\uvicorn app.main:app --port 8000
```

**Changing a text or adding a page:** write it in English in the template or in `t("...")` in Python, add the Italian
and Spanish versions to `app/locales/it.json` and `es.json`, then run `.venv\Scripts\python -m app.i18n_check`
(it lists anything missing). The hub's own texts are in `hub/locales/` (`python -m hub.i18n_check`).

## Project layout

```
hub/             Pineapple Hub: login by Telegram ID, app picker, Admin menu, forwarding to the apps (docs/PLATFORM.md)
app/
  main.py        FastAPI app, starts the bot and the reminder loop
  services.py    all business logic (shared by web and bot)
  bot.py         Telegram commands
  reminders.py   reminders + morning summary
  web.py         web routes (web_more.py, web_todo.py, web_backup.py)
  todo.py        to-do list: quick-add parser, Today/Next, search, folders, deadlines in the Calendar
  doctors.py     doctors, visit log and next visits (web_doctors.py: pages)
  finance.py     expenses, categories, insurance status, report, CSV (web_finance.py: pages)
  cal_export.py  Google Calendar link, .ics file, WhatsApp message for a Calendar entry
  backup.py      daily/weekly backups and restore by unique id
  models.py      database tables (SQLite, data/baby.db)
  templates/     HTML pages (written in English, translated automatically when shown)
  i18n.py        translations; texts in locales/it.json and locales/es.json (English text = key)
deploy/          systemd service, install and backup scripts
data/            database, photos, thumbnails (created on first run)
```
