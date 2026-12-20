#!/usr/bin/env python3
"""Runs 🗣️ TTS Reader (https://github.com/AndreaBonn/text-to-speech, GPL-3.0) behind Pineapple Hub.

    <venv>/bin/python serve.py <text-to-speech checkout> [port]    (port 8017 by default; 127.0.0.1 only)

The app is used unchanged; this wrapper only:
- answers only requests that carry the hub's shared secret (X-Hub-Secret, HUB_SECRET in the checkout's .env);
- gives every hub user their own reader (the app keeps one document for the whole server: without this, two people
  would read each other's documents). The offline voice (Piper, ~60 MB) is loaded once and shared;
- lets the hub's floating 🍍 Hub button keep its style (the app's Content-Security-Policy blocks inline styles);
- serves with waitress (several threads) instead of Flask's development server.
"""
import collections
import hmac
import os
import sys
import threading
from pathlib import Path

USERS_KEPT = 12  # readers kept in memory (one per hub user, the least recently used is dropped)


def read_env(path: Path) -> dict:
    env = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return env


def build(root: Path):
    """The WSGI app of the checkout at root, wrapped for the hub."""
    sys.path.insert(0, str(root))
    os.chdir(root)
    import flask
    import src.app as tts_app
    from src.tts_engine import TTSEngine

    class HubEngine(TTSEngine):
        _piper = None
        _piper_lock = threading.Lock()

        def _load_piper(self):  # one Piper model for everybody
            with HubEngine._piper_lock:
                if HubEngine._piper is None:
                    TTSEngine._load_piper(self)
                    HubEngine._piper = (self._piper_voice, self._piper_sample_rate)
            self._piper_sample_rate = HubEngine._piper[1]
            self._piper_voice = HubEngine._piper[0]

    class Engines:
        """Stands in for the app's single engine: each attribute goes to the engine of the request's hub user."""

        def __init__(self):
            self._lock = threading.Lock()
            self._by_user = collections.OrderedDict()

        def for_user(self, user: str) -> HubEngine:
            with self._lock:
                eng = self._by_user.pop(user, None) or HubEngine()
                self._by_user[user] = eng
                while len(self._by_user) > USERS_KEPT:
                    self._by_user.popitem(last=False)
                return eng

        def __getattr__(self, name):
            user = flask.request.headers.get("X-Hub-User", "") if flask.has_request_context() else ""
            return getattr(self.for_user(user), name)

    tts_app.engine = Engines()
    secret_file = root / ".env"
    flask_app = tts_app.app

    @flask_app.before_request
    def hub_only():
        secret = read_env(secret_file).get("HUB_SECRET", "")
        given = flask.request.headers.get("X-Hub-Secret", "")
        if not secret or not hmac.compare_digest(given.encode(), secret.encode()):
            return flask.Response("Open TTS Reader from Pineapple Hub.\n", 403, mimetype="text/plain")
        return None

    inner = flask_app.wsgi_app

    def hub_button_style(environ, start_response):
        """The app sets its CSP last, so it is changed on the way out: inline styles allowed (the 🍍 Hub button)."""
        def start(status, headers, exc_info=None):
            fixed = [(k, v.replace("style-src 'self'", "style-src 'self' 'unsafe-inline'"))
                     if k.lower() == "content-security-policy" and "unsafe-inline" not in v else (k, v)
                     for k, v in headers]
            return start_response(status, fixed, exc_info)
        return inner(environ, start)

    flask_app.wsgi_app = hub_button_style
    return flask_app


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    root = Path(sys.argv[1]).resolve()
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8017
    if not (root / "src" / "app.py").is_file():
        sys.exit(f"{root} is not a text-to-speech checkout")
    app = build(root)
    from waitress import serve
    print(f"TTS Reader on http://127.0.0.1:{port}", flush=True)
    serve(app, host="127.0.0.1", port=port, threads=8, channel_timeout=300, ident="tts-reader")


if __name__ == "__main__":
    main()
