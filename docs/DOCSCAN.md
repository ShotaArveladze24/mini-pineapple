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

All the photos of one go become one PDF, in the order shown (◀ ▶ to move them, ↻ to turn them, ✕ to drop one). Up to
30 photos, 30 MB each; JPEG, PNG, WebP and iPhone HEIC are accepted.

**✂️ Crop by hand**: if the automatic crop gets a page wrong, tap ✂️ on it. The photo opens with four dots on the corners
the Pi found; drag them onto the corners of the sheet and tap "Applica". The card then shows the chosen outline.
"⬜ Tutta la foto" keeps the whole photo; "↺ Automatico" goes back to the automatic crop.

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

## Merging and compressing PDFs you already have

**📑 Unisci PDF** (on the Scan tab and in the Library) takes PDFs from the phone or computer (bills, statements, PDFs from other apps):

- the list shows them in order: **▲ ▼** move one, **✕** removes it, **➕ Aggiungi PDF** adds more;
- **Compressione**: *Nessuna* only joins them (nothing is re-encoded), *Piccola / Media / Alta* make the pictures inside
  lighter (100 / 150 / 200 dpi). Text stays real text, so it stays sharp and searchable;
- **Aspetto**: original colours or grey;
- title and tags, then **Unisci e comprimi** (or **Comprimi** for a single PDF). It shows the size before and after.

The result is a normal document in the Library: pages, details, sharing and "make lighter" all work on it.
PDFs locked with a password are refused (open them, save them without the password, and try again); ones locked with
an empty password, as some banks send them, are opened. Up to 30 PDFs of 60 MB each. On the Pi the compressing is
done by Ghostscript and the thumbnails by pdftoppm (both come with Raspberry Pi OS); without them DocScan re-encodes
the pictures itself and shows a plain sheet as thumbnail.

## Changing a saved PDF

In the Library, **📄 Pagine** opens the page editor:

- **↺ ↻** turn a page, **◀ ▶** move it, **✕** remove it, then **Salva le modifiche**. These changes never re-compress the
  pictures, so nothing is lost;
- **➕ Aggiungi pagine**: new photos (camera or gallery) go at the end, cropped and with the document's look and quality;
- **Rendi più leggero**: re-compresses every page at a smaller quality and/or in grey or black & white, for e-mail or
  WhatsApp. It says the size before and after, and never makes a file heavier.

**✎ Dettagli** changes title, tags, notes and position. Tick two or more documents and **🔗 Unisci in un PDF** makes
one new PDF with all their pages (oldest first) and all their tags; the originals stay.

## Sharing (WhatsApp and other apps)

**📤 Condividi** sends the PDF file itself to another app. On a phone it opens the phone's share menu: choose WhatsApp
(or Telegram, e-mail, Drive…) and the contact. Some phones need one more tap: the page then shows "📤 Condividi ora".
This needs the hub's https address (the Tailscale one), which is what people normally use. On a computer, where browsers
can't hand files to other apps, it offers to download the PDF and to open WhatsApp Web, where you attach it.

## When something goes wrong

The message says what happened, and a grey "Details" line underneath says exactly what the Pi received (HTTP status,
error code, how many files and bytes arrived): send that line when reporting a problem. The same is written to
`~/Webapp_PNC/docscan/data/errors.log`. The page also notices when the Pi has a newer version and reloads itself once.

## Downloading

- one PDF: 👁 Apri (opens it in the browser) or ⬇ Scarica;
- many: tick them and "Scarica selezionati (ZIP)", or "Scarica tutti (ZIP)" for everything the search shows.

## People

DocScan is in the hub's **🧰 Tools** folder. Each person who has access (Admin → Access) has their own documents; nobody sees
anyone else's. The Admin without a linked Telegram account has their own set too.

## Install and update (on the Pi)

```
cd ~/Webapp_PNC/mini-pineapple && git pull && bash deploy/docscan/install.sh
```

No sudo needed. The script makes `~/Webapp_PNC/docscan` (with a Python venv: Pillow, OpenCV, pypdf), lets the hub register the
app, installs the user service `docscan` (127.0.0.1:8010, reachable only through the hub) and restarts the hub.

Where things are:

| What | Where |
|---|---|
| Code | `~/Webapp_PNC/mini-pineapple/docscan/` |
| PDFs | `~/Webapp_PNC/docscan/data/files/<person>/` (`tg-<Telegram id>`, `tg-0` for the Admin) |
| List, tags, notes, positions | `~/Webapp_PNC/docscan/data/docscan.db` (SQLite) |
| Thumbnails | `~/Webapp_PNC/docscan/data/thumbs/` |
| Problems (uploads that failed on the phone, photos that never arrived, server errors) | `~/Webapp_PNC/docscan/data/errors.log` (and `errors.log.1`) |
| Logs | `journalctl _SYSTEMD_USER_UNIT=docscan.service -n 50` |

To back up the documents, copy `~/Webapp_PNC/docscan/data`. One document at a time is processed, so the Pi's other apps stay
responsive; a 5-page document takes a few seconds.

## Running on a PC (for testing)

```
cd docscan
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # Linux/macOS: .venv/bin/pip
.venv/Scripts/python app.py ../data/docscan-test 8010
```

Without a `HUB_SECRET` in `<folder>/.env`, everything belongs to one local user. Tests: `pip install pytest httpx`,
then `python -m pytest docscan/tests`.
