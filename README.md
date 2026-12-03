# 🍍 Mini Pineapple

A private baby tracker for a Raspberry Pi 5: a **web app** plus the Telegram bot **@Mini_Pineapple_gva_bot**, sharing one database.

| Feature | Web | Telegram |
|---|---|---|
| Weight, height, head circumference + chart | Growth page | `/weight 4.2`, `/height 55`, `/head 37`, `/growth` |
| Medical & bureaucratic appointments and deadlines, with reminders | Calendar page | `/event`, `/deadline`, `/events`, `/today`, `/done 3` |
| Vaccinations (Swiss plan 2026: basic, complementary, RSV antibody) | Vaccines page: plan from birth date, mark given with product/lot, skip, print record | `/vaccines`, `/vaccinated 12`, buttons in reminders |
| Video playlists (YouTube, Instagram, TikTok, Vimeo, any link) | Videos page, embedded players | send a link → pick a playlist; `/playlists`, `/videos name`, `/addvideo` |
| Knowledge repositories (notes, advice, procedures) | Knowledge page, full-text search | `/kb fever`, `/article 7`, `/note Repo \| Title \| text` |
| Photos | Gallery, upload, captions, download | send a picture (the caption is kept); `/photos` |

Telegram reminders: each event sends one reminder (default 1 day before an appointment, 3 days before a deadline; you can change it per event). There's also a morning summary at 08:00 with today's items, the next 7 days and anything overdue.

## Bot command examples

```
/weight 4350            → 4.35 kg today (grams or kg both work)
/weight 4.2 01/12/2026  → for a past date
/event 12/12/2026 10:30 Pediatrician visit #medical
/event tomorrow 15:00 Vaccines #medical
/deadline 31/12/2026 Register birth at the commune #bureaucratic
/addvideo Bath time | https://youtu.be/xxxx
/note Health | Fever | Above 38°C under 3 months → call the pediatrician
/kb fever
```

## Install on the Raspberry Pi 5

Requires Raspberry Pi OS (Bookworm or newer, 64-bit), which already has Python 3.11+.

1. **Copy the folder** to the Pi from Windows PowerShell, leaving out the Windows virtualenv (replace `pi` with your Pi user name):
   ```powershell
   tar -czf $env:TEMP\mini-pineapple.tgz --exclude=.venv --exclude=data --exclude=__pycache__ -C E:\CLAUDE_Projects mini-pineapple
   scp $env:TEMP\mini-pineapple.tgz pi@raspberrypi.local:~/
   ssh pi@raspberrypi.local "tar -xzf mini-pineapple.tgz"
   ```
2. **Check `.env`** on the Pi (`nano ~/mini-pineapple/.env`):
   - `TELEGRAM_BOT_TOKEN`: the token from @BotFather
   - `APP_PASSWORD`: the web login password (**change `change-me`**)
   - `TZ_NAME` (default `Europe/Zurich`), `DAILY_DIGEST_HOUR`
   - `PUBLIC_URL`, e.g. `http://raspberrypi.local:8000` (used for links in bot messages)
3. **Install and start the service:**
   ```bash
   cd ~/mini-pineapple && bash deploy/install.sh
   ```
4. Open `http://raspberrypi.local:8000` and log in.
5. **Pair Telegram:** open @Mini_Pineapple_gva_bot and send `/start`. The bot says the chat is private. Then go to **Settings → Telegram** in the web app and click **Approve**. Repeat for your partner, family members or a group chat. Only approved chats can use the bot and receive reminders.

Useful commands:

```bash
journalctl -u mini-pineapple -f        # live logs
sudo systemctl restart mini-pineapple  # after editing .env or updating the code
bash deploy/backup.sh                  # backup DB + photos to ./backups
```

**Daily backup:** add `0 3 * * * bash /home/pi/mini-pineapple/deploy/backup.sh` with `crontab -e`, and copy `backups/` to another disk or cloud now and then. An SD card is not a safe place for your only copy of baby photos.

> Only one copy of the bot can run per token. Stop the app on your PC before starting it on the Pi (and the old `babybot` project if it uses the same token).

## Remote access

The web app is meant for your home network. To reach it from outside, use [Tailscale](https://tailscale.com/) on the Pi and your phone rather than opening ports on your router. The Telegram bot works from anywhere without this.

## Running on a PC (for testing)

```powershell
cd E:\CLAUDE_Projects\mini-pineapple
py -3.13 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\uvicorn app.main:app --port 8000
```

## Project layout

```
app/
  main.py        FastAPI app, starts the bot and the reminder loop
  services.py    all business logic (shared by web and bot)
  bot.py         Telegram commands
  reminders.py   reminders + morning summary
  web.py         web routes
  models.py      database tables (SQLite, data/baby.db)
  templates/     HTML pages
deploy/          systemd service, install and backup scripts
data/            database, photos, thumbnails (created on first run)
```
