"""Tests for NeoTurf Scotland's server: python neoturf/tests/test_neoturf.py (or python -m pytest neoturf/tests).

Uses a fake NeoTurfScotland checkout (no network). The patching itself runs in the browser (static/index.html)."""
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import serve


def get(url):
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, b"", e.headers


def test_server():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for d, names in serve.PATCHES.items():
            (root / d).mkdir()
            for n in names:
                (root / d / n).write_bytes(b"PATCH" + n.encode() + b"EOF")
        (root / ".git").mkdir()
        (root / ".git" / "config").write_text("[core]")
        (root / ".env").write_text("HUB_SECRET=x")
        (root / "README.md").write_text("readme")
        srv = serve.make_server(root, 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            code, body, h = get(base + "/")
            assert code == 200 and b"NeoTurf Scotland" in body and h["Content-Type"].startswith("text/html")
            code, body, _ = get(base + "/patches/MAME/200-p1.ips")
            assert code == 200 and body == b"PATCH200-p1.ipsEOF"
            code, body, _ = get(base + "/patches/AP/crom0.ips")
            assert code == 200 and body.startswith(b"PATCHcrom0")
            for bad in ("/.git/config", "/.env", "/README.md", "/patches/MAME/../.env", "/patches/AP/200-p1.ips",
                        "/patches/../.git/config", "/patches/MAME/", "/static/index.html", "/serve.py"):
                assert get(base + bad)[0] == 404, bad
            assert get(base + "/favicon.ico")[0] == 200
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    test_server()
    print("ALL OK")
