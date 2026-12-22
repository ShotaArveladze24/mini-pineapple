# 🏠 Home Organizer ("Dove l'ho messo?")

Tells where things are kept. A thing (**item**) is an object or a document, with photos, details and tags, kept in
one or more **places** of one or more **houses**. GVA and TVK are there from the start; more houses can be added
in 🗂 Posti → ＋ Casa.

- **Places** are a tree, as deep as you need: room › furniture › drawer › box. Make them in 🗂 Posti, or on the way
  while saving an item ("➕ Nuovo posto…" in the place list makes it inside the place chosen).
- **An item in many places**: "＋ Un altro posto" adds a row; each row has a house, a place (or just "somewhere in
  the house"), a quantity and a note (e.g. "blue box, top right"). So the drill can be in GVA › Garage and in
  TVK › Cantina ×2.
- **Photos**: 📷 opens the phone's camera, 🖼 picks from the gallery (several at once). The browser makes them
  small before upload (1600 px and a 360 px thumbnail, JPEG). Up to 12 per item; ★ makes one the main photo.
- **Search** looks in names, details, tags, house and place names and notes, without caring about accents or case.
  Filters: house (remembered on the phone) and objects/documents. Tap a place in 🗂 Posti to list what is in it and in
  every place inside it.
- The whole household shares one inventory. Each item records who added and last changed it (the hub's name).
- A place can be deleted only when empty (no items, no places inside); a house only when no item is in it.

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
