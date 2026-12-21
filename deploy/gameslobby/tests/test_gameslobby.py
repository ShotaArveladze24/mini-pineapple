"""Tests for GamesLobby's server: python3 deploy/gameslobby/tests/test_gameslobby.py (no network, no build)."""
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import serve


def get(url, secret=None):
    req = urllib.request.Request(url, headers={"X-Hub-Secret": secret} if secret else {})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def test_server():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        site = folder / "site"
        (site / "_expo/static/js/web").mkdir(parents=True)
        (site / "index.html").write_text("<html><head><title>GamesLobby</title></head><body></body></html>")
        (site / "_expo/static/js/web/entry-abc.js").write_text("console.log(1)")
        (folder / ".env").write_text("HUB_SECRET=s3cret\n")
        (folder / "app").mkdir()
        (folder / "app" / "package.json").write_text("{}")
        srv = serve.make_server(folder, 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            assert get(base + "/")[0] == 403
            assert get(base + "/", "wrong")[0] == 403
            code, body, h = get(base + "/", "s3cret")
            assert code == 200 and b"GamesLobby" in body and b"/hub" in body and b"</head>" in body
            assert h["Cache-Control"] == "no-cache"
            code, body, h = get(base + "/play/briscola", "s3cret")  # a page of the app
            assert code == 200 and b"GamesLobby" in body
            code, body, h = get(base + "/_expo/static/js/web/entry-abc.js", "s3cret")
            assert code == 200 and body == b"console.log(1)" and "immutable" in h["Cache-Control"]
            assert h["Content-Type"].startswith("text/javascript")
            for bad in ("/.env", "/../.env", "/%2e%2e/.env", "/../app/package.json", "/_expo/missing.js"):
                assert get(base + bad, "s3cret")[0] == 404, bad
            (site / "index.html").unlink()
            assert get(base + "/", "s3cret")[0] == 503
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    test_server()
    print("ALL OK")
