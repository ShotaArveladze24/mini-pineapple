"""Tests for Home Organizer: python3 homeorg/tests/test_homeorg.py (or python -m pytest homeorg/tests)."""
import base64
import json
import sqlite3
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app

JPEG = b"\xff\xd8\xff\xe0" + b"x" * 100


def refused(fn, code):
    try:
        fn()
    except app.Problem as e:
        assert e.code == code, (e.code, code)
    else:
        raise AssertionError(f"accepted, expected {code}")


def test_store():
    with tempfile.TemporaryDirectory() as tmp:
        s = app.Store(Path(tmp))
        st = s.state()
        assert [h["name"] for h in st["houses"]] == ["GVA", "TVK"]
        gva, tvk = (h["id"] for h in st["houses"])
        app.Store(Path(tmp))  # opening again does not add the houses twice
        assert len(s.state()["houses"]) == 2
        bedroom = s.add_room(gva, "Camera")["id"]
        assert s.add_room(gva, "camera")["id"] == bedroom      # same name in the same house: reused
        garage = s.add_room(gva, "Garage")["id"]
        cellar = s.add_room(tvk, "Cantina")["id"]
        drawer = s.add_place(bedroom, "Cassetto comodino")["id"]
        assert s.add_place(bedroom, "cassetto comodino")["id"] == drawer
        shelf = s.add_place(garage, "Scaffale")["id"]
        rack = s.add_place(cellar, "Rastrelliera")["id"]
        refused(lambda: s.add_place(9999, "x"), "not_found")

        who = "Anna"
        pid = s.save_item({"name": "Passaporto", "kind": "document", "details": "Scade nel 2031",
                           "tags": "viaggi, #Documenti, viaggi",
                           "locations": [{"house_id": gva, "room_id": bedroom, "place_id": drawer, "note": "busta blu"}]}, who)
        drill = s.save_item({"name": "Trapano", "locations": [{"place_id": shelf}, {"place_id": rack, "quantity": 2}]}, who)
        item = s.items(item_id=pid)[0]
        assert item["tags"] == "viaggi, Documenti" and item["kind"] == "document" and item["created_by"] == "Anna"
        loc = item["locations"][0]
        assert (loc["house"], loc["room"], loc["place"]) == ("GVA", "Camera", "Cassetto comodino")
        t = s.items(item_id=drill)[0]["locations"]       # house and room come from the place
        assert [(x["house"], x["room"], x["place"], x["quantity"]) for x in t] == [
            ("GVA", "Garage", "Scaffale", 1), ("TVK", "Cantina", "Rastrelliera", 2)]
        names = lambda **kw: [i["name"] for i in s.items(**kw)]
        assert names() == ["Passaporto", "Trapano"]
        assert names(q="passaporto") == ["Passaporto"]
        assert names(q="comodino") == ["Passaporto"]            # by place
        assert names(q="cantina") == ["Trapano"]                # by room
        assert names(q="blu") == ["Passaporto"]                 # by the note
        assert names(house=tvk) == ["Trapano"]                  # an item in two houses
        assert names(house=gva) == ["Passaporto", "Trapano"]
        assert names(room=bedroom) == ["Passaporto"] and names(place=rack) == ["Trapano"]
        assert names(kind="document") == ["Passaporto"]
        s.save_item({"name": "Perché è qui", "locations": [{"place_id": drawer}]}, who)
        assert names(q="perche") == ["Perché è qui"]             # accents do not matter
        st = s.state()
        assert {p["name"]: p["items"] for p in st["places"]}["Cassetto comodino"] == 2
        assert {r["name"]: r["items"] for r in st["rooms"]} == {"Camera": 2, "Cantina": 1, "Garage": 1}
        assert {h["name"]: h["items"] for h in st["houses"]} == {"GVA": 3, "TVK": 1}

        for body, code in (({"name": "", "locations": [{"place_id": shelf}]}, "name_required"),
                           ({"name": "x", "locations": []}, "location_required"),
                           ({"name": "x", "locations": [{"house_id": gva}]}, "location_incomplete"),
                           ({"name": "x", "locations": [{"house_id": gva, "room_id": garage}]}, "location_incomplete"),
                           ({"name": "x", "locations": [{"place_id": 999}]}, "location_incomplete"),
                           ({"name": "x", "locations": [{"house_id": tvk, "place_id": shelf}]}, "bad_place"),
                           ({"name": "x", "locations": [{"room_id": cellar, "place_id": shelf}]}, "bad_place")):
            refused(lambda: s.save_item(body, who), code)

        refused(lambda: s.delete_room(garage), "room_has_places")
        refused(lambda: s.delete_place(shelf), "place_has_items")
        refused(lambda: s.delete_house(gva), "house_not_empty")
        refused(lambda: s.add_house("gva"), "house_exists")

        # moving a place to a room of another house moves its items too
        s.update_place(shelf, {"room_id": cellar, "name": "Scaffale grande"})
        t = s.items(item_id=drill)[0]["locations"]
        assert [(x["house"], x["room"], x["place"]) for x in t] == [
            ("TVK", "Cantina", "Scaffale grande"), ("TVK", "Cantina", "Rastrelliera")]
        assert names(house=gva) == ["Passaporto", "Perché è qui"]
        s.delete_room(garage)                                   # now empty
        s.update_room(bedroom, {"name": "Camera da letto"})
        assert s.items(item_id=pid)[0]["locations"][0]["room"] == "Camera da letto"

        ph = s.add_photo(pid, JPEG, JPEG)
        ph2 = s.add_photo(pid, JPEG, JPEG)
        assert s.items(item_id=pid)[0]["photos"] == [ph, ph2]
        s.first_photo(pid, ph2)
        assert s.items(item_id=pid)[0]["photos"] == [ph2, ph]
        refused(lambda: s.add_photo(pid, b"GIF89a", JPEG), "bad_photo")
        assert s.photo_file(ph, True) and s.photo_file(ph, False)
        s.delete_photo(ph)
        assert not s.photo_file(ph, True)
        s.delete_item(pid)
        assert not s.photo_file(ph2, False) and not s.items(item_id=pid)
        cha = s.add_house("CHA")["id"]
        s.add_place(s.add_room(cha, "Garage")["id"], "Armadio")
        s.delete_house(cha)  # empty: goes, with its rooms and places
        assert [h["name"] for h in s.state()["houses"]] == ["GVA", "TVK"]


def test_from_tree():
    """A database of the first version (places nested freely) becomes house › room › place."""
    with tempfile.TemporaryDirectory() as tmp:
        c = sqlite3.connect(Path(tmp) / "homeorg.db")
        c.executescript("""
        CREATE TABLE houses (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE places (id INTEGER PRIMARY KEY AUTOINCREMENT, house_id INTEGER NOT NULL REFERENCES houses(id),
            parent_id INTEGER REFERENCES places(id), name TEXT NOT NULL, note TEXT NOT NULL DEFAULT '');
        CREATE TABLE items (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'object',
            details TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '', created_at TEXT, created_by TEXT,
            updated_at TEXT, updated_by TEXT);
        CREATE TABLE item_places (id INTEGER PRIMARY KEY AUTOINCREMENT, item_id INTEGER NOT NULL REFERENCES items(id)
            ON DELETE CASCADE, house_id INTEGER NOT NULL REFERENCES houses(id), place_id INTEGER REFERENCES places(id),
            quantity INTEGER NOT NULL DEFAULT 1, note TEXT NOT NULL DEFAULT '');
        CREATE TABLE photos (id INTEGER PRIMARY KEY AUTOINCREMENT, item_id INTEGER NOT NULL REFERENCES items(id)
            ON DELETE CASCADE, position INTEGER NOT NULL DEFAULT 0, created_at TEXT);
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO settings VALUES ('seeded', '1');
        INSERT INTO houses (name, position) VALUES ('GVA', 0), ('TVK', 1);
        INSERT INTO places (house_id, parent_id, name) VALUES (1, NULL, 'Camera'), (1, 1, 'Armadio'), (1, 2, 'Cassetto 2'),
            (2, NULL, 'Cantina');
        INSERT INTO items (name) VALUES ('Passaporto'), ('Trapano'), ('Ombrello');
        INSERT INTO item_places (item_id, house_id, place_id, quantity) VALUES (1, 1, 3, 1), (2, 1, 2, 1), (2, 2, 4, 3),
            (3, 2, NULL, 1);
        INSERT INTO photos (item_id) VALUES (1);
        """)
        c.commit()
        c.close()
        s = app.Store(Path(tmp))
        st = s.state()
        assert sorted((r["name"], r["house_id"]) for r in st["rooms"]) == [("Camera", 1), ("Cantina", 2)]
        assert sorted(p["name"] for p in st["places"]) == ["Armadio", "Armadio › Cassetto 2"]
        where = {i["name"]: [(x["house"], x["room"], x["place"], x["quantity"]) for x in i["locations"]] for i in s.items()}
        assert where == {"Passaporto": [("GVA", "Camera", "Armadio › Cassetto 2", 1)],
                         "Trapano": [("GVA", "Camera", "Armadio", 1), ("TVK", "Cantina", "", 3)],  # room only: to complete
                         "Ombrello": [("TVK", "", "", 1)]}
        assert s.items(q="passaporto")[0]["photos"] == [1]
        app.Store(Path(tmp))  # once only
        assert len(s.state()["rooms"]) == 2
        with s.conn() as c:
            assert c.execute("PRAGMA foreign_key_check").fetchall() == []


def call(base, method, path, body=None, secret="s3cret", name=None):
    headers = {"Content-Type": "application/json"}
    if secret:
        headers["X-Hub-Secret"] = secret
    if name:
        headers["X-Hub-Name"] = name
    req = urllib.request.Request(base + path, method=method, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req) as r:
            data = r.read()
            return r.status, (json.loads(data) if r.headers["Content-Type"].startswith("application/json") else data)
    except urllib.error.HTTPError as e:
        data = e.read()
        try:
            return e.code, json.loads(data)
        except ValueError:
            return e.code, data


def test_web():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / ".env").write_text("HUB_SECRET=s3cret\n")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(folder, app.Store(folder)))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            assert call(base, "GET", "/", secret=None)[0] == 403
            assert call(base, "GET", "/api/state", secret="nope")[0] == 403
            assert call(base, "POST", "/api/items", {"name": "x"}, secret=None)[0] == 403
            assert call(base, "GET", "/health", secret=None)[0] == 200
            code, page = call(base, "GET", "/")
            assert code == 200 and b"Home Organizer" in page
            gva = call(base, "GET", "/api/state")[1]["houses"][0]["id"]
            code, room = call(base, "POST", "/api/rooms", {"house_id": gva, "name": "Cucina"})
            assert code == 201
            code, pl = call(base, "POST", "/api/places", {"room_id": room["id"], "name": "Cassetto posate"})
            assert code == 201 and pl["house_id"] == gva
            assert call(base, "POST", "/api/items", {"name": "x", "locations": [{"house_id": gva, "room_id": room["id"]}]}
                        )[1]["error"] == "location_incomplete"
            code, r = call(base, "POST", "/api/items", {"name": "Forbici", "locations": [
                {"house_id": gva, "room_id": room["id"], "place_id": pl["id"]}]}, name="Mario%20Rossi")
            assert code == 201
            iid = r["id"]
            it = call(base, "GET", f"/api/items/{iid}")[1]
            assert it["created_by"] == "Mario Rossi" and (it["locations"][0]["room"], it["locations"][0]["place"]) == (
                "Cucina", "Cassetto posate")
            b = base64.b64encode(JPEG).decode()
            code, ph = call(base, "POST", f"/api/items/{iid}/photos", {"big": b, "small": b})
            assert code == 201
            code, data = call(base, "GET", f"/thumbs/{ph['id']}.jpg")
            assert code == 200 and data == JPEG
            assert call(base, "GET", "/thumbs/../homeorg.db")[0] == 404
            assert call(base, "GET", "/photos/999.jpg")[0] == 404
            assert call(base, "POST", f"/api/items/{iid}/photos", {"big": "!!", "small": b})[1]["error"] == "bad_photo"
            assert [i["name"] for i in call(base, "GET", "/api/items?q=posate")[1]["items"]] == ["Forbici"]
            assert [i["name"] for i in call(base, "GET", f"/api/items?room={room['id']}")[1]["items"]] == ["Forbici"]
            assert call(base, "DELETE", f"/api/rooms/{room['id']}")[1]["error"] == "room_has_places"
            assert call(base, "DELETE", f"/api/places/{pl['id']}")[1]["error"] == "place_has_items"
            assert call(base, "PUT", f"/api/rooms/{room['id']}", {"name": "Cucina grande"})[0] == 200
            assert call(base, "DELETE", f"/api/items/{iid}")[0] == 200
            assert call(base, "GET", f"/api/items/{iid}")[0] == 404
            assert call(base, "DELETE", f"/api/places/{pl['id']}")[0] == 200
            assert call(base, "DELETE", f"/api/rooms/{room['id']}")[0] == 200
            assert call(base, "POST", "/api/items", [1, 2])[0] == 400
            assert call(base, "DELETE", "/api/nothing/1")[0] == 404
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    test_store()
    test_from_tree()
    test_web()
    print("ALL OK")
