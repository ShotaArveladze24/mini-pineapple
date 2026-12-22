#!/usr/bin/env python3
"""🏠 Home Organizer for Pineapple Hub: where is it? Items (objects and documents) with photos and details, kept in
places (rooms, furniture, drawers, boxes, nested as deep as needed) of one or more houses (GVA and TVK to start).
An item can be in several places, also in different houses.

    python3 app.py <data folder> <port> [--dev]     (listens on 127.0.0.1 only)

The data folder holds homeorg.db (SQLite), photos/ and thumbs/ (JPEG, made small in the browser) and .env (the hub's
shared secret). The whole household shares one inventory; every change records who made it (X-Hub-User/Name).
Standard library only, so it runs with the Pi's python3. --dev: answers without the hub (for tests on a PC).
"""
import base64
import hmac
import json
import re
import sqlite3
import sys
import threading
import unicodedata
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
MAX_BODY = 16 * 1024 * 1024          # one photo (big + small copy) as JSON/base64
MAX_PHOTO = 6 * 1024 * 1024
MAX_PHOTOS = 12                       # per item
FIRST_HOUSES = ("GVA", "TVK")
KINDS = ("object", "document")
NAME_MAX, TEXT_MAX = 120, 4000


class Problem(Exception):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code, self.status = code, status


def read_secret(folder: Path) -> str:
    try:
        text = (folder / ".env").read_text(encoding="utf-8")
    except OSError:
        return ""
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() == "HUB_SECRET":
            return value.strip().strip("'\"")
    return ""


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def fold(text: str) -> str:
    """Lower case without accents, for searching ("Perché" finds "perche")."""
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def clean(value, limit: int, required: bool = False, field: str = "name") -> str:
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(value or "")).strip()
    if required and not text:
        raise Problem(f"{field}_required")
    return text[:limit]


def tags_of(value) -> str:
    """'a, b,#c' or ['a','b'] → 'a, b, c' (unique, in order)."""
    parts = value if isinstance(value, list) else re.split(r"[,;\n]", str(value or ""))
    seen, out = set(), []
    for p in parts:
        t = clean(p, 40, field="tag").lstrip("#").strip()
        if t and fold(t) not in seen:
            seen.add(fold(t))
            out.append(t)
    return ", ".join(out[:20])


# ------------------------------------------------------------------ data

class Store:
    def __init__(self, folder: Path):
        self.folder = folder
        self.db = folder / "homeorg.db"
        self.photos = folder / "photos"
        self.thumbs = folder / "thumbs"
        self.photos.mkdir(parents=True, exist_ok=True)
        self.thumbs.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        with self.conn() as c:
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS houses (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                position INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS places (id INTEGER PRIMARY KEY AUTOINCREMENT,
                house_id INTEGER NOT NULL REFERENCES houses(id), parent_id INTEGER REFERENCES places(id),
                name TEXT NOT NULL, note TEXT NOT NULL DEFAULT '');
            CREATE INDEX IF NOT EXISTS places_house ON places (house_id);
            CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'object', details TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '',
                created_at TEXT, created_by TEXT, updated_at TEXT, updated_by TEXT);
            CREATE TABLE IF NOT EXISTS item_places (id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
                house_id INTEGER NOT NULL REFERENCES houses(id), place_id INTEGER REFERENCES places(id),
                quantity INTEGER NOT NULL DEFAULT 1, note TEXT NOT NULL DEFAULT '');
            CREATE INDEX IF NOT EXISTS item_places_item ON item_places (item_id);
            CREATE TABLE IF NOT EXISTS photos (id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
                position INTEGER NOT NULL DEFAULT 0, created_at TEXT);
            CREATE INDEX IF NOT EXISTS photos_item ON photos (item_id);
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            if not c.execute("SELECT 1 FROM settings WHERE key = 'seeded'").fetchone():
                for i, name in enumerate(FIRST_HOUSES):
                    c.execute("INSERT INTO houses (name, position) VALUES (?, ?)", (name, i))
                c.execute("INSERT INTO settings (key, value) VALUES ('seeded', '1')")

    def conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        return c

    # ---------- houses and places
    def state(self) -> dict:
        with self.conn() as c:
            houses = [dict(r) for r in c.execute("SELECT id, name, position FROM houses ORDER BY position, id")]
            places = [dict(r) for r in c.execute("SELECT id, house_id, parent_id, name, note FROM places")]
            counts = dict(c.execute("SELECT place_id, COUNT(DISTINCT item_id) FROM item_places "
                                    "WHERE place_id IS NOT NULL GROUP BY place_id").fetchall())
            hcounts = dict(c.execute("SELECT house_id, COUNT(DISTINCT item_id) FROM item_places "
                                     "GROUP BY house_id").fetchall())
            total = c.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        for p in places:
            p["items"] = counts.get(p["id"], 0)
        for h in houses:
            h["items"] = hcounts.get(h["id"], 0)
        places.sort(key=lambda p: (p["house_id"], fold(p["name"])))
        return {"houses": houses, "places": places, "total": total}

    def add_house(self, name: str) -> dict:
        name = clean(name, 40, True)
        with self.lock, self.conn() as c:
            if any(fold(r[0]) == fold(name) for r in c.execute("SELECT name FROM houses")):
                raise Problem("house_exists", 409)
            pos = c.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM houses").fetchone()[0]
            hid = c.execute("INSERT INTO houses (name, position) VALUES (?, ?)", (name, pos)).lastrowid
        return {"id": hid, "name": name}

    def rename_house(self, hid: int, name: str) -> None:
        name = clean(name, 40, True)
        with self.lock, self.conn() as c:
            if any(fold(r[0]) == fold(name) for r in c.execute("SELECT name FROM houses WHERE id != ?", (hid,))):
                raise Problem("house_exists", 409)
            if not c.execute("UPDATE houses SET name = ? WHERE id = ?", (name, hid)).rowcount:
                raise Problem("not_found", 404)

    def delete_house(self, hid: int) -> None:
        with self.lock, self.conn() as c:
            if not c.execute("SELECT 1 FROM houses WHERE id = ?", (hid,)).fetchone():
                raise Problem("not_found", 404)
            if c.execute("SELECT 1 FROM item_places WHERE house_id = ?", (hid,)).fetchone():
                raise Problem("house_not_empty", 409)
            c.execute("DELETE FROM places WHERE house_id = ?", (hid,))
            c.execute("DELETE FROM houses WHERE id = ?", (hid,))

    def _place(self, c, pid: int):
        return c.execute("SELECT * FROM places WHERE id = ?", (pid,)).fetchone()

    def add_place(self, house_id: int, parent_id, name: str, note: str = "") -> dict:
        name = clean(name, NAME_MAX, True)
        with self.lock, self.conn() as c:
            if not c.execute("SELECT 1 FROM houses WHERE id = ?", (house_id,)).fetchone():
                raise Problem("not_found", 404)
            if parent_id:
                parent = self._place(c, parent_id)
                if not parent or parent["house_id"] != house_id:
                    raise Problem("bad_parent")
            same = c.execute("SELECT id FROM places WHERE house_id = ? AND parent_id IS ? AND name = ? COLLATE NOCASE",
                             (house_id, parent_id or None, name)).fetchone()
            if same:  # already there: use it
                return {"id": same[0], "name": name, "house_id": house_id, "parent_id": parent_id or None}
            pid = c.execute("INSERT INTO places (house_id, parent_id, name, note) VALUES (?, ?, ?, ?)",
                            (house_id, parent_id or None, name, clean(note, TEXT_MAX))).lastrowid
        return {"id": pid, "name": name, "house_id": house_id, "parent_id": parent_id or None}

    def update_place(self, pid: int, body: dict) -> None:
        with self.lock, self.conn() as c:
            p = self._place(c, pid)
            if not p:
                raise Problem("not_found", 404)
            name = clean(body.get("name", p["name"]), NAME_MAX, True)
            note = clean(body.get("note", p["note"]), TEXT_MAX)
            parent_id = body.get("parent_id", p["parent_id"]) or None
            if parent_id:
                parent = self._place(c, parent_id)
                if not parent or parent["house_id"] != p["house_id"]:
                    raise Problem("bad_parent")
                walk = parent_id  # a place cannot go inside itself or one of its own places
                while walk:
                    if walk == pid:
                        raise Problem("bad_parent")
                    walk = c.execute("SELECT parent_id FROM places WHERE id = ?", (walk,)).fetchone()[0]
            c.execute("UPDATE places SET name = ?, note = ?, parent_id = ? WHERE id = ?", (name, note, parent_id, pid))

    def delete_place(self, pid: int) -> None:
        """Only an empty place: no places inside it and no items in it."""
        with self.lock, self.conn() as c:
            if not self._place(c, pid):
                raise Problem("not_found", 404)
            if c.execute("SELECT 1 FROM places WHERE parent_id = ?", (pid,)).fetchone():
                raise Problem("place_has_places", 409)
            if c.execute("SELECT 1 FROM item_places WHERE place_id = ?", (pid,)).fetchone():
                raise Problem("place_has_items", 409)
            c.execute("DELETE FROM places WHERE id = ?", (pid,))

    # ---------- items
    def _locations(self, c, body_locations) -> list[tuple]:
        if not isinstance(body_locations, list) or not body_locations:
            raise Problem("location_required")
        out = []
        for loc in body_locations[:30]:
            if not isinstance(loc, dict):
                raise Problem("bad_request")
            try:
                hid = int(loc.get("house_id") or 0)
                pid = int(loc.get("place_id") or 0) or None
                qty = max(1, min(100000, int(loc.get("quantity") or 1)))
            except (TypeError, ValueError):
                raise Problem("bad_request") from None
            if not c.execute("SELECT 1 FROM houses WHERE id = ?", (hid,)).fetchone():
                raise Problem("location_required")
            if pid:
                p = self._place(c, pid)
                if not p or p["house_id"] != hid:
                    raise Problem("bad_place")
            out.append((hid, pid, qty, clean(loc.get("note"), 300)))
        return out

    def save_item(self, body: dict, who: str, item_id: int | None = None) -> int:
        name = clean(body.get("name"), NAME_MAX, True)
        kind = body.get("kind") if body.get("kind") in KINDS else "object"
        details = clean(body.get("details"), TEXT_MAX)
        tags = tags_of(body.get("tags"))
        with self.lock, self.conn() as c:
            locs = self._locations(c, body.get("locations"))
            if item_id is None:
                item_id = c.execute("INSERT INTO items (name, kind, details, tags, created_at, created_by, updated_at, "
                                    "updated_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                    (name, kind, details, tags, now(), who, now(), who)).lastrowid
            else:
                if not c.execute("UPDATE items SET name = ?, kind = ?, details = ?, tags = ?, updated_at = ?, "
                                 "updated_by = ? WHERE id = ?",
                                 (name, kind, details, tags, now(), who, item_id)).rowcount:
                    raise Problem("not_found", 404)
                c.execute("DELETE FROM item_places WHERE item_id = ?", (item_id,))
            c.executemany("INSERT INTO item_places (item_id, house_id, place_id, quantity, note) VALUES (?, ?, ?, ?, ?)",
                          [(item_id, *loc) for loc in locs])
        return item_id

    def delete_item(self, item_id: int) -> None:
        with self.lock, self.conn() as c:
            photos = [r[0] for r in c.execute("SELECT id FROM photos WHERE item_id = ?", (item_id,))]
            if not c.execute("DELETE FROM items WHERE id = ?", (item_id,)).rowcount:
                raise Problem("not_found", 404)
        for ph in photos:
            self._unlink(ph)

    def _paths(self, c) -> tuple[dict, dict]:
        houses = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM houses")}
        places = {r["id"]: dict(r) for r in c.execute("SELECT id, house_id, parent_id, name FROM places")}

        def path(pid):
            names, seen = [], set()
            while pid and pid in places and pid not in seen:
                seen.add(pid)
                names.append(places[pid]["name"])
                pid = places[pid]["parent_id"]
            return list(reversed(names))
        return houses, {pid: path(pid) for pid in places}

    def items(self, q: str = "", house: int = 0, kind: str = "", place: int = 0, item_id: int = 0) -> list[dict]:
        with self.conn() as c:
            houses, paths = self._paths(c)
            rows = c.execute("SELECT * FROM items" + (" WHERE id = ?" if item_id else ""),
                             (item_id,) if item_id else ()).fetchall()
            locs, photos = {}, {}
            for r in c.execute("SELECT * FROM item_places ORDER BY id"):
                locs.setdefault(r["item_id"], []).append(dict(r))
            for r in c.execute("SELECT id, item_id FROM photos ORDER BY position, id"):
                photos.setdefault(r["item_id"], []).append(r["id"])
            children = {}
            for r in c.execute("SELECT id, parent_id FROM places"):
                children.setdefault(r["parent_id"], []).append(r["id"])
        inside = set()
        if place:  # the place and every place inside it
            todo = [place]
            while todo:
                p = todo.pop()
                if p not in inside:
                    inside.add(p)
                    todo += children.get(p, [])
        words = fold(q).split()
        out = []
        for r in rows:
            item = dict(r)
            item["locations"] = [{
                "house_id": loc["house_id"], "house": houses.get(loc["house_id"], "?"), "place_id": loc["place_id"],
                "path": paths.get(loc["place_id"], []) if loc["place_id"] else [],
                "quantity": loc["quantity"], "note": loc["note"]} for loc in locs.get(item["id"], [])]
            item["photos"] = photos.get(item["id"], [])
            if house and not any(loc["house_id"] == house for loc in item["locations"]):
                continue
            if kind in KINDS and item["kind"] != kind:
                continue
            if place and not any(loc["place_id"] in inside for loc in item["locations"]):
                continue
            if words:
                hay = fold(" ".join([item["name"], item["details"], item["tags"]]
                                    + [" ".join([loc["house"], *loc["path"], loc["note"]]) for loc in item["locations"]]))
                if not all(w in hay for w in words):
                    continue
                item["_score"] = sum(3 if w in fold(item["name"]) else 1 for w in words)
            out.append(item)
        out.sort(key=lambda i: (-i.get("_score", 0), fold(i["name"])) if words else fold(i["name"]))
        for i in out:
            i.pop("_score", None)
        return out

    # ---------- photos
    def add_photo(self, item_id: int, big: bytes, small: bytes) -> int:
        for data in (big, small):
            if not data.startswith(b"\xff\xd8\xff") or len(data) > MAX_PHOTO:
                raise Problem("bad_photo")
        with self.lock, self.conn() as c:
            if not c.execute("SELECT 1 FROM items WHERE id = ?", (item_id,)).fetchone():
                raise Problem("not_found", 404)
            if c.execute("SELECT COUNT(*) FROM photos WHERE item_id = ?", (item_id,)).fetchone()[0] >= MAX_PHOTOS:
                raise Problem("too_many_photos", 409)
            pos = c.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM photos WHERE item_id = ?",
                            (item_id,)).fetchone()[0]
            pid = c.execute("INSERT INTO photos (item_id, position, created_at) VALUES (?, ?, ?)",
                            (item_id, pos, now())).lastrowid
        (self.photos / f"{pid}.jpg").write_bytes(big)
        (self.thumbs / f"{pid}.jpg").write_bytes(small)
        return pid

    def delete_photo(self, photo_id: int) -> None:
        with self.lock, self.conn() as c:
            if not c.execute("DELETE FROM photos WHERE id = ?", (photo_id,)).rowcount:
                raise Problem("not_found", 404)
        self._unlink(photo_id)

    def first_photo(self, item_id: int, photo_id: int) -> None:
        """Make a photo the item's main one (shown in the list)."""
        with self.lock, self.conn() as c:
            if not c.execute("SELECT 1 FROM photos WHERE id = ? AND item_id = ?", (photo_id, item_id)).fetchone():
                raise Problem("not_found", 404)
            low = c.execute("SELECT MIN(position) FROM photos WHERE item_id = ?", (item_id,)).fetchone()[0]
            c.execute("UPDATE photos SET position = ? WHERE id = ?", (low - 1, photo_id))

    def _unlink(self, photo_id: int) -> None:
        for d in (self.photos, self.thumbs):
            (d / f"{photo_id}.jpg").unlink(missing_ok=True)

    def photo_file(self, photo_id: int, small: bool) -> Path | None:
        f = (self.thumbs if small else self.photos) / f"{int(photo_id)}.jpg"
        return f if f.is_file() else None


# ------------------------------------------------------------------ web

ROUTE = re.compile(r"^/api/(houses|places|items|photos)(?:/(\d+))?(?:/(photos|first))?$")


def make_handler(folder: Path, store: Store, dev: bool = False):
    cache = {"mtime": None, "secret": ""}

    def secret() -> str:
        try:
            mtime = (folder / ".env").stat().st_mtime
        except OSError:
            mtime = None
        if mtime != cache["mtime"]:
            cache.update(mtime=mtime, secret=read_secret(folder))
        return cache["secret"]

    class Handler(BaseHTTPRequestHandler):
        server_version = "HomeOrganizer"
        sys_version = ""
        timeout = 120

        def _send(self, status: int, body: bytes, ctype: str, cache_control: str = "no-store") -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache_control)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, data, status: int = 200) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _allowed(self) -> bool:
            expected = secret()
            if not expected:
                return dev
            return hmac.compare_digest(self.headers.get("X-Hub-Secret", "").encode(), expected.encode())

        def _who(self) -> str:
            name = unquote(self.headers.get("X-Hub-Name") or "").strip()[:60]
            return name or (self.headers.get("X-Hub-User") or "").strip()[:30] or ("dev" if dev else "?")

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise Problem("too_big", 413)
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                raise Problem("bad_request") from None
            if not isinstance(data, dict):
                raise Problem("bad_request")
            return data

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            url = urlparse(self.path)
            if url.path == "/health":
                return self._send(200, b"ok", "text/plain")
            if not self._allowed():
                return self._send(403, b"Open this app from Pineapple Hub.", "text/plain; charset=utf-8")
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                if url.path in ("/", "/index.html"):
                    return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8",
                                      "no-cache")
                if url.path == "/favicon.ico":
                    icon = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
                            "<text y='.9em' font-size='90'>🏠</text></svg>")
                    return self._send(200, icon.encode(), "image/svg+xml", "max-age=86400")
                m = re.fullmatch(r"/(photos|thumbs)/(\d+)\.jpg", url.path)
                if m:
                    f = store.photo_file(int(m.group(2)), m.group(1) == "thumbs")
                    if not f:
                        return self._send(404, b"not found", "text/plain")
                    return self._send(200, f.read_bytes(), "image/jpeg", "private, max-age=31536000, immutable")
                if url.path == "/api/state":
                    return self._json(store.state())
                if url.path == "/api/items":
                    return self._json({"items": store.items(q.get("q", ""), int(q.get("house") or 0),
                                                            q.get("kind", ""), int(q.get("place") or 0))})
                m = ROUTE.match(url.path)
                if m and m.group(1) == "items" and m.group(2) and not m.group(3):
                    found = store.items(item_id=int(m.group(2)))
                    return self._json(found[0]) if found else self._json({"error": "not_found"}, 404)
                return self._json({"error": "not_found"}, 404)
            except Problem as e:
                return self._json({"error": e.code}, e.status)
            except ValueError:
                return self._json({"error": "bad_request"}, 400)

        def _write(self, method: str) -> None:
            if not self._allowed():
                return self._send(403, b"Open this app from Pineapple Hub.", "text/plain; charset=utf-8")
            m = ROUTE.match(urlparse(self.path).path)
            if not m:
                return self._json({"error": "not_found"}, 404)
            what, ident, sub = m.group(1), int(m.group(2) or 0), m.group(3)
            try:
                body = self._body()
                if what == "houses" and method == "POST" and not ident:
                    return self._json(store.add_house(body.get("name")), 201)
                if what == "houses" and method == "PUT" and ident:
                    store.rename_house(ident, body.get("name"))
                    return self._json({"ok": True})
                if what == "houses" and method == "DELETE" and ident:
                    store.delete_house(ident)
                    return self._json({"ok": True})
                if what == "places" and method == "POST" and not ident:
                    return self._json(store.add_place(int(body.get("house_id") or 0), int(body.get("parent_id") or 0),
                                                      body.get("name"), body.get("note", "")), 201)
                if what == "places" and method == "PUT" and ident:
                    if "parent_id" in body:
                        body["parent_id"] = int(body["parent_id"] or 0)
                    store.update_place(ident, body)
                    return self._json({"ok": True})
                if what == "places" and method == "DELETE" and ident:
                    store.delete_place(ident)
                    return self._json({"ok": True})
                if what == "items" and method == "POST" and not ident:
                    return self._json({"id": store.save_item(body, self._who())}, 201)
                if what == "items" and method == "PUT" and ident and not sub:
                    store.save_item(body, self._who(), ident)
                    return self._json({"id": ident})
                if what == "items" and method == "DELETE" and ident and not sub:
                    store.delete_item(ident)
                    return self._json({"ok": True})
                if what == "items" and method == "POST" and ident and sub == "photos":
                    try:
                        big = base64.b64decode(body.get("big") or "", validate=True)
                        small = base64.b64decode(body.get("small") or "", validate=True)
                    except ValueError:
                        raise Problem("bad_photo") from None
                    return self._json({"id": store.add_photo(ident, big, small)}, 201)
                if what == "items" and method == "POST" and ident and sub == "first":
                    store.first_photo(ident, int(body.get("photo_id") or 0))
                    return self._json({"ok": True})
                if what == "photos" and method == "DELETE" and ident:
                    store.delete_photo(ident)
                    return self._json({"ok": True})
                return self._json({"error": "not_found"}, 404)
            except Problem as e:
                return self._json({"error": e.code}, e.status)
            except (ValueError, TypeError):
                return self._json({"error": "bad_request"}, 400)

        def do_POST(self) -> None:
            self._write("POST")

        def do_PUT(self) -> None:
            self._write("PUT")

        def do_DELETE(self) -> None:
            self._write("DELETE")

        def log_message(self, fmt, *args):  # errors only
            if len(args) > 1 and str(args[1])[:1] == "5":
                super().log_message(fmt, *args)

    return Handler


def main(argv: list[str]) -> None:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 2:
        sys.exit("usage: app.py <data folder> <port> [--dev]")
    folder, port = Path(args[0]).expanduser().resolve(), int(args[1])
    folder.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(folder, Store(folder), "--dev" in argv))
    server.daemon_threads = True
    print(f"Home Organizer on http://127.0.0.1:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main(sys.argv[1:])
