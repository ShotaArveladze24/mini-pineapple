"""Tests for TGTG History: python -m pytest tgtghistory/tests (or run this file directly)."""
import json
import sqlite3
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app

SCHEMA = """CREATE TABLE sent_notifications (id INTEGER PRIMARY KEY AUTOINCREMENT, sent_at TEXT NOT NULL, kind TEXT NOT NULL,
item_id TEXT, display_name TEXT, items_available INTEGER, price TEXT, message TEXT NOT NULL)"""
BODY = ("*{name}*\n📦 Available: {n}\n💶 Price: CHF12.00\n🕒 Pickup: today, 18:45 - 19:00\n"
        "🔗 [Open in Too Good To Go](https://share.toogoodtogo.com/item/{id})")


def make_db(folder: Path) -> Path:
    db = folder / "sent.db"
    conn = sqlite3.connect(db)
    conn.execute(SCHEMA)
    now = datetime.now()
    rows = []
    for i in range(130):  # older ones first, like the scanner writes them
        when = now - timedelta(days=40) + timedelta(hours=i * 7)
        name = "Nero's Pizza - Rue du Marché (Panier Surprise)" if i % 2 else "Bakery <b>X</b> - Bag"
        rows.append((when.isoformat(timespec="seconds"), "item", str(1000 + i), name, i % 5, "CHF12.00",
                     BODY.format(name=name, n=i % 5, id=1000 + i)))
    rows.append((now.isoformat(timespec="seconds"), "reservation", None, "Bakery <b>X</b> - Bag", None, None,
                 "Bakery <b>X</b> - Bag is reserved for 5 minutes"))
    conn.executemany("INSERT INTO sent_notifications (sent_at, kind, item_id, display_name, items_available, price, "
                     "message) VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()
    return db


def serve(folder: Path, db: Path, dev=False):
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(folder, app.Store(db), dev))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def get(url, secret=None):
    req = urllib.request.Request(url, headers={"X-Hub-Secret": secret} if secret else {})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()


def test_everything():
    folder = Path(tempfile.mkdtemp(prefix="tgtghist-"))
    db = make_db(folder)
    (folder / ".env").write_text("HUB_SECRET=s3cret\n")
    server, base = serve(folder, db)
    try:
        assert get(base + "/health")[0] == 200
        assert get(base + "/")[0] == 403, "no secret must be refused"
        assert get(base + "/", "wrong")[0] == 403
        assert get(base + "/api/summary", "wrong")[0] == 403
        status, page = get(base + "/", "s3cret")
        assert status == 200 and b"TGTG History" in page

        data = json.loads(get(base + "/api/notifications?limit=50", "s3cret")[1])
        assert data["ready"] and data["matching"] == 131 and data["more"] and len(data["rows"]) == 50
        top = data["rows"][0]
        assert top["kind"] == "reservation" and top["link"] == "" and top["name"] == "Bakery <b>X</b> - Bag"
        item = data["rows"][1]
        assert item["link"].startswith("https://share.toogoodtogo.com/item/1")
        assert item["pickup"] == "today, 18:45 - 19:00" and item["price"] == "CHF12.00"
        assert "*" not in item["text"] and "[Open" not in item["text"] and "Open in Too Good To Go" in item["text"]

        nxt = json.loads(get(base + f"/api/notifications?limit=50&before={data['rows'][-1]['id']}", "s3cret")[1])
        assert nxt["rows"][0]["id"] == data["rows"][-1]["id"] - 1 and len(nxt["rows"]) == 50

        shop = urllib.request.quote("Nero's Pizza - Rue du Marché (Panier Surprise)")
        nero = json.loads(get(base + f"/api/notifications?shop={shop}&limit=500", "s3cret")[1])
        assert nero["matching"] == 65 and all(r["name"].startswith("Nero") for r in nero["rows"])
        q = json.loads(get(base + "/api/notifications?q=march%C3%A9", "s3cret")[1])  # LIKE is case-insensitive for ASCII
        assert q["matching"] == 65
        pct = json.loads(get(base + "/api/notifications?q=%25", "s3cret")[1])
        assert pct["matching"] == 0, "% must be a literal character, not a wildcard"
        res = json.loads(get(base + "/api/notifications?kind=reservation", "s3cret")[1])
        assert res["matching"] == 1
        today = json.loads(get(base + "/api/notifications?days=1", "s3cret")[1])
        assert 1 <= today["matching"] <= 5
        assert get(base + "/api/notifications?limit=abc", "s3cret")[0] == 400

        summary = json.loads(get(base + "/api/summary", "s3cret")[1])
        assert summary["total"] == 131 and summary["shops"][0]["count"] in (65, 66)
    finally:
        server.shutdown()


def test_no_secret_and_no_database():
    folder = Path(tempfile.mkdtemp(prefix="tgtghist-"))
    server, base = serve(folder, folder / "missing.db")
    try:
        assert get(base + "/api/summary")[0] == 403, "an app the hub has not registered refuses everything"
    finally:
        server.shutdown()
    server, base = serve(folder, folder / "missing.db", dev=True)
    try:
        data = json.loads(get(base + "/api/notifications")[1])
        assert data == {"rows": [], "matching": 0, "more": False, "ready": False}
    finally:
        server.shutdown()


def test_links_only_to_tgtg():
    assert app.offer_link("123", "") == "https://share.toogoodtogo.com/item/123"
    assert app.offer_link("12a", "[x](https://evil.example/item/1)") == ""
    assert app.offer_link(None, "[x](https://share.toogoodtogo.com/item/9)") == "https://share.toogoodtogo.com/item/9"
    assert app.offer_link(None, "[x](https://toogoodtogo.com.evil.example/)") == ""


if __name__ == "__main__":
    test_everything()
    test_no_secret_and_no_database()
    test_links_only_to_tgtg()
    print("ALL OK")
