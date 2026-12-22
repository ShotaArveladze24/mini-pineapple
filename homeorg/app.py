#!/usr/bin/env python3
"""🏠 Home Organizer for Pineapple Hub: where is it? Items (objects and documents) with photos and details, each
classified on three levels: house (GVA and TVK to start) › room › place (furniture, drawer, box, shelf…).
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
    """Three levels, always: house › room › place (furniture, drawer, box, shelf…). Every item location names all
    three; an item can have several locations, also in different houses."""

    SCHEMA = [
        """CREATE TABLE IF NOT EXISTS houses (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            position INTEGER NOT NULL DEFAULT 0)""",
        """CREATE TABLE IF NOT EXISTS rooms (id INTEGER PRIMARY KEY AUTOINCREMENT,
            house_id INTEGER NOT NULL REFERENCES houses(id), name TEXT NOT NULL, note TEXT NOT NULL DEFAULT '')""",
        "CREATE INDEX IF NOT EXISTS rooms_house ON rooms (house_id)",
        """CREATE TABLE IF NOT EXISTS places (id INTEGER PRIMARY KEY AUTOINCREMENT,
            room_id INTEGER NOT NULL REFERENCES rooms(id), name TEXT NOT NULL, note TEXT NOT NULL DEFAULT '')""",
        "CREATE INDEX IF NOT EXISTS places_room ON places (room_id)",
        """CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'object', details TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '',
            created_at TEXT, created_by TEXT, updated_at TEXT, updated_by TEXT)""",
        # room_id/place_id are NULL only in locations kept from before the three levels: shown "to complete"
        """CREATE TABLE IF NOT EXISTS item_places (id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
            house_id INTEGER NOT NULL REFERENCES houses(id), room_id INTEGER REFERENCES rooms(id),
            place_id INTEGER REFERENCES places(id),
            quantity INTEGER NOT NULL DEFAULT 1, note TEXT NOT NULL DEFAULT '')""",
        "CREATE INDEX IF NOT EXISTS item_places_item ON item_places (item_id)",
        """CREATE TABLE IF NOT EXISTS photos (id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
            position INTEGER NOT NULL DEFAULT 0, created_at TEXT)""",
        "CREATE INDEX IF NOT EXISTS photos_item ON photos (item_id)",
        "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    ]

    def __init__(self, folder: Path):
        self.folder = folder
        self.db = folder / "homeorg.db"
        self.photos = folder / "photos"
        self.thumbs = folder / "thumbs"
        self.photos.mkdir(parents=True, exist_ok=True)
        self.thumbs.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        c = self.conn()
        try:
            c.execute("PRAGMA journal_mode=WAL")
            tree = "parent_id" in {r[1] for r in c.execute("PRAGMA table_info(places)")}
            if tree:
                c.execute("PRAGMA foreign_keys = OFF")  # tables are rebuilt; must be set outside the transaction
            c.execute("BEGIN")
            if tree:
                self._from_tree(c)
            for statement in self.SCHEMA:
                c.execute(statement)
            if not c.execute("SELECT 1 FROM settings WHERE key = 'seeded'").fetchone():
                for i, name in enumerate(FIRST_HOUSES):
                    c.execute("INSERT INTO houses (name, position) VALUES (?, ?)", (name, i))
                c.execute("INSERT INTO settings (key, value) VALUES ('seeded', '1')")
            c.commit()
        finally:
            c.close()

    def _from_tree(self, c) -> None:
        """The first version had places nested freely. Now: a top place becomes a room; a place below it becomes a
        place of that room, named with its whole path below the room ("Armadio › Cassetto 2")."""
        old = {r["id"]: dict(r) for r in c.execute("SELECT * FROM places")}
        links = [dict(r) for r in c.execute("SELECT * FROM item_places")]

        def chain(pid):  # from the top place down to pid
            out, seen = [], set()
            while pid in old and pid not in seen:
                seen.add(pid)
                out.append(old[pid])
                pid = old[pid]["parent_id"]
            return out[::-1]
        c.execute("DROP TABLE item_places")
        c.execute("DROP TABLE places")
        for statement in self.SCHEMA:
            c.execute(statement)
        room_of, place_of = {}, {}
        for pid in sorted(old):
            ch = chain(pid)
            top = ch[0]
            if top["id"] not in room_of:
                room_of[top["id"]] = c.execute("INSERT INTO rooms (house_id, name, note) VALUES (?, ?, ?)",
                                               (top["house_id"], top["name"], top["note"])).lastrowid
            if len(ch) > 1:
                place_of[pid] = c.execute("INSERT INTO places (room_id, name, note) VALUES (?, ?, ?)", (
                    room_of[top["id"]], " › ".join(p["name"] for p in ch[1:])[:NAME_MAX], ch[-1]["note"])).lastrowid
        for link in links:
            room = place = None
            if link["place_id"] in old:
                room, place = room_of[chain(link["place_id"])[0]["id"]], place_of.get(link["place_id"])
            c.execute("INSERT INTO item_places (id, item_id, house_id, room_id, place_id, quantity, note) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?)", (link["id"], link["item_id"], link["house_id"], room, place,
                                                       link["quantity"], link["note"]))

    def conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        return c

    # ---------- houses, rooms, places
    def state(self) -> dict:
        with self.conn() as c:
            houses = [dict(r) for r in c.execute("SELECT id, name, position FROM houses ORDER BY position, id")]
            rooms = [dict(r) for r in c.execute("SELECT id, house_id, name, note FROM rooms")]
            places = [dict(r) for r in c.execute("SELECT id, room_id, name, note FROM places")]
            count = {col: dict(c.execute(f"SELECT {col}, COUNT(DISTINCT item_id) FROM item_places "
                                         f"WHERE {col} IS NOT NULL GROUP BY {col}").fetchall())
                     for col in ("house_id", "room_id", "place_id")}
            total = c.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        for rows, col in ((houses, "house_id"), (rooms, "room_id"), (places, "place_id")):
            for r in rows:
                r["items"] = count[col].get(r["id"], 0)
        rooms.sort(key=lambda r: fold(r["name"]))
        places.sort(key=lambda p: fold(p["name"]))
        return {"houses": houses, "rooms": rooms, "places": places, "total": total}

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
        """Only a house no item is in; its (empty) rooms and places go with it."""
        with self.lock, self.conn() as c:
            if not c.execute("SELECT 1 FROM houses WHERE id = ?", (hid,)).fetchone():
                raise Problem("not_found", 404)
            if c.execute("SELECT 1 FROM item_places WHERE house_id = ?", (hid,)).fetchone():
                raise Problem("house_not_empty", 409)
            c.execute("DELETE FROM places WHERE room_id IN (SELECT id FROM rooms WHERE house_id = ?)", (hid,))
            c.execute("DELETE FROM rooms WHERE house_id = ?", (hid,))
            c.execute("DELETE FROM houses WHERE id = ?", (hid,))

    def add_room(self, house_id: int, name: str, note: str = "") -> dict:
        name = clean(name, NAME_MAX, True)
        with self.lock, self.conn() as c:
            if not c.execute("SELECT 1 FROM houses WHERE id = ?", (house_id,)).fetchone():
                raise Problem("not_found", 404)
            same = c.execute("SELECT id FROM rooms WHERE house_id = ? AND name = ? COLLATE NOCASE",
                             (house_id, name)).fetchone()
            rid = same[0] if same else c.execute("INSERT INTO rooms (house_id, name, note) VALUES (?, ?, ?)",
                                                 (house_id, name, clean(note, TEXT_MAX))).lastrowid
        return {"id": rid, "house_id": house_id, "name": name}

    def update_room(self, rid: int, body: dict) -> None:
        with self.lock, self.conn() as c:
            r = c.execute("SELECT * FROM rooms WHERE id = ?", (rid,)).fetchone()
            if not r:
                raise Problem("not_found", 404)
            c.execute("UPDATE rooms SET name = ?, note = ? WHERE id = ?", (
                clean(body.get("name", r["name"]), NAME_MAX, True), clean(body.get("note", r["note"]), TEXT_MAX), rid))

    def delete_room(self, rid: int) -> None:
        """Only an empty room: no places in it and no item."""
        with self.lock, self.conn() as c:
            if not c.execute("SELECT 1 FROM rooms WHERE id = ?", (rid,)).fetchone():
                raise Problem("not_found", 404)
            if c.execute("SELECT 1 FROM places WHERE room_id = ?", (rid,)).fetchone():
                raise Problem("room_has_places", 409)
            if c.execute("SELECT 1 FROM item_places WHERE room_id = ?", (rid,)).fetchone():
                raise Problem("room_has_items", 409)
            c.execute("DELETE FROM rooms WHERE id = ?", (rid,))

    def add_place(self, room_id: int, name: str, note: str = "") -> dict:
        name = clean(name, NAME_MAX, True)
        with self.lock, self.conn() as c:
            room = c.execute("SELECT house_id FROM rooms WHERE id = ?", (room_id,)).fetchone()
            if not room:
                raise Problem("not_found", 404)
            same = c.execute("SELECT id FROM places WHERE room_id = ? AND name = ? COLLATE NOCASE",
                             (room_id, name)).fetchone()
            pid = same[0] if same else c.execute("INSERT INTO places (room_id, name, note) VALUES (?, ?, ?)",
                                                 (room_id, name, clean(note, TEXT_MAX))).lastrowid
        return {"id": pid, "room_id": room_id, "house_id": room[0], "name": name}

    def update_place(self, pid: int, body: dict) -> None:
        """Rename, or move to another room (also of another house): its items move with it."""
        with self.lock, self.conn() as c:
            p = c.execute("SELECT * FROM places WHERE id = ?", (pid,)).fetchone()
            if not p:
                raise Problem("not_found", 404)
            room_id = int(body.get("room_id") or p["room_id"])
            room = c.execute("SELECT house_id FROM rooms WHERE id = ?", (room_id,)).fetchone()
            if not room:
                raise Problem("not_found", 404)
            c.execute("UPDATE places SET name = ?, note = ?, room_id = ? WHERE id = ?", (
                clean(body.get("name", p["name"]), NAME_MAX, True), clean(body.get("note", p["note"]), TEXT_MAX),
                room_id, pid))
            c.execute("UPDATE item_places SET room_id = ?, house_id = ? WHERE place_id = ?", (room_id, room[0], pid))

    def delete_place(self, pid: int) -> None:
        """Only an empty place."""
        with self.lock, self.conn() as c:
            if not c.execute("SELECT 1 FROM places WHERE id = ?", (pid,)).fetchone():
                raise Problem("not_found", 404)
            if c.execute("SELECT 1 FROM item_places WHERE place_id = ?", (pid,)).fetchone():
                raise Problem("place_has_items", 409)
            c.execute("DELETE FROM places WHERE id = ?", (pid,))

    # ---------- items
    def _locations(self, c, body_locations) -> list[tuple]:
        """Each location must name a place; its room and house come from the place (and must match if given)."""
        if not isinstance(body_locations, list) or not body_locations:
            raise Problem("location_required")
        out = []
        for loc in body_locations[:30]:
            if not isinstance(loc, dict):
                raise Problem("bad_request")
            try:
                pid = int(loc.get("place_id") or 0)
                given_room, given_house = int(loc.get("room_id") or 0), int(loc.get("house_id") or 0)
                qty = max(1, min(100000, int(loc.get("quantity") or 1)))
            except (TypeError, ValueError):
                raise Problem("bad_request") from None
            row = c.execute("SELECT p.id, p.room_id, r.house_id FROM places p JOIN rooms r ON r.id = p.room_id "
                            "WHERE p.id = ?", (pid,)).fetchone() if pid else None
            if not row:
                raise Problem("location_incomplete")
            if (given_room and given_room != row["room_id"]) or (given_house and given_house != row["house_id"]):
                raise Problem("bad_place")
            out.append((row["house_id"], row["room_id"], pid, qty, clean(loc.get("note"), 300)))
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
            c.executemany("INSERT INTO item_places (item_id, house_id, room_id, place_id, quantity, note) "
                          "VALUES (?, ?, ?, ?, ?, ?)", [(item_id, *loc) for loc in locs])
        return item_id

    def delete_item(self, item_id: int) -> None:
        with self.lock, self.conn() as c:
            photos = [r[0] for r in c.execute("SELECT id FROM photos WHERE item_id = ?", (item_id,))]
            if not c.execute("DELETE FROM items WHERE id = ?", (item_id,)).rowcount:
                raise Problem("not_found", 404)
        for ph in photos:
            self._unlink(ph)

    def items(self, q: str = "", house: int = 0, kind: str = "", room: int = 0, place: int = 0,
              item_id: int = 0) -> list[dict]:
        with self.conn() as c:
            houses = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM houses")}
            rooms = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM rooms")}
            places = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM places")}
            rows = c.execute("SELECT * FROM items" + (" WHERE id = ?" if item_id else ""),
                             (item_id,) if item_id else ()).fetchall()
            locs, photos = {}, {}
            for r in c.execute("SELECT * FROM item_places ORDER BY id"):
                locs.setdefault(r["item_id"], []).append(dict(r))
            for r in c.execute("SELECT id, item_id FROM photos ORDER BY position, id"):
                photos.setdefault(r["item_id"], []).append(r["id"])
        words = fold(q).split()
        out = []
        for r in rows:
            item = dict(r)
            item["locations"] = [{
                "house_id": loc["house_id"], "house": houses.get(loc["house_id"], "?"),
                "room_id": loc["room_id"], "room": rooms.get(loc["room_id"], ""),
                "place_id": loc["place_id"], "place": places.get(loc["place_id"], ""),
                "quantity": loc["quantity"], "note": loc["note"]} for loc in locs.get(item["id"], [])]
            item["photos"] = photos.get(item["id"], [])
            ls = item["locations"]
            if (house and not any(x["house_id"] == house for x in ls)) or (kind in KINDS and item["kind"] != kind) \
                    or (room and not any(x["room_id"] == room for x in ls)) \
                    or (place and not any(x["place_id"] == place for x in ls)):
                continue
            if words:
                hay = fold(" ".join([item["name"], item["details"], item["tags"]]
                                    + [" ".join([x["house"], x["room"], x["place"], x["note"]]) for x in ls]))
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

ROUTE = re.compile(r"^/api/(houses|rooms|places|items|photos)(?:/(\d+))?(?:/(photos|first))?$")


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
                    return self._json({"items": store.items(q.get("q", ""), int(q.get("house") or 0), q.get("kind", ""),
                                                            int(q.get("room") or 0), int(q.get("place") or 0))})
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
                if what == "rooms" and method == "POST" and not ident:
                    return self._json(store.add_room(int(body.get("house_id") or 0), body.get("name"),
                                                     body.get("note", "")), 201)
                if what == "rooms" and method == "PUT" and ident:
                    store.update_room(ident, body)
                    return self._json({"ok": True})
                if what == "rooms" and method == "DELETE" and ident:
                    store.delete_room(ident)
                    return self._json({"ok": True})
                if what == "places" and method == "POST" and not ident:
                    return self._json(store.add_place(int(body.get("room_id") or 0), body.get("name"),
                                                      body.get("note", "")), 201)
                if what == "places" and method == "PUT" and ident:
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
