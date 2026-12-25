"""Security tests for Pineapple Hub: python hub/tests/test_security.py (or python -m pytest hub/tests).

Uses a throwaway data folder; the Telegram start-up refresh does not run (no lifespan)."""
import os
import re
import sys
import tempfile
from pathlib import Path

DATA = Path(tempfile.mkdtemp(prefix="hubsec-"))
os.environ.update(HUB_DATA_DIR=str(DATA), HUB_ADMIN_PASSWORD="correct horse battery", HUB_SEED_APPS="false",
                  HUB_APPS_ROOT=str(DATA))
os.environ.pop("HUB_COOKIE_SECURE", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from hub import core, main  # noqa: E402

NAV = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
upstream_calls = []


def upstream(request: httpx.Request) -> httpx.Response:
    upstream_calls.append(request)
    return httpx.Response(200, headers=[
        ("content-type", "application/json"), ("set-cookie", "hub_session=evil; Path=/"),
        ("set-cookie", "app_cookie=fine; Path=/"), ("clear-site-data", '"cookies"')], stream=httpx.ByteStream(b'{"ok": 1}'))


core.init_db()
with core.db() as conn:
    conn.execute("INSERT INTO apps (slug, name, upstream, secret) VALUES ('alpha', 'Alpha', 'http://127.0.0.1:9', 's1')")
    conn.execute("INSERT INTO apps (slug, name, upstream, secret) VALUES ('beta', 'Beta', 'http://127.0.0.1:9', 's2')")
    core.set_setting(conn, "login_app", "alpha")  # its bot has no token here: codes are made, not sent
main.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(upstream))


def client() -> TestClient:
    return TestClient(main.app, base_url="https://testserver", follow_redirects=False)


def csrf_of(c: TestClient, path: str = "/hub/login?admin=1") -> str:
    r = c.get(path, headers=NAV)
    assert r.status_code == 200, (path, r.status_code)
    return re.search(r'name="csrf" value="([^"]+)"', r.text).group(1)


def admin_login(c: TestClient, password: str = "correct horse battery"):
    return c.post("/hub/login/admin", data={"password": password, "csrf": csrf_of(c)}, headers=NAV)


def user_login(c: TestClient, tid: int):
    c.post("/hub/login/code", data={"telegram_id": str(tid), "csrf": csrf_of(c, "/hub/login")}, headers=NAV)
    with core.db() as conn:
        conn.execute("DELETE FROM codes WHERE telegram_id = ?", (tid,))
        code = core.new_code(conn, tid)
    return c.post("/hub/login/verify", data={"code": code, "csrf": csrf_of(c, "/hub/login/verify")}, headers=NAV)


def test_sessions():
    c = client()
    assert admin_login(c, "wrong").headers["location"] == "/hub/login?admin=1"
    r = admin_login(c)
    assert r.status_code == 303 and r.headers["location"] == "/hub"
    cookie = r.cookies.get("hub_session") or c.cookies.get("hub_session")
    set_cookie = r.headers["set-cookie"].lower()
    assert "secure" in set_cookie and "httponly" in set_cookie and "samesite=lax" in set_cookie
    assert c.get("/hub/admin/users", headers=NAV).status_code == 200

    # A copy of the cookie stops working once its session is logged out
    thief = client()
    thief.cookies.set("hub_session", cookie)
    assert thief.get("/hub/admin/users", headers=NAV).status_code == 200
    c.get("/hub/logout", headers=NAV)
    assert thief.get("/hub/admin/users", headers=NAV).status_code == 403

    # Changing the Admin password ends the Admin's sessions
    admin_login(c)
    assert c.get("/hub/admin/users", headers=NAV).status_code == 200
    old = core.settings.admin_password
    core.settings.admin_password = "a new password!"
    try:
        assert c.get("/hub/admin/users", headers=NAV).status_code == 403
    finally:
        core.settings.admin_password = old

    # A removed person's cookie never turns into the next person added (SQLite may reuse the user number)
    with core.db() as conn:
        conn.execute("INSERT INTO users (telegram_id, name, all_apps) VALUES (1111, 'Ann', 1)")
        ann = core.user_by_telegram(conn, 1111)["id"]
    u = client()
    assert user_login(u, 1111).status_code == 303
    assert u.get("/hub", headers=NAV).status_code == 200 and "Ann" in u.get("/hub", headers=NAV).text
    with core.db() as conn:
        conn.execute("DELETE FROM users WHERE id = ?", (ann,))
        conn.execute("INSERT INTO users (id, telegram_id, name, all_apps) VALUES (?, 2222, 'Bob', 1)", (ann,))
    assert u.get("/hub", headers=NAV).headers.get("location") == "/hub/login"

    # Wrong codes for one Telegram ID are limited whatever the address
    with core.db() as conn:
        conn.execute("INSERT INTO users (telegram_id, name) VALUES (3333, 'Cy')")
    for _ in range(15):
        main.person_throttle.hit("3333")
    v = client()
    assert user_login(v, 3333).headers["location"] == "/hub/login/verify"  # refused although the code is right
    assert v.get("/hub", headers=NAV).headers.get("location") == "/hub/login"

    # The Admin can sign out every other device
    admin_login(c)
    other = client()
    admin_login(other)
    assert other.get("/hub/admin/users", headers=NAV).status_code == 200
    r = c.post("/hub/admin/sessions/end-others", data={"csrf": csrf_of(c, "/hub/admin/settings")}, headers=NAV)
    assert r.status_code == 303
    assert other.get("/hub/admin/users", headers=NAV).status_code == 403
    assert c.get("/hub/admin/users", headers=NAV).status_code == 200


def test_fetch_metadata_and_headers():
    c = client()
    admin_login(c)
    page = c.get("/hub/admin/users", headers=NAV)
    assert page.status_code == 200
    h = page.headers
    assert h["cross-origin-opener-policy"] == "same-origin" and h["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in h["content-security-policy"] and h["strict-transport-security"]

    # A script in an app page cannot read hub pages or send hub forms
    scripted = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"}
    assert c.get("/hub/admin/settings", headers=scripted).status_code == 403
    assert c.post("/hub/admin/sessions/end-others", data={"csrf": "x"}, headers=scripted).status_code == 403
    assert c.post("/hub/login/code", data={"telegram_id": "1"}, headers=scripted).status_code == 403
    # ... nor switch the person to another app in a hidden frame (then read it)
    c.get("/hub/open/alpha", headers=NAV)
    frame = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe"}
    assert c.get("/hub/open/beta", headers=frame).status_code == 403
    image = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"}
    assert c.get("/hub/open/beta", headers=image).status_code == 403
    with core.db() as conn:
        assert core.get_setting(conn, "admin_app") == "alpha"
    # Another site's form cannot post to the hub; links from elsewhere still open hub pages
    cross = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
    assert c.post("/hub/admin/settings", data={"csrf": "x"}, headers=cross).status_code == 403
    assert c.get("/hub/open/beta", headers=cross).status_code == 303
    # Pictures, styles and the apps' bot API stay loadable; browsers that send no Fetch Metadata still work
    assert c.get("/hub/static/hub.css", headers=image).status_code == 200
    assert c.get("/hub/healthz", headers=scripted).status_code == 200
    assert c.get("/hub/admin/users").status_code == 200

    # App pages: answers from the app cannot set the hub's cookies or wipe the site's data
    c.get("/hub/open/alpha", headers=NAV)
    r = c.get("/some/api", headers=scripted)
    assert r.status_code == 200 and r.json() == {"ok": 1}
    cookies = r.headers.get_list("set-cookie")
    assert cookies == ["app_cookie=fine; Path=/"], cookies
    assert "clear-site-data" not in r.headers
    sent = upstream_calls[-1]
    assert sent.headers["x-hub-secret"] == "s1" and "hub_session" not in sent.headers.get("cookie", "")
    # Headers a visitor sends cannot pretend to be the hub
    c.get("/x", headers={**scripted, "X-Hub-User": "999", "X-Hub-Admin": "1"})
    assert upstream_calls[-1].headers.get_list("x-hub-user") == [str(upstream_calls[-1].headers["x-hub-user"])]
    assert upstream_calls[-1].headers["x-hub-user"] != "999"


def test_private_files():
    if os.name == "nt":
        return
    assert (DATA.stat().st_mode & 0o077) == 0
    assert (Path(core.settings.db_path).stat().st_mode & 0o077) == 0


def test_relocate_moved_apps():
    """Apps moved together into another folder (e.g. ~/Webapp_PNC) are found again, so the login bot has its token."""
    moved = DATA / "Webapp_PNC"
    (moved / "hub-code").mkdir(parents=True)
    (moved / "gamma").mkdir()
    (moved / "gamma" / ".env").write_text("TELEGRAM_BOT_TOKEN=123:abc\n")
    (DATA / "delta").mkdir()
    with core.db() as conn:
        conn.execute("INSERT INTO apps (slug, name, upstream, secret, folder, token_key) VALUES "
                     "('gamma', 'Gamma', 'http://127.0.0.1:9', 's3', ?, 'TELEGRAM_BOT_TOKEN')", (str(DATA / "gamma"),))
        conn.execute("INSERT INTO apps (slug, name, upstream, secret, folder) VALUES "
                     "('delta', 'Delta', 'http://127.0.0.1:9', 's4', ?)", (str(DATA / "delta"),))
        conn.execute("INSERT INTO apps (slug, name, upstream, secret, folder) VALUES "
                     "('omega', 'Omega', 'http://127.0.0.1:9', 's5', ?)", (str(DATA / "omega"),))
    old_base = core.BASE_DIR
    core.BASE_DIR = moved / "hub-code"
    try:
        core.relocate_moved_apps()
    finally:
        core.BASE_DIR = old_base
    with core.db() as conn:
        gamma, delta, omega = (core.get_app(conn, s) for s in ("gamma", "delta", "omega"))
    assert gamma["folder"] == str(moved / "gamma"), gamma["folder"]
    assert core.read_env(gamma["folder"], "TELEGRAM_BOT_TOKEN") == "123:abc"
    assert delta["folder"] == str(DATA / "delta")  # still there: left alone
    assert omega["folder"] == str(DATA / "omega")  # nowhere to go: left alone


def test_retire_apps():
    with core.db() as conn:
        conn.execute("INSERT INTO apps (slug, name, upstream, secret) VALUES ('gameanything', 'Game-Anything', 'http://127.0.0.1:8005', 's9')")
        uid = conn.execute("SELECT id FROM users LIMIT 1").fetchone()
        if uid:
            conn.execute("INSERT OR IGNORE INTO grants (user_id, app_slug) VALUES (?, 'gameanything')", (uid[0],))
    core.icon_path("gameanything").parent.mkdir(parents=True, exist_ok=True)
    core.icon_path("gameanything").write_bytes(b"png")
    core.retire_apps()
    with core.db() as conn:
        assert core.get_app(conn, "gameanything") is None
        assert conn.execute("SELECT COUNT(*) FROM grants WHERE app_slug = 'gameanything'").fetchone()[0] == 0
        assert core.get_setting(conn, "registered:gameanything")   # never registered again
        assert core.get_app(conn, "alpha") is not None              # the others stay
    assert not core.icon_path("gameanything").exists()
    core.retire_apps()                                             # once only, harmless again
    assert all(a[0] != "gameanything" for a in core.LATER_APPS)


def test_language():
    """Chosen once, kept with the person on every device, and told to the app in every way apps understand."""
    page = b'<!doctype html><html lang="it"><head><title>x</title></head><body>hi</body></html>'

    def html_app(request):
        upstream_calls.append(request)
        return httpx.Response(200, headers=[("content-type", "text/html"), ("etag", '"1"')], stream=httpx.ByteStream(page))

    old, main.app.state.http = main.app.state.http, httpx.AsyncClient(transport=httpx.MockTransport(html_app))
    try:
        with core.db() as conn:
            for tid in (701, 702):
                conn.execute("INSERT INTO users (telegram_id, name, all_apps, active) VALUES (?, 'L', 1, 1)", (tid,))
        en = NAV | {"Accept-Language": "en-US,en;q=0.9"}

        def person(tid, before=None):
            c = client()
            if before:
                c.get(f"/hub/lang/{before}", headers=en)
            user_login(c, tid)
            return c

        def app_page(c, headers=en):
            c.get("/hub/open/alpha", headers=headers)
            r = c.get("/", headers=headers)
            return r, upstream_calls[-1].headers

        a = person(701)
        r, sent = app_page(a)                                      # nothing chosen: the app is left to the browser
        assert "x-hub-lang" not in sent and sent["accept-language"] == "en-US,en;q=0.9" and r.content == page
        a.get("/hub/lang/xx", headers=en)
        assert 'lang="en"' in a.get("/hub", headers=en).text
        a.get("/hub/lang/es?next=/hub", headers=en)
        assert '<html lang="es">' in a.get("/hub", headers=en).text
        r, sent = app_page(a, en | {"X-Hub-Lang": "it", "If-None-Match": '"1"'})
        assert sent.get_list("x-hub-lang") == ["es"] and sent.get_list("accept-language") == ["es-ES,es;q=0.9,en;q=0.5"]
        assert "if-none-match" not in sent and "etag" not in r.headers
        assert '<html data-hub-lang="es" lang="it"><head><script>' in r.text and "'es-ES'" in r.text
        assert int(r.headers["content-length"]) == len(r.content)
        assert app_page(a, en | {"Accept-Language": "es-MX"})[1]["accept-language"] == "es-MX"
        assert '<html lang="es">' in person(701).get("/hub", headers=en).text       # another device
        b = person(702)
        assert '<html lang="en">' in b.get("/hub", headers=en).text                 # somebody else: untouched
        c = person(702, before="it")                               # chosen on the login page: kept at the login
        assert '<html lang="it">' in c.get("/hub", headers=en).text and "hub_lang" not in c.cookies
        assert '<html lang="it">' in b.get("/hub", headers=en).text
        assert '<html lang="es">' in person(701, before="it").get("/hub", headers=en).text   # an old choice stays
        a.get("/hub/lang/auto", headers=en)
        assert '<html lang="en">' in a.get("/hub", headers=en).text
        adm = client()
        admin_login(adm)
        adm.get("/hub/lang/es", headers=en)
        assert '<html lang="es">' in adm.get("/hub", headers=en).text and app_page(adm)[1]["x-hub-lang"] == "es"
        adm.get("/hub/lang/auto", headers=en)
    finally:
        main.app.state.http = old


if __name__ == "__main__":
    test_sessions()
    test_fetch_metadata_and_headers()
    test_private_files()
    test_relocate_moved_apps()
    test_retire_apps()
    test_language()
    print("ALL OK")
