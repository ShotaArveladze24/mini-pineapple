# 📄 DocScan

Take photos of documents (receipts, bills, letters, forms) with your phone; the Pi turns them into a small PDF and
keeps it. Every PDF can be opened or downloaded again at any time from the **Archivio** (Library) tab.

What happens to each photo, on the Pi:

1. turned the right way up (as the phone saved it), plus any turn you added with ↻;
2. **sheet found and straightened** (OpenCV): the desk around the paper is cut away and a sheet photographed at an
   angle becomes a flat rectangle. Untick "Ritaglia e raddrizza" if a page gets cut wrongly;
3. the chosen look: **Colori**, **Grigi** (the default, good for most papers) or **Bianco e nero** (text only, smallest
   files, shadows removed);
4. **resized** to an A4 page and **JPEG-compressed**:

   | Quality | Page (long side) | About | Typical page |
   |---|---|---|---|
   | Piccola | 1170 px | 100 dpi | 40–120 KB |
   | Media (default) | 1754 px | 150 dpi | 80–250 KB |
   | Alta | 2339 px | 200 dpi | 150–500 KB |

All the photos of one go become one PDF, in the order shown (◀ ▶ to move them, ✕ to drop one). Up to 30 photos, 30 MB
each; JPEG, PNG, WebP and iPhone HEIC are accepted.

## File names and details

The file name is the time the PDF was made, plus the title if you give one:
`2026-12-12_14-53-31.pdf` or `2026-12-12_14-53-31_bolletta-luce.pdf`. Changing the title later renames the file and
keeps the timestamp.

Optional details, all searchable in the Library and editable later (✎):

- **Etichette** (tags), comma-separated; tap a tag to filter the Library by it;
- **Note**;
- **Posizione**: "📍 Usa la mia posizione" asks the phone for its location; or type a place name; with neither, the
  GPS position saved in the first photo is used, if the camera saved one. The Library links it to OpenStreetMap.

Title, tags, notes and position are also written inside the PDF (Title, Subject and Keywords), so they travel with
the file.

## Downloading

- one PDF: 👁 Apri (opens it in the browser) or ⬇ Scarica;
- many: tick them and "Scarica selezionati (ZIP)", or "Scarica tutti (ZIP)" for everything the search shows.

## People

DocScan is on the hub's main page. Each person who has access (Admin → Access) has their own documents; nobody sees
anyone else's. The Admin without a linked Telegram account has their own set too.

## Install and update (on the Pi)

```
cd ~/mini-pineapple && git pull && bash deploy/docscan/install.sh
```

No sudo needed. The script makes `~/docscan` (with a Python venv: Pillow, OpenCV, pypdf), lets the hub register the
app, installs the user service `docscan` (127.0.0.1:8010, reachable only through the hub) and restarts the hub.

Where things are:

| What | Where |
|---|---|
| Code | `~/mini-pineapple/docscan/` |
| PDFs | `~/docscan/data/files/<person>/` (`tg-<Telegram id>`, `tg-0` for the Admin) |
| List, tags, notes, positions | `~/docscan/data/docscan.db` (SQLite) |
| Thumbnails | `~/docscan/data/thumbs/` |
| Logs | `journalctl _SYSTEMD_USER_UNIT=docscan.service -n 50` |

To back up the documents, copy `~/docscan/data`. One document at a time is processed, so the Pi's other apps stay
responsive; a 5-page document takes a few seconds.

## Running on a PC (for testing)

```
cd docscan
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # Linux/macOS: .venv/bin/pip
.venv/Scripts/python app.py ../data/docscan-test 8010
```

Without a `HUB_SECRET` in `<folder>/.env`, everything belongs to one local user. Tests: `pip install pytest httpx`,
then `python -m pytest docscan/tests`.
