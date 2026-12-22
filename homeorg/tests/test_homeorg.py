"""Tests for Home Organizer: python3 homeorg/tests/test_homeorg.py (or python -m pytest homeorg/tests)."""
import base64
import json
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


def test_store():
    with tempfile.TemporaryDirectory() as tmp:
        s = app.Store(Path(tmp))
        st = s.state()
        assert [h["name"] for h in st["houses"]] == ["GVA", "TVK"]
        gva, tvk = (h["id"] for h in st["houses"])
        app.Store(Path(tmp))  # opening again does not add the houses twice
        assert len(s.state()["houses"]) == 2
        room = s.add_place(gva, 0, "Camera")["id"]
        wardrobe = s.add_place(gva, room, "Armadio")["id"]
        drawer = s.add_place(gva, wardrobe, "Cassetto 2")["id"]
        assert s.add_place(gva, wardrobe, "cassetto 2")["id"] == drawer  # same name in the same place: reused
        cellar = s.add_place(tvk, 0, "Cantina")["id"]
        for bad in ((tvk, drawer), (gva, cellar)):  # parent from another house
            try:
                s.add_place(bad[0], bad[1], "x")
                raise AssertionError("accepted a parent of another house")
            except app.Problem as e:
                assert e.code == "bad_parent"
        try:  # a place cannot go inside itself
            s.update_place(room, {"parent_id": drawer})
            raise AssertionError("loop accepted")
        except app.Problem as e:
            assert e.code == "bad_parent"

        who = "Anna"
        pid = s.save_item({"name": "Passaporto", "kind": "document", "details": "Scade nel 2031", "tags": "viaggi, #Documenti, viaggi",
                           "locations": [{"house_id": gva, "place_id": drawer, "note": "busta blu"}]}, who)
        drill = s.save_item({"name": "Trapano", "kind": "object", "locations": [
            {"house_id": gva, "place_id": room}, {"house_id": tvk, "place_id": cellar, "quantity": 2}]}, who)
        item = s.items(item_id=pid)[0]
        assert item["tags"] == "viaggi, Documenti" and item["kind"] == "document" and item["created_by"] == "Anna"
        assert item["locations"][0]["path"] == ["Camera", "Armadio", "Cassetto 2"] and item["locations"][0]["house"] == "GVA"
        names = lambda **kw: [i["name"] for i in s.items(**kw)]
        assert names() == ["Passaporto", "Trapano"]
        assert names(q="passaporto") == ["Passaporto"]
        assert names(q="cassetto") == ["Passaporto"]            # by place
        assert names(q="blu") == ["Passaporto"]                 # by the note of the place
        assert names(q="perche") == []
        assert names(house=tvk) == ["Trapano"]                  # an item in two houses
        assert names(house=gva) == ["Passaporto", "Trapano"]
        assert names(kind="document") == ["Passaporto"]
        assert names(place=room) == ["Passaporto", "Trapano"]   # the room and everything inside it
        assert names(place=drawer) == ["Passaporto"]
        s.save_item({"name": "Perché è qui", "locations": [{"house_id": tvk}]}, who)
        assert names(q="perche") == ["Perché è qui"]             # accents do not matter
        assert s.items(q="perche")[0]["locations"][0]["path"] == []  # somewhere in the house
        st = s.state()
        assert {p["name"]: p["items"] for p in st["places"]}["Cassetto 2"] == 1
        assert {h["name"]: h["items"] for h in st["houses"]} == {"GVA": 2, "TVK": 2}

        for body, code in (({"name": "", "locations": [{"house_id": gva}]}, "name_required"),
                           ({"name": "x", "locations": []}, "location_required"),
                           ({"name": "x", "locations": [{"house_id": 999}]}, "location_required"),
                           ({"name": "x", "locations": [{"house_id": tvk, "place_id": drawer}]}, "bad_place")):
            try:
                s.save_item(body, who)
                raise AssertionError(f"accepted {body}")
            except app.Problem as e:
                assert e.code == code, (e.code, code)

        for fn, code in ((lambda: s.delete_place(wardrobe), "place_has_places"),
                         (lambda: s.delete_place(drawer), "place_has_items"),
                         (lambda: s.delete_house(gva), "house_not_empty"),
                         (lambda: s.add_house("gva"), "house_exists")):
            try:
                fn()
                raise AssertionError(code)
            except app.Problem as e:
                assert e.code == code

        ph = s.add_photo(pid, JPEG, JPEG)
        ph2 = s.add_photo(pid, JPEG, JPEG)
        assert s.items(item_id=pid)[0]["photos"] == [ph, ph2]
        s.first_photo(pid, ph2)
        assert s.items(item_id=pid)[0]["photos"] == [ph2, ph]
        try:
            s.add_photo(pid, b"GIF89a", JPEG)
            raise AssertionError("not a JPEG accepted")
        except app.Problem as e:
            assert e.code == "bad_photo"
        assert s.photo_file(ph, True) and s.photo_file(ph, False)
        s.delete_photo(ph)
        assert not s.photo_file(ph, True)
        s.delete_item(pid)
        assert not s.photo_file(ph2, False) and not s.items(item_id=pid)
        s.delete_place(drawer)
        chq = s.add_house("CHA")
        s.add_place(chq["id"], 0, "Garage")
        s.delete_house(chq["id"])  # empty: goes, with its places
        assert [h["name"] for h in s.state()["houses"]] == ["GVA", "TVK"]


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
            code, st = call(base, "GET", "/api/state")
            gva = st["houses"][0]["id"]
            code, pl = call(base, "POST", "/api/places", {"house_id": gva, "parent_id": 0, "name": "Cucina"})
            assert code == 201
            code, r = call(base, "POST", "/api/items", {"name": "Forbici", "locations": [{"house_id": gva, "place_id": pl["id"]}]},
                           name="Mario%20Rossi")
            assert code == 201
            iid = r["id"]
            code, it = call(base, "GET", f"/api/items/{iid}")
            assert it["created_by"] == "Mario Rossi" and it["locations"][0]["path"] == ["Cucina"]
            b = base64.b64encode(JPEG).decode()
            code, ph = call(base, "POST", f"/api/items/{iid}/photos", {"big": b, "small": b})
            assert code == 201
            code, data = call(base, "GET", f"/thumbs/{ph['id']}.jpg")
            assert code == 200 and data == JPEG
            assert call(base, "GET", "/thumbs/../homeorg.db")[0] == 404
            assert call(base, "GET", "/photos/999.jpg")[0] == 404
            assert call(base, "POST", f"/api/items/{iid}/photos", {"big": "!!", "small": b})[1]["error"] == "bad_photo"
            code, found = call(base, "GET", "/api/items?q=cucina")
            assert [i["name"] for i in found["items"]] == ["Forbici"]
            assert call(base, "PUT", f"/api/items/{iid}", {"name": "Forbici grandi", "locations": [{"house_id": gva}]})[0] == 200
            assert call(base, "GET", f"/api/items/{iid}")[1]["locations"][0]["place_id"] is None
            assert call(base, "DELETE", f"/api/places/{pl['id']}")[0] == 200
            assert call(base, "DELETE", f"/api/items/{iid}")[0] == 200
            assert call(base, "GET", f"/api/items/{iid}")[0] == 404
            assert call(base, "POST", "/api/items", [1, 2])[0] == 400
            assert call(base, "DELETE", "/api/nothing/1")[0] == 404
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    test_store()
    test_web()
    print("ALL OK")
