# 🚌 TPG Journey

**🚌 TPG Journey**, in the hub's **🧰 Tools** folder, shows live TPG (Geneva buses and trams) departures for your
own journeys and works out the best connection.

## A journey

A journey is the stop where you start, the stops where you change (0 to 3) and where you go, for example
*Cornavin → Bel-Air → Plainpalais*. Make one with **＋ New journey**:

- Search each stop by name and pick it from the list.
- Under each stop, the page lists the lines that leave it **towards the next stop of the journey, or towards a
  change node** (in the next 100 minutes). Tap the ones you take there; none chosen means all of them. The choice
  counts for every way out of that stop, through nodes too.
- **Minutes walking to the first stop**: departures you cannot reach in time are greyed and never proposed.
- **Minimum minutes to change** (2 by default): the time you need between getting off and the next departure.
- **⇄ Return journey** starts a new journey with the same stops reversed (pick its lines again, they differ).

## Change nodes

A change node is a stop where changing **might** help. Unlike the stops of a journey, a node is never required:
the planner tries it and uses it only when a way through it is better; otherwise it is ignored.

- **📍 Nodes** (at the top): your common nodes, up to 8, tried on **all** your journeys. Under each one you can
  choose the lines you take there (none chosen = all).
- **Optional nodes** in a journey: up to 6 more, for that journey only. **Also use my common nodes** (on by
  default) turns the common ones off for that journey.

Between each pair of journey stops the planner tries the straight way and every way through one node; on a journey
with no change stop of its own, two nodes in a row too (at most 10 nodes and 150 sequences per plan). A bus that
simply goes through a node is not a change. The ways are then compared all together: one that leaves later and
arrives no later wins, and on a tie the one with fewer changes. The best option says which nodes it goes through,
and how it compares with the best way **without nodes** ("Without nodes: 07:50 → 08:05 (+3 min)"). Under the
journey's stops, the page also shows the next departures at the nodes the options change at.

## 🤖 Automatic calculation

Off by default. It adds the connections of the Swiss route planner (`/v1/connections`, every line and walks
between stops, from the first stop to the last, through the journey's stops) to the options, compared with yours
in the same way; they are marked 🤖. A walk is shown with 🚶 and, at the start of a connection, counts in the time
to leave.

- **🤖 Calculate automatically** on a journey's page: for that look only (until you switch journey).
- **🤖 Always also calculate automatically** in the journey's settings: every time.

When the best option is 🤖, the page compares it with the best of your own ways ("With your lines: …").

Each person has their own journeys (up to 30). The chips at the top switch between them, and **✏️ Edit** changes or
deletes the one shown.

## What it shows

- **★ Best option**: the connection through all the stops that arrives first. If two connections arrive at the
  same time, it picks the one that leaves later, so you wait less. It shows when to leave home (with the walk),
  every line with its platform and time, the wait at each change, and the arrival time. If the vehicle you are on
  goes on as the next line of the journey, it says **stay on board**.
- **Options**: up to 4 connections in departure order (5 with nodes or 🤖); 📍 shows the nodes a connection
  changes at and 🤖 an automatic one. ★ marks the best and *fastest* the shortest trip; tap one
  for its details.
- **Next buses at each stop** (all but the last): the next 4 departures of the chosen lines that go to the next
  stop, with:
  - line and destination;
  - **platform** (the letter on the stop, e.g. "I" or "E"; orange when it changed);
  - expected time, with the timetable time crossed out and **+n′** when late;
  - minutes until it leaves;
  - when it arrives at the next stop.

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
- `/v1/connections` gives the 🤖 automatic connections (only when it is on).
- Each stop's departures (and each 🤖 search) are kept for 30 seconds and shared by everybody, so the source is
  asked at most every 30 seconds per stop, which is how often its live data changes. The stops and nodes of a plan
  are asked at the same time. A node that does not answer is left out of that plan.

When the source does not answer, the page says so and tries again on the next refresh.

## Files and access

`~/Webapp_PNC/tpg-journey/` (next to the hub) holds `.env` (`HUB_SECRET`, written by the hub) and
`tpgjourney.db` (the saved journeys and each person's common nodes). The app listens on 127.0.0.1:8015 and answers only requests carrying the
hub's secret. The Admin sees it; other people need it ticked in Admin → Access.

## Install and update (on the Pi)

```
cd ~/Webapp_PNC/mini-pineapple && git pull && bash deploy/tpgjourney/install.sh
```

No sudo, no venv: it installs the user service `tpg-journey` (`/usr/bin/python3 tpgjourney/app.py`) and checks that
it answers only to the hub. After a `git pull` that changes `tpgjourney/`: `systemctl --user restart tpg-journey`.

Tests (on any computer, no network): `python3 tpgjourney/tests/test_tpgjourney.py`.
