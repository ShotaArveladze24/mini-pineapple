"""Entry point: FastAPI web app + Telegram bot + reminder loop in one process.

Run with:  uvicorn app.main:app --host 0.0.0.0 --port 8000
(one worker only - the bot must not be started twice)
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import unquote

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from . import i18n

from .config import settings
from .db import init_db
from .reminders import reminder_loop
from .web import router
from .web_more import router as more_router
from .web_todo import router as todo_router
from .web_backup import router as backup_router
from .web_doctors import router as doctors_router
from .web_finance import router as finance_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("mini_pineapple")


async def bot_supervisor(app: FastAPI) -> None:
    """Start the Telegram bot, retrying while the network is not ready (e.g. at boot)."""
    from telegram import Update
    from telegram.error import InvalidToken

    from .bot import COMMANDS, build_application

    while True:
        bot_app = build_application()
        try:
            await bot_app.initialize()
            await bot_app.start()
            await bot_app.updater.start_polling(allowed_updates=Update.ALL_TYPES)
            try:
                from telegram import BotCommand

                from .bot_more import COMMANDS_MORE

                extra = [BotCommand(n, d) for n, d in COMMANDS_MORE]
                await bot_app.bot.set_my_commands((extra + list(COMMANDS))[:100])
            except Exception as exc:
                log.warning("Could not set bot commands: %s", exc)
            app.state.bot = bot_app
            app.state.bot_username = bot_app.bot.username
            log.info("Telegram bot started as @%s", bot_app.bot.username)
            return
        except InvalidToken:
            log.error("Telegram token is invalid - bot disabled. Check TELEGRAM_BOT_TOKEN in .env")
            app.state.bot_error = "Invalid token"
            return
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Telegram bot could not start (%s), retrying in 30 s", exc)
            app.state.bot_error = str(exc)
            try:
                await bot_app.shutdown()
            except Exception:
                pass
            await asyncio.sleep(30)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    from .db import SessionLocal
    from .services import kv_get

    from . import todo

    with SessionLocal() as s:
        i18n.set_site_language(kv_get(s, "language", "en"))
        todo.sync_calendar(s)  # to-do deadlines in the Calendar (also for tasks created before this existed)
    app.state.bot = None
    app.state.bot_username = ""
    app.state.bot_error = ""
    from .gcal import sync_loop

    from .backup import backup_loop

    tasks = [asyncio.create_task(reminder_loop(app)), asyncio.create_task(sync_loop()), asyncio.create_task(backup_loop())]
    if settings.telegram_enabled:
        tasks.append(asyncio.create_task(bot_supervisor(app)))
    else:
        log.info("Telegram bot disabled")
    if not settings.app_password:
        log.warning("APP_PASSWORD is empty: the web interface has NO login!")
    elif settings.app_password == "change-me":
        log.warning("APP_PASSWORD is still 'change-me' - please change it in .env")
    elif len(settings.app_password) < 12:
        log.warning("APP_PASSWORD is short - use at least 12 characters if the site is reachable from the internet")
    yield
    for t in tasks:
        t.cancel()
    bot_app = app.state.bot
    if bot_app:
        await bot_app.updater.stop()
        await bot_app.stop()
        await bot_app.shutdown()


app = FastAPI(title="Mini Pineapple", lifespan=lifespan, docs_url=None, redoc_url=None)

PUBLIC_PREFIXES = ("/login", "/static", "/healthz")


@app.middleware("http")
async def require_login(request: Request, call_next):
    # the web follows the person's language in the hub, else the one chosen in Settings; the bot stays English
    hub_lang = request.headers.get("x-hub-lang", "") if settings.hub_secret and _from_hub(request) else ""
    lang = i18n.use(hub_lang if hub_lang in i18n.LANGUAGES else i18n.site_language)
    try:
        return await _guarded(request, call_next)
    finally:
        i18n._current.reset(lang)


def _from_hub(request: Request) -> bool:
    sent = request.headers.get("x-hub-secret", "")
    return bool(sent) and secrets.compare_digest(sent.encode(), settings.hub_secret.encode())


async def _guarded(request: Request, call_next):
    if settings.hub_secret:
        # Behind Pineapple Hub: the hub has logged the user in and says who it is
        if _from_hub(request):
            request.state.hub_user = unquote(request.headers.get("x-hub-name", "")) or request.headers.get("x-hub-user", "")
        elif not request.url.path.startswith(("/static", "/healthz")):
            return _hub_only_page()
    elif settings.app_password and not request.url.path.startswith(PUBLIC_PREFIXES):
        if not request.session.get("auth"):
            return RedirectResponse("/login", status_code=303)
    response = await call_next(request)
    # Basic hardening for when the site is reachable from the internet
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if settings.cookie_secure:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response


def _hub_only_page() -> HTMLResponse:
    from html import escape

    title = i18n.t("Open Mini Pineapple from the apps page")
    link = (settings.public_url.split("/hub/")[0] + "/hub") if settings.public_url else ""
    body = (
        f'<!doctype html><html lang="{i18n.get_lang()}"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(title)} · 🍍</title>'
        f'<link rel="stylesheet" href="/static/style.css"></head><body><main><div class="card" style="margin-top:2rem">'
        f"<h1>🍍 {escape(title)}</h1><p>{escape(i18n.t('Log in on the apps page, then choose Mini Pineapple.'))}</p>"
        + (f'<p><a class="btn" href="{escape(link)}">{escape(i18n.t("Go to the apps page"))}</a></p>' if link else "")
        + "</div></main></body></html>"
    )
    return HTMLResponse(body, status_code=403, headers={"X-Hub-Required": "1"})


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    """Errors as a small page in the chosen language instead of raw JSON (JSON for API-like callers)."""
    if "text/html" not in request.headers.get("accept", ""):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))
    from html import escape

    titles = {400: i18n.N_("Something is not right"), 404: i18n.N_("Not found"), 405: i18n.N_("Not allowed"),
              413: i18n.N_("File too large")}
    title = i18n.t(titles.get(exc.status_code, i18n.N_("Something went wrong")))
    detail = exc.detail if exc.detail and exc.detail != title and isinstance(exc.detail, str) else ""
    if detail in ("Not Found", "Method Not Allowed", "Bad Request"):
        detail = ""
    body = (
        f'<!doctype html><html lang="{i18n.get_lang()}"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(title)} · 🍍</title>'
        f'<link rel="stylesheet" href="/static/style.css"></head><body><main><div class="card" style="margin-top:2rem">'
        f"<h1>🍍 {escape(title)}</h1>{f'<p>{escape(detail)}</p>' if detail else ''}"
        f'<p><a class="btn" href="javascript:history.back()">← {escape(i18n.t("Back"))}</a> '
        f'<a class="btn ghost" href="/">{escape(i18n.t("Home"))}</a></p></div></main></body></html>'
    )
    return HTMLResponse(body, status_code=exc.status_code, headers=getattr(exc, "headers", None))


# Added after the auth middleware so it wraps it (sessions are available inside)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    max_age=60 * 60 * 24 * 60,
    same_site="lax",
    session_cookie="mp_session",
    https_only=settings.cookie_secure,
)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
app.include_router(router)
app.include_router(more_router)
app.include_router(todo_router)
app.include_router(backup_router)
app.include_router(doctors_router)
app.include_router(finance_router)
