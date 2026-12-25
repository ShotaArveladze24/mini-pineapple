"""Pineapple Hub web app.

Run on the Pi (see deploy/hub-install.sh):
    .venv/bin/uvicorn hub.main:app --host 127.0.0.1 --port 8100 --proxy-headers
"""

import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from starlette.middleware.sessions import SessionMiddleware

from app.i18n import AutoTranslate
from hub import core, i18n, proxy
from hub.core import db, settings
from hub.i18n import t

logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx logs request URLs, which contain bot tokens
log = logging.getLogger("hub")

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(HERE / "templates"))
templates.env.add_extension(AutoTranslate)  # static template text is looked up in hub/locales
templates.env.filters["tr"] = i18n.t  # texts from the database: translated if in the catalogue, escaped
def app_icon(app, size: str = "") -> Markup:
    """The app's picture when the Admin gave it one, else its emoji."""
    keys = app.keys() if hasattr(app, "keys") else ()
    version = app["icon_image"] if "icon_image" in keys else ""
    if version:
        return Markup('<img class="appicon{}" src="/hub/icon/{}?v={}" alt="">').format(
            f" {size}" if size else "", app["slug"], version)
    return Markup.escape(app["icon"] if "icon" in keys else "🧩")


templates.env.globals["icon"] = app_icon
templates.env.globals.update(_=i18n.tm, _t=i18n.tm, _js=i18n.js, lang=i18n.get_lang, LANGUAGES=i18n.LANGUAGES,
                             SHORT_LANG=i18n.SHORT)

admin_throttle = core.Throttle(limit=5, window=15 * 60)    # wrong Admin passwords per IP
admin_all_throttle = core.Throttle(limit=30, window=60 * 60)  # wrong Admin passwords from everywhere together
code_throttle = core.Throttle(limit=10, window=15 * 60)    # code requests per IP
verify_throttle = core.Throttle(limit=20, window=15 * 60)  # code attempts per IP
person_throttle = core.Throttle(limit=15, window=60 * 60)  # wrong codes per Telegram ID, from any address


@asynccontextmanager
async def lifespan(app: FastAPI):
    core.init_db()
    core.seed_apps()
    core.relocate_moved_apps()
    core.retire_apps()
    core.register_later_apps()
    if not settings.admin_password:
        log.warning("No Admin password: set HUB_ADMIN_PASSWORD (or APP_PASSWORD) in .env")
    app.state.http = getattr(app.state, "http", None) or proxy.make_client()
    refresh = asyncio.create_task(core.refresh_from_telegram())
    yield
    refresh.cancel()
    await app.state.http.aclose()


app = FastAPI(title="Pineapple Hub", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


# ------------------------------------------------------------------ helpers

def go(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def csrf_token(request: Request) -> str:
    token = request.session.get("csrf")
    if not token:
        token = secrets.token_urlsafe(24)
        request.session["csrf"] = token
    return token


def check_csrf(request: Request, sent: str) -> None:
    expected = request.session.get("csrf", "")
    if not expected or not secrets.compare_digest(str(sent), expected):
        raise HTTPException(403, t("Your session expired. Reload the page and try again."))


def start_session(request: Request, user_id: int | None = None, admin: bool = False) -> None:
    """A new session after a login: a fresh random id (the old cookie content is dropped)."""
    nxt = request.session.get("next", "")
    with db() as conn:
        core.end_session(conn, request.session.get("sid", ""))
        sid = core.create_session(conn, user_id=user_id, admin=admin, ip=client_ip(request))
    request.session.clear()
    request.session.update(sid=sid, next=nxt)


def identity(request: Request) -> dict | None:
    """Who is logged in, re-read from the database on every request (so changes apply at once)."""
    with db() as conn:
        sess = core.get_session(conn, request.session.get("sid", ""))
        if sess is None:
            return None
        if sess["admin"]:
            tid = core.get_setting(conn, "admin_telegram_id")
            return {"admin": True, "uid": None, "telegram_id": int(tid) if tid.isdigit() else 0,
                    "name": core.get_setting(conn, "admin_name", "Admin") or "Admin",
                    "apps": {a["slug"] for a in core.list_apps(conn, enabled_only=True)},
                    "current": core.get_setting(conn, "admin_app") or None, "lang": core.admin_language(conn)}
        user = core.get_user(conn, sess["user_id"]) if sess["user_id"] else None
        if not user or not user["active"]:
            return None
        return {"admin": False, "uid": user["id"], "telegram_id": user["telegram_id"], "name": user["name"],
                "apps": core.user_app_slugs(conn, user), "current": user["last_app"],
                "lang": user["lang"]}


def render(request: Request, name: str, status_code: int = 200, **ctx) -> HTMLResponse:
    if "me" not in ctx:
        ctx["me"] = identity(request)
    ctx.update(csrf=csrf_token(request), flash=request.session.pop("flash", None), path=request.url.path)
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)


def flash(request: Request, message: str, kind: str = "ok") -> None:
    request.session["flash"] = {"message": message, "kind": kind}


def safe_next(value: str | None) -> str:
    if value and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return ""


def enter_app(request: Request, me: dict, slug: str | None) -> None:
    """The app this person uses now. One app at a time per person: it is stored on the person,
    not on the browser, so every tab and device of theirs follows it (different people can be in
    different apps at the same time)."""
    with db() as conn:
        if me.get("admin"):
            core.set_setting(conn, "admin_app", slug or "")
        else:
            conn.execute("UPDATE users SET last_app = ? WHERE id = ?", (slug, me["uid"]))


def after_login(request: Request) -> RedirectResponse:
    """At every login the person chooses the app to use (a deep link /hub/open/<app> is a choice)."""
    nxt = safe_next(request.session.pop("next", ""))
    me = identity(request)
    if me:
        enter_app(request, me, None)
    if nxt.startswith("/hub/open/"):
        return go(nxt)
    if nxt:
        request.session["next_in_app"] = nxt  # opened after the app is chosen
    return go("/hub")


# ------------------------------------------------------------------ login

@app.get("/hub/login")
def login_page(request: Request):
    if identity(request):
        return go("/hub")
    with db() as conn:
        login_app = core.get_app(conn, core.get_setting(conn, "login_app"))
    return render(request, "login.html", me=None, step="id", bot=login_app["bot_username"] if login_app else "",
                  telegram_ready=bool(login_app), tid=request.cookies.get("hub_tid", ""),
                  admin_mode=request.query_params.get("admin") == "1")


@app.post("/hub/login/code")
async def login_code(request: Request, telegram_id: Annotated[str, Form()] = "", csrf: Annotated[str, Form()] = ""):
    check_csrf(request, csrf)
    tid_text = "".join(ch for ch in telegram_id if ch.isdigit())
    if not tid_text:
        flash(request, t("Type your Telegram ID: it is a number."), "error")
        return go("/hub/login")
    tid = int(tid_text)
    ip = client_ip(request)
    if code_throttle.blocked(ip):
        flash(request, t("Too many requests. Try again in 15 minutes."), "error")
        return go("/hub/login")
    code_throttle.hit(ip)
    with db() as conn:
        user = core.user_by_telegram(conn, tid)
        login_app = core.get_app(conn, core.get_setting(conn, "login_app"))
        code = core.new_code(conn, tid) if user and user["active"] and login_app else None
    request.session["pending_tid"] = tid
    if code and login_app:
        token = core.read_env(login_app["folder"], login_app["token_key"])
        try:
            await core.telegram(token, "sendMessage", chat_id=tid, text=t(
                "🔐 Your Pineapple login code: {code}\n\nIt works for 10 minutes. "
                "If you did not try to log in, ignore this message.", code=code))
        except core.TelegramError as err:
            with db() as conn:
                core.log_activity(conn, f"telegram:{tid}", "Login code not delivered: "
                                  + core.explain_send_error(err, login_app["bot_username"]))
    elif user is None:
        with db() as conn:
            core.log_activity(conn, f"telegram:{tid}", f"Login attempt with an ID that has no access (from {ip})")
    response = go("/hub/login/verify")
    response.set_cookie("hub_tid", str(tid), max_age=365 * 86400, httponly=True, samesite="lax",
                        secure=settings.cookie_secure)
    return response


@app.get("/hub/login/verify")
def verify_page(request: Request):
    if not request.session.get("pending_tid"):
        return go("/hub/login")
    with db() as conn:
        login_app = core.get_app(conn, core.get_setting(conn, "login_app"))
    return render(request, "login.html", me=None, step="code", tid=request.session["pending_tid"],
                  bot=login_app["bot_username"] if login_app else "", telegram_ready=True)


@app.post("/hub/login/verify")
def verify(request: Request, code: Annotated[str, Form()] = "", csrf: Annotated[str, Form()] = ""):
    check_csrf(request, csrf)
    tid = request.session.get("pending_tid")
    if not tid:
        return go("/hub/login")
    ip = client_ip(request)
    if verify_throttle.blocked(ip) or person_throttle.blocked(str(tid)):
        flash(request, t("Too many attempts. Try again in 15 minutes."), "error")
        return go("/hub/login/verify")
    with db() as conn:
        user = core.user_by_telegram(conn, tid)
        ok = bool(user and user["active"]) and core.check_code(conn, tid, code)
        if ok:
            now = datetime.now().isoformat(timespec="seconds")
            conn.execute("UPDATE users SET last_login_at = ?, verified_at = COALESCE(verified_at, ?) WHERE id = ?",
                         (now, now, user["id"]))
            core.log_activity(conn, f"telegram:{tid}", f"{user['name'] or tid} logged in")
    if not ok:
        verify_throttle.hit(ip)
        person_throttle.hit(str(tid))
        flash(request, t("That code is not right or has expired. Check Telegram, or ask for a new code."), "error")
        return go("/hub/login/verify")
    start_session(request, user_id=user["id"])
    return after_login(request)


@app.post("/hub/login/admin")
async def login_admin(request: Request, password: Annotated[str, Form()] = "", csrf: Annotated[str, Form()] = ""):
    check_csrf(request, csrf)
    ip = client_ip(request)
    if admin_throttle.blocked(ip) or admin_all_throttle.blocked("all"):
        flash(request, t("Too many attempts. Try again in 15 minutes."), "error")
        return go("/hub/login?admin=1")
    if settings.admin_password and secrets.compare_digest(password.encode(), settings.admin_password.encode()):
        admin_throttle.clear(ip)
        start_session(request, admin=True)
        with db() as conn:
            core.log_activity(conn, "admin", f"Admin logged in (from {ip})")
        return after_login(request)
    admin_throttle.hit(ip)
    admin_all_throttle.hit("all")
    await asyncio.sleep(1)
    flash(request, t("Wrong password."), "error")
    return go("/hub/login?admin=1")


@app.get("/hub/logout")
def logout(request: Request):
    with db() as conn:
        core.end_session(conn, request.session.get("sid", ""))
    request.session.clear()
    return go("/hub/login")


# ------------------------------------------------------------------ picker and switching

@app.get("/hub")
def picker(request: Request):
    me = identity(request)
    if not me:
        return go("/hub/login")
    with db() as conn:
        apps = [a for a in core.list_apps(conn, enabled_only=True) if a["slug"] in me["apps"]]
    main, folders = core.split_for_picker(apps)
    return render(request, "picker.html", me=me, apps=main, folders=core.FOLDERS, inside=folders,
                  current=me["current"], empty_slots=core.MAIN_TILES - len(main))


@app.get("/hub/other")
def other_folder():
    return go("/hub/folder/other")


@app.get("/hub/folder/{key}")
def folder_page(request: Request, key: str):
    """A folder of the apps page: Tools (with the Admin menu, for the Admin), Knowledge or Other."""
    me = identity(request)
    if not me:
        return go("/hub/login")
    folder = next((f for f in core.FOLDERS if f[0] == key), None)
    if not folder:
        return go("/hub")
    with db() as conn:
        apps = [a for a in core.list_apps(conn, enabled_only=True) if a["slug"] in me["apps"]]
    return render(request, "folder.html", me=me, folder=folder, apps=core.split_for_picker(apps)[1][key],
                  current=me["current"])


@app.get("/hub/icon/{slug}")
def app_icon_file(request: Request, slug: str):
    """An app's picture, for people who are logged in."""
    if not identity(request) or not core.SLUG_RE.match(slug) or not core.icon_path(slug).exists():
        return Response(status_code=404)
    return FileResponse(core.icon_path(slug), media_type="image/png",
                        headers={"Cache-Control": "private, max-age=31536000, immutable"})


@app.get("/hub/open/{slug}")
@app.get("/hub/open/{slug}/{rest:path}")
def open_app(request: Request, slug: str, rest: str = ""):
    """Enter an app (deep links: /hub/open/<app>/<page inside the app>)."""
    me = identity(request)
    if not me:
        request.session["next"] = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return go("/hub/login")
    if slug not in me["apps"]:
        flash(request, t("You do not have access to that app."), "error")
        return go("/hub")
    enter_app(request, me, slug)
    target = "/" + rest.lstrip("/")
    if target == "/" and not request.url.query:
        target = request.session.pop("next_in_app", "") or "/"
    return go(safe_next(target + (f"?{request.url.query}" if request.url.query else "")) or "/")


@app.get("/hub/lang/{code}")
def set_language(request: Request, code: str, next: str = ""):
    """The language of the hub and of every app. Logged in: kept with the person, on all their devices ("auto" =
    follow the browser). On the login page nobody is known yet: a cookie, taken over at the login (hardening)."""
    response = go(safe_next(next) or "/hub")
    if code not in i18n.LANGUAGES and code != "auto":
        return response
    me = identity(request)
    if me:
        with db() as conn:
            core.set_language(conn, me["uid"], "" if code == "auto" else code)
        response.delete_cookie("hub_lang")
    elif code != "auto":
        response.set_cookie("hub_lang", code, max_age=365 * 86400, httponly=True, samesite="lax",
                            secure=settings.cookie_secure)
    return response


def own_language(request: Request) -> tuple[str, bool]:
    """The language this person chose ("" = none), and whether the login page's cookie has now done its job."""
    cookie = request.cookies.get("hub_lang", "")
    me = identity(request)
    if not me:
        return cookie, False
    if cookie in i18n.LANGUAGES and not me["lang"] and not request.url.path.startswith("/hub/lang/"):
        with db() as conn:
            core.set_language(conn, me["uid"], cookie)
        return cookie, True
    return me["lang"], bool(cookie)


@app.get("/hub/api/apps/{slug}/telegram-ids")
def app_telegram_ids(request: Request, slug: str):
    """For an app's Telegram bot: who may use it, as set in the Admin menu. The app proves itself
    with its link key (X-Hub-Secret), like the hub does towards the app."""
    with db() as conn:
        target = core.get_app(conn, slug)
        sent = request.headers.get("x-hub-secret", "")
        if not target or not target["secret"] or not secrets.compare_digest(sent.encode(), target["secret"].encode()):
            return Response(status_code=403)
        return {"app": slug, "telegram_ids": core.telegram_ids_for_app(conn, slug)}


@app.get("/hub/healthz")
def healthz():
    return {"ok": True}


# ------------------------------------------------------------------ errors

@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    titles = {403: t("Request blocked"), 404: t("Not found")}
    return render(request, "message.html", status_code=exc.status_code,
                  title=titles.get(exc.status_code, t("Something went wrong")),
                  detail=exc.detail if isinstance(exc.detail, str) else "")


# ------------------------------------------------------------------ admin and static (before the catch-all)

from hub.admin import router as admin_router  # noqa: E402

app.include_router(admin_router)
app.mount("/hub/static", StaticFiles(directory=str(HERE / "static")), name="hub-static")


# ------------------------------------------------------------------ everything else goes to the current app

@app.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
               include_in_schema=False)
async def to_app(request: Request, path: str):
    if path == "hub" or path.startswith("hub/"):
        raise HTTPException(404, t("That page does not exist."))
    me = identity(request)
    if not me:
        if request.method == "GET":
            request.session["next"] = "/" + path + (f"?{request.url.query}" if request.url.query else "")
            return go("/hub/login")
        return Response("Not logged in", status_code=401)
    slug = me["current"]
    if slug not in me["apps"]:  # not chosen yet since the login, or no longer allowed
        if request.method == "GET":
            request.session["next_in_app"] = "/" + path + (f"?{request.url.query}" if request.url.query else "")
        return go("/hub")
    with db() as conn:
        target = core.get_app(conn, slug)
    response = await proxy.forward(request, request.app.state.http, target, me)
    if response is None:
        return render(request, "message.html", status_code=502, me=me, title=t("{app} is not responding", app=target["name"]),
                      detail=t("It may be restarting: wait a few seconds and reload. If it lasts, the Admin can "
                               "check it in the Admin menu."), show_apps=True)
    return response


@app.middleware("http")
async def speak_their_language(request: Request, call_next):  # inside the session: it needs to know who it is
    chosen, cookie_used = ("", False) if request.url.path.startswith(LOADABLE) else own_language(request)
    token = i18n.use(i18n.pick(chosen, request.headers.get("accept-language")))
    try:
        response = await call_next(request)
    finally:
        i18n.reset(token)
    if cookie_used:
        response.delete_cookie("hub_lang")
    return response


# Added after the ones that need it: the session is available in them
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    max_age=settings.session_days * 86400,
    same_site="lax",
    session_cookie="hub_session",
    https_only=settings.cookie_secure,
)


# Hub addresses that pages and scripts may load (pictures, styles, the apps' bots): everything else under /hub is
# a page, opened only by the person themselves (a link, a typed address, a form)
LOADABLE = ("/hub/static/", "/hub/icon/", "/hub/healthz", "/hub/api/")


def is_hub_path(path: str) -> bool:
    return path == "/hub" or path.startswith("/hub/")


def unwanted_hub_request(request: Request) -> bool:
    """All the apps share the hub's address, so a script in any app page could otherwise read the hub's pages (the
    Admin menu too), send its forms, or switch the person to another app in a hidden frame and read that app.
    Browsers say how a request was made (Fetch Metadata): hub pages answer only when the browser is opening them
    as a page, and the hub's forms only when they come from the hub's own pages. Browsers that do not say it
    (old ones, scripts outside a browser) are let through: the login and the CSRF token still protect them."""
    path = request.url.path
    if not is_hub_path(path) or path.startswith(LOADABLE):
        return False
    site = request.headers.get("sec-fetch-site")
    mode = request.headers.get("sec-fetch-mode")
    dest = request.headers.get("sec-fetch-dest")
    if site is None and mode is None and dest is None:
        return False
    if mode is not None and mode != "navigate":
        return True
    if dest is not None and dest != "document":
        return True
    return request.method not in ("GET", "HEAD") and site not in (None, "same-origin")


HUB_CSP = "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"


@app.middleware("http")
async def hardening(request: Request, call_next):
    if unwanted_hub_request(request):
        return Response("Blocked: open this page directly.", status_code=403, media_type="text/plain",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
    response = await call_next(request)
    if is_hub_path(request.url.path):
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("Content-Security-Policy", HUB_CSP)
        # Hub pages get their own browsing group: a window an app page opens on a hub page cannot reach into it
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    if request.url.scheme == "https":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response


