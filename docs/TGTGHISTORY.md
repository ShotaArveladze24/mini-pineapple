# 🛍️ TGTG History

**🛍️ TGTG History**, in the hub's **📁 Other** folder, lists the Too Good To Go notifications that the tgtg
scanner (`~/tgtg`, [Der-Henning/tgtg](https://github.com/Der-Henning/tgtg)) sent on Telegram, newest first, grouped
by day:

- the offer's name (shop and bag), how many were available, the price and the pickup time;
- an **Open in Too Good To Go** button that opens that exact offer in the app (or on the web);
- the full message that was sent, under "Message sent";
- reservations ("reserved for 5 minutes") marked in orange;
- search (shop or text), a shop filter with how many notifications each shop had, a period filter (today, 7 or
  30 days) and an offers / reservations filter;
- counts for today, the last 7 days and in total. The list refreshes every minute; 100 at a time, then
  **Show more**.

The page is in Italian or English, following the phone's language.

## Where the data comes from

The tgtg scanner records each notification it sends (its `tgtg_scanner/sent_log.py`, added in the tgtg folder) in
the SQLite database `~/tgtg-data/sent_notifications.db`, keeping a year. TGTG History only **reads** that
database (it opens it read-only) and never changes it. The tgtg project's own small page (system service
`tgtg-notifications-web`, port 8091) reads the same database and is not needed by this app.

## Access

Only through the hub: the app listens on 127.0.0.1:8013 and answers only requests carrying the hub's secret. The
Admin sees it; other people need it ticked in Admin → Access.

## Install and update (on the Pi)

```
cd ~/Webapp_PNC/mini-pineapple && git pull && bash deploy/tgtghistory/install.sh
```

No sudo. The script:

- creates `~/Webapp_PNC/tgtg-history` (it only holds `.env`, where the hub writes the shared secret) and lets the
  hub register the app in 📁 Other;
- installs the user service `tgtg-history`: `/usr/bin/python3 tgtghistory/app.py` (standard library only, no
  venv) on 127.0.0.1:8013, reading `~/tgtg-data/sent_notifications.db` (another file:
  `TGTG_SENT_DB=/path/to.db bash deploy/tgtghistory/install.sh`);
- checks that it answers, refuses requests without the hub's secret and listens on 127.0.0.1 only.

After a `git pull` that changes `tgtghistory/`, restart it: `systemctl --user restart tgtg-history`.

Tests (on any computer): `python3 tgtghistory/tests/test_tgtghistory.py`.
