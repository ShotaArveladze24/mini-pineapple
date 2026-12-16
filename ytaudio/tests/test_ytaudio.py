"""Tests for YT Audio: python -m pytest ytaudio/tests (or run this file directly).

yt-dlp and ffmpeg are replaced by small stand-in scripts (no network, no ffmpeg needed)."""
import json
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app

FAKE_YTDLP = r'''
import json, re, sys
args = sys.argv[1:]
if "--version" in args:
    print("2099.01.01"); sys.exit(0)
url = args[-1]
vid = url.rsplit("=", 1)[-1]
if vid == "privateVid1":
    print("ERROR: [youtube] privateVid1: Private video. Sign in if you've been granted access", file=sys.stderr); sys.exit(1)
if "--dump-single-json" in args:
    print(json.dumps({"id": vid, "title": "Talk <b>" + vid + "</b>", "channel": "Chan", "is_live": False,
                      "duration": 99999 if vid == "longVideo11" else 125}))
    sys.exit(0)
out = args[args.index("-o") + 1].replace("%(ext)s", "webm")
for done in (1000, 5000, 10000):
    print(f"YTA {done} 10000 NA", flush=True)
open(out, "wb").write(b"SRC" * 100)
'''

FAKE_FFMPEG = r'''
import sys
out = sys.argv[-1]
src = sys.argv[sys.argv.index("-i") + 1]
assert open(src, "rb").read().startswith(b"SRC")
for us in (30_000_000, 90_000_000, 125_000_000):
    print(f"out_time_us={us}", flush=True)
open(out, "wb").write(bytes(range(256)) * 40)   # 10240 bytes
'''


def setup(tmp: Path):
    (tmp / "ytdlp.py").write_text(FAKE_YTDLP)
    (tmp / "ffmpeg.py").write_text(FAKE_FFMPEG)
    folder = tmp / "app"
    folder.mkdir()
    (folder / ".env").write_text("HUB_SECRET=s3cret\n")
    lib = app.Library(folder)
    worker = app.Worker(lib, [sys.executable, str(tmp / "ytdlp.py")], [sys.executable, str(tmp / "ffmpeg.py")],
                        js_runtime="", min_free_mb=1, thumbs=False)
    worker.start()
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(folder, lib, worker, False))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return folder, lib, server, f"http://127.0.0.1:{server.server_address[1]}"


def call(url, body=None, user="111", admin=False, secret="s3cret", headers=None):
    h = {"X-Hub-Secret": secret, "X-Hub-User": user, "X-Hub-Name": "Ann", "X-Hub-Admin": "1" if admin else "0"}
    if secret is None:
        h.pop("X-Hub-Secret")
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), err.read()


def state(base, user="111"):
    return json.loads(call(base + "/api/state", user=user)[2])


def wait_jobs(base, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        s = state(base)
        if all(j["state"] in ("done", "failed") for j in s["jobs"]):
            return s
        time.sleep(0.2)
    raise AssertionError(f"jobs still running: {s['jobs']}")


def test_video_id():
    ok = {
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL123&t=42": "dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ?si=abc": "dQw4w9WgXcQ",
        "youtube.com/shorts/dQw4w9WgXcQ": "dQw4w9WgXcQ",
        "https://m.youtube.com/watch?v=dQw4w9WgXcQ": "dQw4w9WgXcQ",
        "https://music.youtube.com/watch?v=dQw4w9WgXcQ&feature=share": "dQw4w9WgXcQ",
        "https://www.youtube.com/live/dQw4w9WgXcQ?feature=shared": "dQw4w9WgXcQ",
        "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ": "dQw4w9WgXcQ",
        " dQw4w9WgXcQ ": "dQw4w9WgXcQ",
    }
    for text, vid in ok.items():
        assert app.video_id(text) == vid, text
    for text, code in {"https://www.youtube.com/playlist?list=PL123": "playlist",
                       "https://vimeo.com/123456": "not_youtube", "https://evil.com/watch?v=dQw4w9WgXcQ": "not_youtube",
                       "https://www.youtube.com.evil.com/watch?v=dQw4w9WgXcQ": "not_youtube",
                       "--exec rm": "not_youtube", "": "not_youtube"}.items():
        try:
            app.video_id(text)
        except ValueError as err:
            assert str(err) == code, (text, err)
        else:
            raise AssertionError(text)
    assert app.error_code("ERROR: Sign in to confirm you're not a bot") == "blocked"
    assert app.error_code("ERROR: Video unavailable. This video has been removed") == "unavailable"
    assert app.error_code("ERROR: Sign in to confirm your age") == "age"


def test_everything():
    tmp = Path(tempfile.mkdtemp(prefix="ytaudio-"))
    folder, _lib, server, base = setup(tmp)
    try:
        # Only the hub may ask
        assert call(base + "/health", secret=None)[0] == 200
        assert call(base + "/", secret=None)[0] == 403
        assert call(base + "/api/state", secret="wrong")[0] == 403
        assert call(base + "/api/add", {"url": "dQw4w9WgXcQ"}, secret=None)[0] == 403
        status, headers, page = call(base + "/")
        assert status == 200 and b"YT Audio" in page and headers["Cache-Control"] == "no-store"

        # Bad links
        status, _, body = call(base + "/api/add", {"url": "https://www.youtube.com/playlist?list=PL1"})
        assert status == 400 and json.loads(body)["error"] == "playlist"
        assert json.loads(call(base + "/api/add", {"url": "https://vimeo.com/1"})[2])["error"] == "not_youtube"
        req = urllib.request.Request(base + "/api/add", data=b"url=x", method="POST",
                                     headers={"X-Hub-Secret": "s3cret", "Content-Type": "application/x-www-form-urlencoded"})
        try:
            urllib.request.urlopen(req)
            raise AssertionError("form post accepted")
        except urllib.error.HTTPError as err:
            assert err.code == 415

        # Add: fetched, downloaded, converted, in the library
        res = json.loads(call(base + "/api/add", {"url": "https://youtu.be/dQw4w9WgXcQ", "quality": "voice"})[2])
        assert "job" in res
        again = json.loads(call(base + "/api/add", {"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                                                     "quality": "voice"})[2])
        assert again.get("job") == res["job"] or "exists" in again
        s = wait_jobs(base)
        assert s["jobs"] == [] and [h["video_id"] for h in s["history"]] == ["dQw4w9WgXcQ"], s["jobs"]
        assert len(s["tracks"]) == 1
        t = s["tracks"][0]
        assert t["title"] == "Talk <b>dQw4w9WgXcQ</b>" and t["channel"] == "Chan" and t["duration"] == 125
        assert t["quality"] == "voice" and t["size"] == 10240 and t["added_by"] == "111" and t["added_name"] == "Ann"
        assert s["engine"] == "2099.01.01" and s["me"] == {"user": "111", "admin": False}
        assert not list((folder / "work").iterdir()), "work folder not cleaned"

        # Same video and quality again: already there. Another quality: a new job
        assert json.loads(call(base + "/api/add", {"url": "dQw4w9WgXcQ", "quality": "voice"})[2]) == {"exists": t["id"]}

        # The file, whole and in pieces (phones seek with byte ranges), cacheable
        status, headers, data = call(base + f"/media/{t['id']}.m4a")
        assert status == 200 and len(data) == 10240 and headers["Content-Type"] == "audio/mp4"
        assert headers["Accept-Ranges"] == "bytes" and "immutable" in headers["Cache-Control"]
        status, headers, data = call(base + f"/media/{t['id']}.m4a", headers={"Range": "bytes=256-511"})
        assert status == 206 and data == bytes(range(256)) and headers["Content-Range"] == "bytes 256-511/10240"
        status, headers, data = call(base + f"/media/{t['id']}.m4a", headers={"Range": "bytes=-10"})
        assert status == 206 and len(data) == 10 and headers["Content-Range"] == "bytes 10230-10239/10240"
        status, headers, _ = call(base + f"/media/{t['id']}.m4a", headers={"Range": "bytes=999999-"})
        assert status == 416
        status, headers, _ = call(base + f"/media/{t['id']}.m4a?dl=1")
        assert status == 200 and headers["Content-Disposition"] == "attachment; filename*=UTF-8''Talk%20b%20dQw4w9WgXcQ%20b.m4a"
        assert call(base + "/media/000000000000.m4a")[0] == 404
        assert call(base + "/media/../ytaudio.db")[0] == 404

        # Where each person stopped
        assert call(base + f"/api/tracks/{t['id']}/position", {"pos": 61.5})[0] == 200
        assert state(base)["tracks"][0]["pos"] == 61.5
        assert state(base, user="222")["tracks"][0]["pos"] == 0

        # Failures are explained, can be retried or dismissed
        call(base + "/api/add", {"url": "https://youtu.be/privateVid1"})
        call(base + "/api/add", {"url": "https://youtu.be/longVideo11"})
        s = wait_jobs(base)
        failed = {j["video_id"]: j for j in s["jobs"] if j["state"] == "failed"}
        assert failed["privateVid1"]["error"] == "private" and "Private video" in failed["privateVid1"]["detail"]
        assert failed["longVideo11"]["error"] == "too_long"
        call(base + f"/api/jobs/{failed['privateVid1']['id']}/retry", {})
        s = wait_jobs(base)
        assert [j["error"] for j in s["jobs"] if j["video_id"] == "privateVid1"] == ["private"]
        for j in s["jobs"]:
            assert call(base + f"/api/jobs/{j['id']}/remove", {})[0] == 200
        assert state(base)["jobs"] == []

        # Only whoever added it, or the Admin, deletes
        status, _, body = call(base + f"/api/tracks/{t['id']}/delete", {}, user="222")
        assert status == 403 and json.loads(body)["error"] == "not_yours"
        assert call(base + f"/api/tracks/{t['id']}/delete", {}, user="222", admin=True)[0] == 200
        assert state(base)["tracks"] == []
        assert not (folder / "library" / f"{t['id']}.m4a").exists()
        assert call(base + f"/api/tracks/{t['id']}/delete", {})[0] == 404
    finally:
        server.shutdown()


def test_cleanup_keep_history():
    tmp = Path(tempfile.mkdtemp(prefix="ytaudio-"))
    # A database made by the first version (no keep / history columns) is upgraded in place
    import sqlite3
    old = tmp / "app" / "ytaudio.db"
    old.parent.mkdir()
    conn = sqlite3.connect(old)
    conn.executescript("""CREATE TABLE tracks (id TEXT PRIMARY KEY, video_id TEXT NOT NULL, quality TEXT NOT NULL,
        title TEXT NOT NULL, channel TEXT, duration REAL, size INTEGER, added_at TEXT, added_by TEXT, added_name TEXT,
        thumb INTEGER DEFAULT 0, UNIQUE (video_id, quality));
        CREATE TABLE jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, video_id TEXT NOT NULL, quality TEXT NOT NULL,
        state TEXT NOT NULL, progress REAL DEFAULT 0, title TEXT, error TEXT, detail TEXT, track_id TEXT,
        created_at TEXT, updated_at TEXT, user TEXT, name TEXT);""")
    conn.close()
    (tmp / "ytdlp.py").write_text(FAKE_YTDLP)
    (tmp / "ffmpeg.py").write_text(FAKE_FFMPEG)
    folder = tmp / "app"
    (folder / ".env").write_text("HUB_SECRET=s3cret\n")
    lib = app.Library(folder)
    worker = app.Worker(lib, [sys.executable, str(tmp / "ytdlp.py")], [sys.executable, str(tmp / "ffmpeg.py")],
                        js_runtime="", min_free_mb=1, thumbs=False)
    worker.start()
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(folder, lib, worker, False))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        for vid in ("aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc", "ddddddddddd"):
            call(base + "/api/add", {"url": vid})
        s = wait_jobs(base)
        assert s["jobs"] == [] and len(s["tracks"]) == 4
        ids = {t["video_id"]: t["id"] for t in s["tracks"]}
        assert all(not t["keep"] for t in s["tracks"])

        # Latest conversions, newest first, with size and who
        h = s["history"]
        assert [x["video_id"] for x in h] == ["ddddddddddd", "ccccccccccc", "bbbbbbbbbbb", "aaaaaaaaaaa"]
        assert all(x["track_id"] and x["size"] == 10240 and x["name"] == "Ann" and x["removed"] == "" for x in h)

        # Keep: only whoever added it, or the Admin
        assert call(base + f"/api/tracks/{ids['aaaaaaaaaaa']}/keep", {"keep": True}, user="222")[0] == 403
        assert json.loads(call(base + f"/api/tracks/{ids['aaaaaaaaaaa']}/keep", {"keep": True})[2])["keep"] is True
        assert {t["video_id"]: t["keep"] for t in state(base)["tracks"]}["aaaaaaaaaaa"] is True

        # Three of them are 8 days old (one kept), one is new
        week_ago = (app.datetime.now() - app.timedelta(days=8)).isoformat(timespec="seconds")
        with lib.conn() as c:
            c.execute("UPDATE tracks SET added_at = ? WHERE video_id != 'ddddddddddd'", (week_ago,))
        settings = state(base)["settings"]
        assert settings == {"purge": False, "purge_days": 7, "last_purge": None, "purgeable": 2}

        # Off: the hourly round deletes nothing
        assert lib.purge() == 0 and len(state(base)["tracks"]) == 4

        # Only the Admin switches it on; switching it on cleans up straight away
        status, _, body = call(base + "/api/settings", {"purge": True})
        assert status == 403 and json.loads(body)["error"] == "admin_only"
        settings = json.loads(call(base + "/api/settings", {"purge": True}, admin=True)[2])
        assert settings["purge"] is True and settings["purgeable"] == 0 and settings["last_purge"]["removed"] == 2
        left = {t["video_id"] for t in state(base)["tracks"]}
        assert left == {"aaaaaaaaaaa", "ddddddddddd"}, left
        assert not (folder / "library" / f"{ids['bbbbbbbbbbb']}.m4a").exists()

        # A file deleted by hand, and the history says what happened to each
        call(base + f"/api/tracks/{ids['ddddddddddd']}/delete", {})
        h = {x["video_id"]: x for x in state(base)["history"]}
        assert h["bbbbbbbbbbb"]["removed"] == "purged" and h["ccccccccccc"]["removed"] == "purged"
        assert h["ddddddddddd"]["removed"] == "deleted" and h["ddddddddddd"]["track_id"] == ""
        assert h["aaaaaaaaaaa"]["removed"] == "" and h["aaaaaaaaaaa"]["track_id"] == ids["aaaaaaaaaaa"]

        # Un-keep: the next round deletes it; switched off again, nothing more goes
        call(base + f"/api/tracks/{ids['aaaaaaaaaaa']}/keep", {"keep": False})
        assert lib.purge() == 1 and state(base)["tracks"] == []
        assert json.loads(call(base + "/api/settings", {"purge": False}, admin=True)[2])["purge"] is False

        # Converting the same video again after it was purged works, and is a new history line
        call(base + "/api/add", {"url": "bbbbbbbbbbb"})
        s = wait_jobs(base)
        assert len(s["tracks"]) == 1 and s["history"][0]["video_id"] == "bbbbbbbbbbb" and s["history"][0]["track_id"]
    finally:
        server.shutdown()


if __name__ == "__main__":
    test_video_id()
    test_everything()
    test_cleanup_keep_history()
    print("ALL OK")
