# 🏠 Home Organizer ("Dove l'ho messo?")

Tells where things are kept. A thing (**item**) is an object or a document, with photos, details and tags. Every
item is classified on **three levels: House › Room › Place**, all three required:

- **House**: GVA and TVK are there from the start; more in 🗂 Posti → ＋ Casa.
- **Room**: Cucina, Camera, Cantina, Garage…
- **Place**: where in the room: a piece of furniture, a drawer, a box, a shelf (Armadio, Cassetto comodino…).

Rooms and places are made in 🗂 Posti, or on the way while saving an item ("➕ Nuova stanza…", "➕ Nuovo posto…" in
the lists). A place can be moved to another room, also of another house: its items move with it.

- **An item in many places**: "＋ Un altro posto" adds a row; each row has house, room, place, a quantity and a note
  (e.g. "blue box, top right"). So the drill can be in GVA › Garage › Scaffale and in TVK › Cantina › Rastrelliera ×2.
- **Photos**: 📷 opens the phone's camera, 🖼 picks from the gallery (several at once). The browser makes them
  small before upload (1600 px and a 360 px thumbnail, JPEG). Up to 12 per item; ★ makes one the main photo.
- **Search** looks in names, details, tags, house and place names and notes, without caring about accents or case.
  Filters: house (remembered on the phone), then room, and objects/documents. Tap a room or a place in 🗂 Posti (or
  "What else is here" on an item) to list what is in it.
- The whole household shares one inventory. Each item records who added and last changed it (the hub's name).
- A place can be deleted only when no item is in it; a room only when it has no places and no items; a house only
  when no item is in it.
- The first version (2026-12-22) let places nest freely. Its database is converted once, when the app starts: a top
  place becomes a room, a place below it becomes a place of that room named with its path ("Armadio › Cassetto 2").
  A location that had only a room, or only a house, shows "⚠ da completare" until it is edited.

Italian or English, from the phone's language.

## Install, update

Auto-update installs it once (task `deploy/autoupdate/tasks/2026-12-22-install-homeorg.sh`) and restarts it when
`homeorg/` changes. By hand, on the Pi:

    bash ~/Webapp_PNC/mini-pineapple/deploy/homeorg/install.sh

| What | Where |
|---|---|
| Code | `homeorg/` in this repo (Python standard library, no venv) |
| Data | `~/Webapp_PNC/home-organizer/`: `homeorg.db` (SQLite), `photos/`, `thumbs/`, `.env` (hub secret) |
| Service | user unit `home-organizer` → `127.0.0.1:8019`, only through the hub |
| Hub | 🧰 Tools → 🏠 Home Organizer; others than the Admin need it ticked in Admin → Access |

Logs: `journalctl --user -u home-organizer -n 50`. Back up the whole `home-organizer` folder (database and photos
together). Tests: `python3 homeorg/tests/test_homeorg.py`.
