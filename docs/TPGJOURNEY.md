# 🚌 TPG Journey

**🚌 TPG Journey**, in the hub's **🧰 Tools** folder, shows live TPG (Geneva buses and trams) departures for your
own journeys and works out the best connection.

## A journey

A journey is the stop where you start, the stops where you change (0 to 3) and where you go, for example
*Cornavin → Bel-Air → Plainpalais*. Make one with **☰ → ＋ New journey**:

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

- **☰ → ⚙️ Settings · change nodes**: your common nodes, up to 8, tried on **all** your journeys. Under each one you can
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

Each person has their own journeys (up to 30). The top bar has three parts:

- **☰** (left) opens the menu: your saved journeys (tap one to see it; the one shown has a ●), each with its own
  **✏️** to change or delete it, **＋ New journey**, and at the bottom **⚙️ Settings · change nodes** and
  **🧭 Nearby stop**;
- in the middle, the name of the journey shown (tap it to come back to it from the editor, settings or compass);
- **🧭 Nearby** (right, always there): opens the compass; **✕** in its place closes it.

## A second departure or arrival stop

Under **Partenza** and **Arrivo** in the editor, **＋ Second departure stop** / **＋ Second arrival stop** add one more
stop you could leave from or arrive at (for example a stop a little further from home on another line):

- a second departure stop has its own **minutes walking to it** (the journey's minutes are for the first one);
- a second arrival stop has its own **minutes walking from it to where you go**, and so does the first arrival stop.

Every combination (up to 4: each departure stop with each arrival stop) is planned through the journey's change
stops and nodes. They are compared on when you must **leave home** and when you **get where you go** (walks
included): **Departure and arrival stops compared** lists each with its best connection, ★ on the best and
*+n min* on the others; the options say *from …* / *to …* when they use the second stop, and the next buses are
shown at the second departure stop and towards the second arrival stop too. 🤖 Automatic calculation uses the first
two stops only. **⇄ Return journey** keeps the second stops (swapped).

## 🧭 Nearby stop (the compass)

**🧭 Nearby** (top right) guides you on foot to the **platform (quai)** of a stop, not just to the stop: in
Geneva a stop's platforms can be 200 m apart (Bel-Air has 8, Cornavin 13). Tap **📍 Find the closest stop**: the
phone asks for the location (and, on iPhone, the compass). It then shows:

- two screens, **🧭 Compass** and **📏 Distance** (the phone remembers the last one):
  - **Compass**: the arrow points to the platform (hold the phone flat), with the distance and the minutes on foot;
    without a compass (some phones, computers) the arrow is drawn from north, with N at the top;
  - **Distance**: how far you are from the platform in **metres**, in large figures, updated as you walk, with
    *▼ n m closer* / *▲ n m farther* and *📍 You are at the stop* within 15 m;
- **which platform**: by default 🎯 the platform of **the next bus you can catch** there (so it may not be the
  nearest one); tap a platform chip, a departure or the next-bus card to be guided to another platform
  (**↺ next bus** goes back). Each chip shows the platform letter, its distance and the lines leaving from it;
- minutes on foot are **1 minute every 100 m** (rounded up), to each departure's own platform;
- **🚌 The next bus you can catch**, and the next 8 departures (all lines) with their platform and distance; those
  you would miss are greyed with the minutes needed;
- **Stops around you**, nearest first (by their nearest platform), with their platform letters: tap one;
- **🔎 Search a stop (even far away)**: choose any stop by name, then its platform; it stays (📌) until
  **✕ Nearby**, also when you come back later;
- **Use as departure** / **Use as arrival**: a new journey from (or to) that stop, with the walk filled in.

### Where the platforms come from

The national stop register (atlas), published every day by opentransportdata.swiss ("Zones and stop places",
free, no key), lists every platform with its letter, the same letter the live departures give, and its position.
The Pi downloads it once a day (23 MB, about a minute) and keeps the platforms of TPG and of the Geneva area in
`~/Webapp_PNC/tpg-journey/platforms.json` (about 1,100 stops, 2,600 platforms, 220 KB); the first download starts
when the app starts. Until it is there, the compass guides to the stop's position given by transport.opendata.ch.

The location stays on the phone and on the Pi: the stops around you are found on the Pi from that file; distances
and directions are worked out on the phone. (Without the file yet, the Pi asks transport.opendata.ch for the stops
around a point rounded to about 100 m.) GPS and compass stop when you leave the compass.

## What it shows

- **★ Best option**: the connection through all the stops that arrives first. If two connections arrive at the
  same time, it picks the one that leaves later, so you wait less. It shows when to leave home (with the walk),
  every line with its platform and time, the wait at each change, and the arrival time. If the vehicle you are on
  goes on as the next line of the journey, it says **stay on board**.
- **Options**: up to 4 connections in departure order (5 with nodes or 🤖); 📍 shows the nodes a connection
  changes at and 🤖 an automatic one. ★ marks the best and *fastest* the shortest trip.
  **Tap one and it takes the place at the top** (● Chosen option), with all its details and its compass;
  **↩ Back to the best** returns to the default. A chosen option stays there until it arrives, also after its bus has
  left and when the page is reopened, so it follows you along the way.
- **🧭 The compass of the option at the top** (the best or the chosen one) points to the **closest stop and platform
  of that connection**: its departure, one of its changes, or its arrival; no other stop counts. The distances to all
  of them are listed under it, and it moves on by itself as you travel. A stop where you stay on board is not a
  change. The first time tap **🧭 Turn on the compass** (or an option); then it starts by itself. The arrival platform
  is the one the same line leaves from in the same direction; when that is not known (a terminus, for example) it
  points to the nearest platform of that stop.
- **Next buses at each stop** (all but the last): the next 4 departures of the chosen lines that go to the next
  stop, with:
  - line and destination;
  - **platform** (the letter on the stop, e.g. "I" or "E"; orange when it changed);
  - expected time, with the timetable time crossed out and **+n′** when late;
  - minutes until it leaves;
  - when it arrives at the next stop.

The page refreshes every 30 seconds while it is open. It is in Italian, English or Spanish, following the phone's language unless you choose one in ☰ → 🌐 Language. It is the same choice as in the hub ([PLATFORM.md](PLATFORM.md)): it holds for every app, on all the person's devices, and does not change anybody else's.

**🧭 Compass for a journey.** In ✏️ Edit, tick "When I pick this journey, open the compass towards the departure straight away". Picking that journey in ☰ (or opening the app on it) then opens the compass aimed at its departure stop, counting only the lines chosen for the first leg, so the arrow leads to the platform of the next of those buses you can catch. 🧭 in the top bar does the same for that journey; ☰ → 🧭 Nearby stop is still the plain nearest-stop compass. On iPhone, Safari only lets the compass start from a tap, so a "🧭 Turn on the compass" button appears the first time; until then the arrow works from north.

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
