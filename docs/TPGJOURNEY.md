# 🚌 TPG Journey

**🚌 TPG Journey**, in the hub's **🧰 Tools** folder, shows live TPG (Geneva buses and trams) departures for your
own journeys and works out the best connection.

## A journey

A journey is the stop where you start, the stops where you change (0 to 3) and where you go, for example
*Cornavin → Bel-Air → Plainpalais*. Make one with **＋ New journey**:

- Search each stop by name and pick it from the list.
- Under each stop, the page lists the lines that leave it **towards the next stop of the journey** (in the next 100
  minutes). Tap the ones you use; none chosen means all of them.
- **Minutes walking to the first stop**: departures you cannot reach in time are greyed and never proposed.
- **Minimum minutes to change** (2 by default): the time you need between getting off and the next departure.
- **＋ Alternative stop to change at** (under each stop where you change): up to 2 other stops where you could change
  instead, for example *change at Bel-Air **or** at Rive*. Each alternative has its own lines. The lines of the stop
  before are then those that reach **any** of the alternatives.
- **⇄ Return journey** starts a new journey with the same stops reversed (pick its lines again, they differ).

Each person has their own journeys (up to 30). The chips at the top switch between them, and **✏️ Edit** changes or
deletes the one shown.

## What it shows

- **★ Best option**: the connection through all the stops that arrives first. If two connections arrive at the
  same time, it picks the one that leaves later, so you wait less. It shows when to leave home (with the walk),
  every line with its platform and time, the wait at each change, and the arrival time. If the vehicle you are on
  goes on as the next line of the journey, it says **stay on board**.
- **Routes compared** (only when a change point has alternatives): every way through the alternatives (*via Bel-Air*,
  *via Rive*, …), each with its best connection, its lines and trip time. ★ marks the route of the best option; the
  others show how many minutes later they arrive, or *no connection*.
- **Options**: up to 4 connections (6 when there are alternatives, from every route, each saying which way it goes) in departure order. ★ marks the best and *fastest* the shortest trip; tap one
  for its details.
- **Next buses at each stop** (all but the last, alternatives included): the next 4 departures of the chosen lines
  that go to the next stop (or one of its alternatives), with:
  - line and destination;
  - **platform** (the letter on the stop, e.g. "I" or "E"; orange when it changed);
  - expected time, with the timetable time crossed out and **+n′** when late;
  - minutes until it leaves;
  - when it arrives at the next stop (the first of the alternatives it reaches).

The page refreshes every 30 seconds while it is open. It is in Italian or English, following the phone's language.

## Where the times come from

TPG's own open-data portal (opendata.tpg.ch) now offers only static data (stops, ridership). Its old live API
(`GetNextDepartures`) is gone. The live times of TPG, with delays and platforms, are published on the Swiss public
transport open data platform. TPG Journey reads them through [transport.opendata.ch](https://transport.opendata.ch)
(free, no key).

- `/v1/locations` finds the stops.
- `/v1/stationboard` gives each stop's departures. It is asked only for the fields used, in pages of 100, up to
  about 100 minutes ahead. Each departure includes the times at every later stop, so the app knows which
  departures reach the next stop and when.
- Each stop's departures are kept for 25 seconds and shared by everybody, so the source is asked at most about
  every 25 seconds per stop.

When the source does not answer, the page says so and tries again on the next refresh.

## Files and access

`~/Webapp_PNC/tpg-journey/` (next to the hub) holds `.env` (`HUB_SECRET`, written by the hub) and
`tpgjourney.db` (the saved journeys). The app listens on 127.0.0.1:8015 and answers only requests carrying the
hub's secret. The Admin sees it; other people need it ticked in Admin → Access.

## Install and update (on the Pi)

```
cd ~/Webapp_PNC/mini-pineapple && git pull && bash deploy/tpgjourney/install.sh
```

No sudo, no venv: it installs the user service `tpg-journey` (`/usr/bin/python3 tpgjourney/app.py`) and checks that
it answers only to the hub. After a `git pull` that changes `tpgjourney/`: `systemctl --user restart tpg-journey`.

Tests (on any computer, no network): `python3 tpgjourney/tests/test_tpgjourney.py`.
