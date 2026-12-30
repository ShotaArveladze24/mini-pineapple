"""Podcasts, against local servers and stand-ins for yt-dlp and claude.  Run: python3 podcasts/tests/test_podcasts.py"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ["PODCASTS_TEST"] = "1"
os.environ["no_proxy"] = os.environ["NO_PROXY"] = "127.0.0.1"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "import"))
import ai  # noqa: E402
import app  # noqa: E402
import make_prompt  # noqa: E402
import net  # noqa: E402

FEED = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel><title>Storia &amp; storie</title>
<link>{base}/</link><itunes:author>Barbero</itunes:author><itunes:image href="{base}/c.jpg"/>
<description>&lt;p&gt;Lezioni&lt;/p&gt;</description>{items}</channel></rss>"""
ITEM = """<item><title>#{n} Puntata</title><guid>g{n}</guid><pubDate>{day:02d} Dec 2026 05:00:00 +0100</pubDate>
<description><![CDATA[<b>Il corpo</b><script>x</script> n{n}]]></description><itunes:duration>1:02:03</itunes:duration>
<enclosure url="{base}/redirect.mp3/ep{n}.mp3" length="10" type="audio/mpeg"/></item>"""
ANSWER = {"sources": [{"page": "", "title": "Sito", "feed": None, "episodes": [
    {"title": "Uno", "audio_url": "", "published": "2026-12-01", "duration": 60},
    {"title": "Bad", "audio_url": "javascript:x"}, {"audio_url": "https://www.example.org/a.mp3"}, None]}]}


def web(tmp: Path):
    """The internet of these tests: a podcast site with a feed, a page with audio links, a page with nothing."""
    state = {"n": 4}
    mp3 = (tmp / "a.mp3").read_bytes()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            base = f"http://127.0.0.1:{self.server.server_address[1]}"
            path, kind, status, extra = self.path.split("?")[0], "text/html", 200, {}
            if path == "/":
                body = f'<title>Sito</title><link rel="alternate" type="application/rss+xml" href="{base}/comments/feed">' \
                       '<link rel="alternate" type="application/rss+xml" href="/myfeed">'
            elif path == "/myfeed":
                kind = "application/xml"
                body = FEED.format(base=base, items="".join(ITEM.format(n=n, day=n, base=base)
                                                            for n in range(state["n"], 0, -1)))
            elif path.startswith("/redirect.mp3/"):
                body, status, extra = "", 302, {"Location": "/audio" + path[13:]}
            elif path.startswith("/audio/"):
                body, kind = mp3, "audio/mpeg"
            elif path == "/page":
                body = "<title>Pagina</title><h2>Prima</h2><a href='/audio/uno_due.mp3'>x</a><a href='/audio/uno_due.mp3?d=1'>" \
                       "y</a><h2>Seconda è</h2><audio><source src='/audio/tre.mp3'></audio><a href='/audio/quattro-bis.mp3'>z</a>"
            elif path == "/empty":
                body = "<title>Solo testo</title><p>Ascolta su app</p>"
            else:
                body, status = "no", 404
            body = body if isinstance(body, bytes) else body.encode()
            self.send_response(status)
            for k, v in {"Content-Type": kind, "Content-Length": len(body), **extra}.items():
                self.send_header(k, str(v))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}", state


def script(path: Path, text: str) -> str:
    path.write_text("#!/usr/bin/env python3\n" + text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def call(base, method, path, body=None, user="1", admin=False, secret="hs", headers=None, raw=False):
    h = {"X-Hub-Secret": secret, "X-Hub-User": user, "X-Hub-Admin": "1" if admin else "0", **(headers or {})}
    data = None
    if method != "GET":
        data, h["Content-Type"] = json.dumps(body or {}).encode(), h.get("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(urllib.request.Request(base + path, data, h, method=method), timeout=20) as r:
            out = r.read()
            return (r.status, out, r.headers) if raw else (r.status, json.loads(out))
    except urllib.error.HTTPError as e:
        out = e.read()
        return (e.code, out, e.headers) if raw else (e.code, json.loads(out) if out[:1] == b"{" else {})


def until(check, what, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return
        time.sleep(0.1)
    raise AssertionError(f"waited too long for: {what}")


def test_units():
    assert net.seconds("1:02:03") == 3723 and net.seconds("62:03") == 3723 and net.seconds("90") == 90
    assert net.seconds("x") == net.seconds(None) == net.seconds("1:2:3:4") == 0
    assert net.iso_date("Tue, 01 Dec 2026 05:00:00 +0100") == "2026-12-01T04:00:00Z"
    assert net.iso_date("2026-12-20") == "2026-12-20T00:00:00Z" and net.iso_date("boh") == ""
    assert net.clean_url("https://a.it/è b?x=1") == "https://a.it/%C3%A8%20b?x=1"
    assert not any(map(net.clean_url, ("file:///etc/passwd", "javascript:x", "https://u:p@a.it/", "", None)))
    vid = "dQw4w9WgXcQ"
    for u in (f"https://youtu.be/{vid}?t=3", f"https://www.youtube.com/watch?v={vid}&list=PL1234567890", f"https://m.youtube.com/shorts/{vid}"):
        assert net.video_id(u) == vid
    assert net.video_id("https://www.youtube.com/@LaZeroChannel") == ""
    assert net.youtube_list("https://www.youtube.com/@Abc/featured") == "https://www.youtube.com/@Abc/videos"
    assert net.youtube_list("https://youtube.com/playlist?list=PL1234567890") == "https://www.youtube.com/playlist?list=PL1234567890"
    assert net.parse_feed(b"<html><body>x</body></html>", "") is None
    assert net.parse_feed(b'<!DOCTYPE r [<!ENTITY a "b">]><rss><channel/></rss>', "") is None
    atom = net.parse_feed(b'<feed xmlns="http://www.w3.org/2005/Atom"><title>A</title><entry><title>E</title><id>1</id>'
                          b'<updated>2026-12-01T00:00:00Z</updated><link rel="enclosure" type="audio/mpeg" href="/x.mp3"/>'
                          b'</entry></feed>', "https://a.it/f")
    assert atom["episodes"][0]["audio_url"] == "https://a.it/x.mp3"
    # only public addresses, whatever a page or a person says (checked in a process without the tests' exception)
    code = ("import net\nfor u in ('http://127.0.0.1/', 'http://localhost:8022/', 'http://192.168.1.1/', 'http://169.254.1.1/'):\n"
            "    try: net.fetch(u)\n    except net.SourceError as e: assert 'not allowed' in e.detail, e.detail\n    else: raise SystemExit(1)")
    env = {k: v for k, v in os.environ.items() if k != "PODCASTS_TEST"}
    assert subprocess.run([sys.executable, "-c", code], cwd=HERE.parent, env=env, check=False).returncode == 0

    assert (HERE.parent / "import" / "PROMPT.md").read_text() == make_prompt.text(), "run podcasts/import/make_prompt.py"
    try:
        ai.parse_import(ai.TEMPLATE.read_text())
        raise AssertionError("the sample was imported")
    except ai.ImportProblem as e:
        assert str(e) == "no_sources"
    args = ai.claude_args("claude", ["https://a.it/x"])
    assert "WebFetch(domain:a.it)" in args[args.index("--allowedTools") + 1] and "dontAsk" in args


def test_app():
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=3", str(tmp / "a.mp3")], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=2", "-c:a", "libopus", str(tmp / "v.webm")], check=True)
        net_srv, site, state = web(tmp)
        os.environ["PODCASTS_YTDLP"] = script(tmp / "yt-dlp", f"""
import json, shutil, sys
a = sys.argv
if "--dump-single-json" in a:
    v = lambda i: {{"id": i * 11, "title": "Video " + i, "duration": 100, "timestamp": 1790000000}}
    if "watch" in a[-1]: print(json.dumps({{**v("s"), "id": a[-1][-11:]}}))
    else: print(json.dumps({{"title": "Chan - Videos", "channel": "Chan", "entries": [v("b"), v("a"), {{"id": "l" * 11, "live_status": "is_live"}}]}}))
else:
    print("POD 5 10 NA", flush=True)
    shutil.copy({str(tmp / "v.webm")!r}, a[a.index("-o") + 1].replace("%(ext)s", "webm"))
""")
        answer = json.loads(json.dumps(ANSWER))
        answer["sources"][0]["page"] = site + "/empty"
        answer["sources"][0]["episodes"][0]["audio_url"] = site + "/audio/uno.mp3"
        os.environ["PODCASTS_CLAUDE"] = script(tmp / "claude", f"""
import json, os, sys
if sys.argv[1:3] == ["auth", "status"]: sys.exit(0 if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") == "tk" else 1)
prompt = sys.stdin.read()
assert "{site}/empty" in prompt and "HUB_SECRET" not in os.environ
print(json.dumps({{"is_error": False, "result": "Here:\\n```json\\n" + {json.dumps(json.dumps(answer))} + "\\n```"}}))
""")
        folder = tmp / "pod"
        folder.mkdir()
        (folder / ".env").write_text("HUB_SECRET=hs\nCLAUDE_CODE_OAUTH_TOKEN=tk\n")
        store, yt, wake = app.Store(folder), app.YouTube(folder), threading.Event()
        checker = app.Checker(store, yt, wake)
        threading.Thread(target=app.Downloader(store, yt, wake).loop, daemon=True).start()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(folder, store, checker))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        ready = lambda: {r["title"] for r in store.all("SELECT title FROM episodes WHERE state = 'ready'")}
        idle = lambda: not store.one("SELECT 1 FROM episodes WHERE state IN ('queued', 'downloading')")
        try:
            page = call(base, "GET", "/", raw=True)[1]
            assert b'href="/hub"' in page
            assert call(base, "GET", "/api/state", secret="no")[0] == 403 == call(base, "POST", "/api/check", secret="no")[0]
            assert call(base, "POST", "/api/check", headers={"Content-Type": "text/plain"})[0] == 415

            # a site: its feed is found, and its 2 newest episodes are downloaded
            r = call(base, "POST", "/api/sources", {"url": site, "auto": 2})[1]
            assert r["new"] and r["kind"] == "rss" and r["count"] == 4
            until(idle, "downloads")
            assert ready() == {"#4 Puntata", "#3 Puntata"}
            assert call(base, "POST", "/api/sources", {"url": site + "/myfeed"})[1]["new"] is False
            eps = call(base, "GET", f"/api/episodes?source={r['source']}")[1]["episodes"]
            assert [e["title"][:2] for e in eps] == ["#4", "#3", "#2", "#1"]
            assert eps[0]["description"] == "Il corpo n4" and eps[0]["image"] == site + "/c.jpg" and eps[0]["duration"] == 3
            assert eps[2]["duration"] == 3723   # told by the feed until the file is there

            # playing (parts of the file) and saving on the phone
            e4 = eps[0]["id"]
            st, body, h = call(base, "GET", f"/media/{e4}", headers={"Range": "bytes=2-5"}, raw=True)
            assert st == 206 and len(body) == 4 and h["Content-Range"].startswith("bytes 2-5/") and h["Content-Type"] == "audio/mpeg"
            assert "%234%20Puntata.mp3" in call(base, "GET", f"/media/{e4}?dl=1", raw=True)[2]["Content-Disposition"]
            assert call(base, "GET", f"/media/{e4}", headers={"Range": "bytes=999999999-"}, raw=True)[0] == 416
            assert call(base, "GET", f"/media/{eps[2]['id']}", raw=True)[0] == 404

            # personal things: favourites, position, playlists with episodes of different sources
            call(base, "POST", f"/api/episodes/{e4}/favorite", {"on": True})
            call(base, "POST", f"/api/episodes/{e4}/position", {"position": 100})
            shown = lambda q, **kw: [e["id"] for e in call(base, "GET", "/api/episodes?" + q, **kw)[1]["episodes"]]
            assert shown("show=favorites") == [e4] == shown("show=continue") and shown("show=favorites", user="2") == []
            assert shown("q=corpo+n4") == [e4] and shown("q=100%25") == []
            page_src = call(base, "POST", "/api/sources", {"url": site + "/page", "auto": 0})[1]
            assert page_src["kind"] == "page" and page_src["count"] == 3
            titles = [e["title"] for e in call(base, "GET", f"/api/episodes?source={page_src['source']}")[1]["episodes"]]
            assert titles == ["Prima", "Seconda è", "Quattro bis"]
            pid = call(base, "POST", "/api/playlists", {"name": " Viaggio ", "episode": e4})[1]["id"]
            other = shown(f"source={page_src['source']}")[0]
            call(base, "POST", f"/api/playlists/{pid}/add", {"episode": other})
            call(base, "POST", f"/api/playlists/{pid}/add", {"episode": other})
            assert shown(f"playlist={pid}") == [e4, other]
            call(base, "PUT", f"/api/playlists/{pid}", {"order": [other, e4]})
            assert shown(f"playlist={pid}") == [other, e4]
            p = call(base, "GET", "/api/state")[1]["playlists"][0]
            assert p["name"] == "Viaggio" and p["count"] == 2
            assert call(base, "GET", f"/api/episodes?playlist={pid}", user="2")[0] == 404
            assert call(base, "POST", f"/api/playlists/{pid}/add", {"episode": 1}, user="2")[0] == 404
            assert call(base, "DELETE", f"/api/playlists/{pid}", user="2")[0] == 404

            # YouTube: a video at once (converted), and a channel
            r = call(base, "POST", "/api/sources", {"url": "https://youtu.be/" + "s" * 11})[1]
            until(idle, "the video")
            v = call(base, "GET", f"/api/episodes/{r['episode']}")[1]
            assert v["state"] == "ready" and v["kind"] == "videos" and v["duration"] == 2
            assert call(base, "GET", f"/media/{v['id']}", raw=True)[2]["Content-Type"] == "audio/mp4"
            ch = call(base, "POST", "/api/sources", {"url": "https://www.youtube.com/@Chan", "auto": 0})[1]
            assert ch["kind"] == "youtube" and ch["count"] == 2
            for bad, code in (("https://open.spotify.com/show/x", "spotify"), ("ftp://x", "bad_url"),
                              (site + "/nothing", "unreachable"), ("https://www.youtube.com/feed/library", "youtube_link")):
                assert call(base, "POST", "/api/sources", {"url": bad})[1].get("error") == code, bad

            # YouTube and playlists belong to who added them; the Admin sees them all
            ch_id, vid = ch["source"], v["id"]
            state_of = lambda **kw: call(base, "GET", "/api/state", **kw)[1]
            kinds = lambda **kw: sorted(s["kind"] for s in state_of(**kw)["sources"])
            state_of(headers={"X-Hub-Name": "Anna"})
            assert kinds() == ["page", "rss", "videos", "youtube"] == kinds(user="9", admin=True) and kinds(user="2") == ["page", "rss"]
            assert state_of(user="2")["playlists"] == []
            p = state_of(user="9", admin=True)["playlists"][0]
            assert (p["name"], p["by"], p["mine"], p["count"]) == ("Viaggio", "Anna", 0, 2)
            assert shown(f"playlist={pid}", user="9", admin=True) == [other, e4]
            assert call(base, "PUT", f"/api/playlists/{pid}", {"name": "x"}, user="9", admin=True)[0] == 404   # looks, only
            a_video = shown(f"source={ch_id}")[0]
            for eid in (vid, a_video):
                assert call(base, "GET", f"/api/episodes/{eid}", user="2")[0] == 404
                assert call(base, "GET", f"/api/episodes/{eid}", user="9", admin=True)[1]["by"] == "Anna"
                for act in ("download", "remove", "favorite", "position"):
                    assert call(base, "POST", f"/api/episodes/{eid}/{act}", {"position": 1}, user="2")[0] == 404
                assert eid in shown("limit=200") and eid not in shown("limit=200", user="2")
            assert call(base, "GET", f"/media/{vid}", raw=True, user="2")[0] == 404
            assert call(base, "GET", f"/media/{vid}", raw=True, user="9", admin=True)[0] == 200
            assert shown("q=video", user="2") == [] == shown("show=downloads&q=video", user="2") == shown(f"source={ch_id}", user="2")
            pl2 = call(base, "POST", "/api/playlists", {"name": "Due"}, user="2")[1]["id"]
            assert call(base, "POST", f"/api/playlists/{pl2}/add", {"episode": vid}, user="2")[0] == 404
            for m, path in (("PUT", ""), ("DELETE", ""), ("POST", "/check")):
                assert call(base, m, f"/api/sources/{ch_id}{path}", {"auto": 1}, user="2")[0] == 404
            # a second person adds the same: each has it, and one removing it does not take it from the other
            for u in ("https://www.youtube.com/@Chan", "https://youtu.be/" + "s" * 11):
                assert call(base, "POST", "/api/sources", {"url": u, "auto": 0}, user="2")[1]["new"] is True
                assert call(base, "POST", "/api/sources", {"url": u, "auto": 0}, user="2")[1]["new"] is False
            assert kinds(user="2") == ["page", "rss", "videos", "youtube"] and call(base, "GET", f"/media/{vid}", raw=True, user="2")[0] == 200
            assert "Anna" not in json.dumps(state_of(user="2")) + json.dumps(call(base, "GET", f"/api/episodes/{vid}", user="2")[1])
            assert call(base, "DELETE", f"/api/sources/{ch_id}", user="2")[0] == 200 == call(base, "POST", f"/api/episodes/{vid}/remove", user="2")[0]
            assert kinds(user="2") == ["page", "rss"] and kinds() == ["page", "rss", "videos", "youtube"] and "Video s" in ready()
            # the last one to remove a video deletes it, file included
            solo = call(base, "POST", "/api/sources", {"url": "https://youtu.be/" + "s" * 10 + "z"}, user="2")[1]["episode"]
            until(idle, "the second video")
            n_files = len(list((folder / "library").iterdir()))
            assert call(base, "POST", f"/api/episodes/{solo}/remove", user="2")[0] == 200
            assert not store.one("SELECT 1 FROM episodes WHERE id = ?", solo) and len(list((folder / "library").iterdir())) == n_files - 1

            # a site with neither feed nor audio: Claude reads it in the morning check
            e = call(base, "POST", "/api/sources", {"url": site + "/empty", "auto": 1})[1]
            assert e["count"] == 0
            s = call(base, "GET", "/api/settings", admin=True)[1]
            assert s["pages"] == [site + "/empty"] and site + "/empty" in s["request"] and s["claude_status"] == "ready"
            assert "tk" not in json.dumps(s).split() and call(base, "PUT", "/api/settings", {"claude": False})[0] == 403

            # two new episodes: they come down, #3 goes (nobody uses it), #4 stays (it is a favourite)
            state["n"] = 6
            checker.check_all()
            until(idle, "the morning downloads")
            assert ready() == {"#6 Puntata", "#5 Puntata", "#4 Puntata", "Video s", "Uno"}
            last = call(base, "GET", "/api/settings")[1]["last"]
            assert last["new"] == 3 and last["claude"] == "ok" and last["errors"] == 0
            assert [e["title"] for e in call(base, "GET", f"/api/episodes?source={e['source']}")[1]["episodes"]] == ["Uno"]
            # a file removed by hand does not come back the next morning
            e6 = store.one("SELECT id FROM episodes WHERE guid = 'g6'")["id"]
            assert call(base, "POST", f"/api/episodes/{e6}/remove")[0] == 403
            assert call(base, "POST", f"/api/episodes/{e6}/remove", admin=True)[0] == 200
            checker.check_all()
            until(idle, "no download")
            assert "#6 Puntata" not in ready() and "#5 Puntata" in ready()
            assert len(list((folder / "library").iterdir())) == len(ready()) and not list((folder / "work").glob("ep*"))

            # the same answer, imported by hand
            assert call(base, "POST", "/api/import", {"text": "x"})[1]["error"] == "not_json"
            r = call(base, "POST", "/api/import", {"text": json.dumps(answer)})[1]
            assert r == {"sources": 1, "episodes": 0}

            # once a day from the chosen time on
            store.set_setting("check_at", "06:00")
            store.set_setting("last_day", "2026-12-29T06:00:10")
            assert not checker.due(datetime(2026, 12, 30, 5, 59)) and checker.due(datetime(2026, 12, 30, 6, 0))
            store.set_setting("last_day", "2026-12-30T09:00:00")   # the Pi was off at 6
            assert not checker.due(datetime(2026, 12, 30, 23, 0)) and checker.due(datetime(2026, 12, 31, 6, 1))

            # removing a source: who added it, or the Admin; its files go too
            sid = store.one("SELECT source_id FROM episodes WHERE id = ?", e4)[0]
            assert call(base, "DELETE", f"/api/sources/{sid}", user="2")[0] == 403
            assert call(base, "DELETE", f"/api/sources/{sid}")[0] == 200
            assert ready() == {"Video s", "Uno"} and len(list((folder / "library").iterdir())) == 2
            assert shown(f"playlist={pid}") == [other]
        finally:
            srv.shutdown()
            net_srv.shutdown()


def test_upgrade():
    """A database from before YouTube was personal: each thing goes to who had added it, once."""
    with tempfile.TemporaryDirectory() as t:
        s = app.Store(Path(t))
        c = s.conn()
        c.executescript("""DROP TABLE people; DROP TABLE source_users; DROP TABLE video_users; DELETE FROM settings;
            INSERT INTO sources (id, kind, feed, title, added_by, added_name) VALUES (1, 'youtube', 'y', 'Y', '7', 'Ugo'),
                (2, 'videos', 'v', 'V', '', ''), (3, 'rss', 'r', 'R', '7', 'Ugo');
            INSERT INTO episodes (id, source_id, guid, title, audio_url, first_seen, got_by) VALUES (1, 2, 'a', 'A', 'x', 'd', '8'),
                (2, 2, 'b', 'B', 'x', 'd', '7'), (3, 1, 'c', 'C', 'x', 'd', NULL);""")
        c.close()
        for _ in range(2):
            s = app.Store(Path(t))
        see = lambda u, a=False: [e["title"] for e in s.episodes(u, a, {})["episodes"]]
        assert see("7") == ["C", "B"] and see("8") == ["A"] and see("9") == [] and see("9", True) == ["C", "B", "A"]
        assert {x["id"] for x in s.sources("8", False)} == {3, 2} and s.episode("9", True, 3)["by"] == "Ugo"


if __name__ == "__main__":
    test_units()
    test_upgrade()
    test_app()
    print("ALL OK")
