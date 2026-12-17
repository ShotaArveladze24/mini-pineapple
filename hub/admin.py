"""Admin menu: users and their apps, apps and their Telegram bots, hub settings, activity."""

import asyncio
import re
import secrets
import sys
import time
from typing import Annotated

import httpx
from fastapi import APIRouter, Form, HTTPException, Request

from hub import core
from hub.core import db, settings
from hub.i18n import t

router = APIRouter(prefix="/hub/admin")

TOKEN_RE = re.compile(r"^\d{5,15}:[A-Za-z0-9_-]{30,64}$")


def _main():
    from hub import main  # late import: main imports this module

    return main


def require_admin(request: Request) -> dict:
    me = _main().identity(request)
    if not me or not me["admin"]:
        raise HTTPException(403, t("Only the Admin can open this page."))
    return me


def admin_form(request: Request, csrf: str) -> dict:
    me = require_admin(request)
    _main().check_csrf(request, csrf)
    return me


def page(request: Request, name: str, **ctx):
    return _main().render(request, name, me=require_admin(request), folders=core.FOLDERS, **ctx)


def flash(request: Request, message: str, kind: str = "ok") -> None:
    _main().flash(request, message, kind)


go = lambda url: _main().go(url)  # noqa: E731


def login_bot(conn):
    """(app row, token) of the bot that sends login codes and messages from the hub."""
    app = core.get_app(conn, core.get_setting(conn, "login_app"))
    if not app:
        return None, ""
    return app, core.read_env(app["folder"], app["token_key"])


def public_url(request: Request) -> str:
    return f"{request.url.scheme}://{request.headers.get('host', '')}"


async def send_welcome(request: Request, telegram_id: int) -> tuple[bool, str]:
    with db() as conn:
        app, token = login_bot(conn)
    if not app:
        return False, t("No bot is chosen for login codes yet (Admin → Settings).")
    try:
        await core.telegram(token, "sendMessage", chat_id=telegram_id, text=t(
            "👋 You now have access to the Pineapple apps.\n\nOpen {url} and log in "
            "with your Telegram ID: {id}\nA code will arrive here, in this chat.",
            url=public_url(request) + "/hub/login", id=telegram_id))
        return True, t("Welcome message delivered on Telegram.")
    except core.TelegramError as err:
        return False, core.explain_send_error(err, app["bot_username"])


async def telegram_name(telegram_id: int) -> str:
    with db() as conn:
        app, token = login_bot(conn)
    if not app:
        return ""
    try:
        chat = await core.telegram(token, "getChat", chat_id=telegram_id)
    except core.TelegramError:
        return ""
    return " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x) or chat.get("username", "")


# ------------------------------------------------------------------ users

@router.get("")
def admin_home(request: Request):
    require_admin(request)
    return go("/hub/admin/users")


@router.get("/users")
def users_page(request: Request):
    with db() as conn:
        users = conn.execute("SELECT * FROM users ORDER BY active DESC, name COLLATE NOCASE, telegram_id").fetchall()
        apps = core.list_apps(conn)
        grants = {}
        for u in users:
            grants[u["id"]] = core.user_app_slugs(conn, u)
        app, token = login_bot(conn)
    return page(request, "admin_users.html", users=users, apps=apps, grants=grants,
                login_app=app, bot_ready=bool(token))


@router.post("/users")
async def add_user(request: Request, csrf: Annotated[str, Form()] = "", telegram_id: Annotated[str, Form()] = "",
                   name: Annotated[str, Form()] = "", all_apps: Annotated[str, Form()] = "",
                   apps: Annotated[list[str], Form()] = [], notify: Annotated[str, Form()] = ""):
    admin_form(request, csrf)
    digits = "".join(ch for ch in telegram_id if ch.isdigit())
    if not digits or len(digits) > 15:
        flash(request, t("The Telegram ID is a number, like 123456789."), "error")
        return go("/hub/admin/users")
    tid = int(digits)
    with db() as conn:
        if core.user_by_telegram(conn, tid):
            flash(request, t("That Telegram ID is already in the list."), "error")
            return go("/hub/admin/users")
    name = name.strip()[:80] or await telegram_name(tid)
    with db() as conn:
        cur = conn.execute("INSERT INTO users (telegram_id, name, all_apps) VALUES (?, ?, ?)",
                           (tid, name, 1 if all_apps else 0))
        core.set_grants(conn, cur.lastrowid, set(apps))
        core.log_activity(conn, "admin", f"Added user {name or tid}")
    message = t("Added {name}.", name=name or tid)
    kind = "ok"
    if notify:
        ok, text = await send_welcome(request, tid)
        message += " " + text
        kind = "ok" if ok else "error"
    flash(request, message, kind)
    return go("/hub/admin/users")


@router.post("/users/bulk")
def bulk_users(request: Request, csrf: Annotated[str, Form()] = "", action: Annotated[str, Form()] = "",
               ids: Annotated[list[int], Form()] = []):
    admin_form(request, csrf)
    with db() as conn:
        targets = ids or [r["id"] for r in conn.execute("SELECT id FROM users").fetchall()]
        if action == "all_apps":
            conn.executemany("UPDATE users SET all_apps = 1 WHERE id = ?", [(i,) for i in targets])
            text = "now have every app, including the ones added later"
        elif action == "activate":
            conn.executemany("UPDATE users SET active = 1 WHERE id = ?", [(i,) for i in targets])
            text = "can log in again"
        elif action == "deactivate":
            conn.executemany("UPDATE users SET active = 0 WHERE id = ?", [(i,) for i in targets])
            text = "are blocked (they are logged out at their next click)"
        else:
            raise HTTPException(400, t("Unknown action"))
        core.log_activity(conn, "admin", f"Bulk {action} on {len(targets)} user(s)")
    flash(request, f"{len(targets)} user(s) {text}.")
    return go("/hub/admin/users")


def _user_or_404(conn, user_id: int):
    user = core.get_user(conn, user_id)
    if not user:
        raise HTTPException(404, t("That user does not exist."))
    return user


@router.get("/users/{user_id}")
def user_page(request: Request, user_id: int):
    with db() as conn:
        user = _user_or_404(conn, user_id)
        apps = core.list_apps(conn)
        granted = {r["app_slug"] for r in conn.execute("SELECT app_slug FROM grants WHERE user_id = ?", (user_id,))}
        history = conn.execute("SELECT * FROM activity WHERE who = ? ORDER BY id DESC LIMIT 15",
                               (f"telegram:{user['telegram_id']}",)).fetchall()
    return page(request, "admin_user.html", user=user, apps=apps, granted=granted, history=history)


@router.post("/users/{user_id}")
def save_user(request: Request, user_id: int, csrf: Annotated[str, Form()] = "", name: Annotated[str, Form()] = "",
              active: Annotated[str, Form()] = "", all_apps: Annotated[str, Form()] = "",
              apps: Annotated[list[str], Form()] = []):
    admin_form(request, csrf)
    with db() as conn:
        user = _user_or_404(conn, user_id)
        conn.execute("UPDATE users SET name = ?, active = ?, all_apps = ? WHERE id = ?",
                     (name.strip()[:80], 1 if active else 0, 1 if all_apps else 0, user_id))
        core.set_grants(conn, user_id, set(apps))
        core.log_activity(conn, "admin", f"Changed access of {name.strip() or user['telegram_id']}")
    flash(request, t("Saved. The change applies at the user's next click."))
    return go(f"/hub/admin/users/{user_id}")


@router.post("/users/{user_id}/message")
async def message_user(request: Request, user_id: int, csrf: Annotated[str, Form()] = ""):
    admin_form(request, csrf)
    with db() as conn:
        user = _user_or_404(conn, user_id)
    ok, text = await send_welcome(request, user["telegram_id"])
    flash(request, text, "ok" if ok else "error")
    return go(f"/hub/admin/users/{user_id}")


@router.post("/users/{user_id}/delete")
def delete_user(request: Request, user_id: int, csrf: Annotated[str, Form()] = ""):
    admin_form(request, csrf)
    with db() as conn:
        user = _user_or_404(conn, user_id)
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        conn.execute("DELETE FROM codes WHERE telegram_id = ?", (user["telegram_id"],))
        core.log_activity(conn, "admin", f"Removed user {user['name'] or user['telegram_id']}")
    flash(request, t("User removed. Their data inside the apps is kept."))
    return go("/hub/admin/users")


# ------------------------------------------------------------------ access (people x apps)

def _parse_ids(text: str) -> tuple[list[int], list[str]]:
    ids, bad = [], []
    for part in re.split(r"[,;\s]+", text or ""):
        if not part:
            continue
        if part.isdigit() and len(part) <= 15:
            ids.append(int(part))
        else:
            bad.append(part[:20])
    return list(dict.fromkeys(ids)), bad


@router.get("/access")
def access_page(request: Request):
    with db() as conn:
        users = conn.execute("SELECT * FROM users ORDER BY active DESC, name COLLATE NOCASE, telegram_id").fetchall()
        apps = core.list_apps(conn)
        granted = {u["id"]: set() for u in users}
        for r in conn.execute("SELECT user_id, app_slug FROM grants"):
            granted.setdefault(r["user_id"], set()).add(r["app_slug"])
        in_env = {a["slug"]: core.env_allowed_ids(conn, a["slug"]) for a in apps}
        known = {u["telegram_id"] for u in users}
        missing = {slug: sorted(ids - known) for slug, ids in in_env.items() if ids - known}
        counts = {a["slug"]: len(core.telegram_ids_for_app(conn, a["slug"])) for a in apps}
        admin_tid = core.get_setting(conn, "admin_telegram_id")
    return page(request, "admin_access.html", users=users, apps=apps, granted=granted, in_env=in_env,
                missing=missing, counts=counts, admin_tid=admin_tid)


@router.post("/access")
async def save_access(request: Request):
    form = await request.form()
    admin_form(request, str(form.get("csrf", "")))
    rows = [int(v) for v in form.getlist("row") if str(v).isdigit()]
    changed = 0
    with db() as conn:
        for uid in rows:
            user = core.get_user(conn, uid)
            if not user:
                continue
            slugs = {str(v) for v in form.getlist(f"g:{uid}")}
            all_apps = 1 if form.get(f"all:{uid}") else 0
            active = 1 if form.get(f"active:{uid}") else 0
            before = ({r["app_slug"] for r in conn.execute("SELECT app_slug FROM grants WHERE user_id = ?", (uid,))},
                      user["all_apps"], user["active"])
            if before == (slugs & {a["slug"] for a in core.list_apps(conn)}, all_apps, active):
                continue
            conn.execute("UPDATE users SET all_apps = ?, active = ? WHERE id = ?", (all_apps, active, uid))
            core.set_grants(conn, uid, slugs)
            changed += 1
        if changed:
            core.log_activity(conn, "admin", f"Changed app access of {changed} person(s)")
    flash(request, t("Saved for {n} person(s). Apps and bots follow within a minute.", n=changed) if changed
          else t("Nothing changed."))
    return go("/hub/admin/access")


@router.post("/access/grant")
async def grant_access(request: Request, csrf: Annotated[str, Form()] = "", telegram_ids: Annotated[str, Form()] = "",
                       apps: Annotated[list[str], Form()] = [], all_apps: Annotated[str, Form()] = "",
                       notify: Annotated[str, Form()] = ""):
    admin_form(request, csrf)
    ids, bad = _parse_ids(telegram_ids)
    if bad or not ids:
        flash(request, t("A Telegram ID is a number, like 123456789. Separate several IDs with commas."), "error")
        return go("/hub/admin/access")
    if not apps and not all_apps:
        flash(request, t("Tick at least one app."), "error")
        return go("/hub/admin/access")
    added, updated, new_ids = 0, 0, []
    with db() as conn:
        known = {a["slug"] for a in core.list_apps(conn)}
        for tid in ids:
            user = core.user_by_telegram(conn, tid)
            if user:
                uid = user["id"]
                conn.execute("UPDATE users SET active = 1, all_apps = MAX(all_apps, ?) WHERE id = ?",
                             (1 if all_apps else 0, uid))
                updated += 1
            else:
                uid = conn.execute("INSERT INTO users (telegram_id, all_apps) VALUES (?, ?)",
                                   (tid, 1 if all_apps else 0)).lastrowid
                added += 1
                new_ids.append(tid)
            conn.executemany("INSERT OR IGNORE INTO grants (user_id, app_slug) VALUES (?, ?)",
                             [(uid, s) for s in sorted(set(apps) & known)])
        core.log_activity(conn, "admin", f"Granted apps to {len(ids)} Telegram ID(s)")
    for tid in new_ids:
        name = await telegram_name(tid)
        if name:
            with db() as conn:
                conn.execute("UPDATE users SET name = ? WHERE telegram_id = ? AND name = ''", (name[:80], tid))
    message, kind = t("Access given: {added} new, {updated} already in the list.", added=added, updated=updated), "ok"
    if notify:
        for tid in new_ids:
            ok, text = await send_welcome(request, tid)
            if not ok:
                message, kind = message + " " + text, "error"
    flash(request, message, kind)
    return go("/hub/admin/access")


@router.post("/access/import/{slug}")
def import_env_people(request: Request, slug: str, csrf: Annotated[str, Form()] = ""):
    admin_form(request, csrf)
    with db() as conn:
        _app_or_404(conn, slug)
        n = core.grant_env_people(conn, slug)
        core.log_activity(conn, "admin", f"Added {n} person(s) from the settings of {slug}")
    flash(request, t("{n} person(s) added.", n=n))
    return go("/hub/admin/access")


@router.post("/access/{user_id}/remove")
def remove_person(request: Request, user_id: int, csrf: Annotated[str, Form()] = ""):
    admin_form(request, csrf)
    with db() as conn:
        user = _user_or_404(conn, user_id)
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        conn.execute("DELETE FROM codes WHERE telegram_id = ?", (user["telegram_id"],))
        core.log_activity(conn, "admin", f"Removed user {user['name'] or user['telegram_id']}")
    flash(request, t("User removed. Their data inside the apps is kept."))
    return go("/hub/admin/access")


# ------------------------------------------------------------------ apps

async def app_status(request: Request, app) -> dict:
    """Is the app answering, and does it refuse visitors that skip the hub?"""
    client: httpx.AsyncClient = request.app.state.http
    base = app["upstream"].rstrip("/")
    status = {"up": False, "protected": None}
    try:
        r = await client.get(base + "/", headers={"x-hub-secret": app["secret"], "x-hub-user": "0",
                                                  "x-hub-app": app["slug"]}, timeout=3)
        status["up"] = r.status_code < 500
        r2 = await client.get(base + "/", timeout=3)
        status["protected"] = r2.headers.get("x-hub-required") == "1"
    except httpx.HTTPError:
        pass
    return status


@router.get("/apps")
async def apps_page(request: Request):
    require_admin(request)
    with db() as conn:
        apps = core.list_apps(conn)
        login_slug = core.get_setting(conn, "login_app")
    statuses = await asyncio.gather(*(app_status(request, a) for a in apps))
    tokens = {a["slug"]: core.mask_token(core.read_env(a["folder"], a["token_key"])) for a in apps}
    return page(request, "admin_apps.html", apps=apps, statuses=dict(zip([a["slug"] for a in apps], statuses)),
                tokens=tokens, login_slug=login_slug)


def _clean_app_form(form: dict) -> dict:
    upstream = form["upstream"].strip().rstrip("/")
    if not re.match(r"^http://(127\.0\.0\.1|localhost|\[::1\]):\d{2,5}$", upstream):
        raise ValueError(t("The address must be a local one, like http://127.0.0.1:8002."))
    token_key = form["token_key"].strip() or "TELEGRAM_BOT_TOKEN"
    if not core.ENV_KEY_RE.match(token_key):
        raise ValueError(t("The token setting name may contain only capital letters, digits and _."))
    folder = form["folder"].strip()
    if folder:
        core.env_path(folder)  # raises EnvError when outside the allowed folder
    return {
        "name": form["name"].strip()[:60] or "App", "icon": form["icon"].strip()[:8] or "🧩",
        "description": form["description"].strip()[:200], "upstream": upstream, "folder": folder,
        "token_key": token_key, "services": ", ".join(core.parse_services(form["services"])),
        "enabled": 1 if form.get("enabled") else 0, "floating_button": 1 if form.get("floating_button") else 0,
        "section": form.get("section", "") if form.get("section", "") in core.SECTIONS else "",
        "position": int(form["position"]) if str(form.get("position", "")).lstrip("-").isdigit() else 0,
    }


APP_FIELDS = ("name", "icon", "description", "upstream", "folder", "token_key", "services", "position")


async def _apply_icon(form, slug: str) -> str | None:
    """The picture chosen in the form (saved, returns its new version), "" when removed, None when unchanged."""
    if form.get("icon_remove"):
        core.delete_icon(slug)
        return ""
    upload = form.get("icon_file")
    if upload is None or isinstance(upload, str) or not getattr(upload, "filename", ""):
        return None
    data = await upload.read(core.ICON_MAX_BYTES + 1)
    return core.save_icon(slug, data)


@router.get("/apps/new")
def new_app_page(request: Request):
    return page(request, "admin_app.html", app=None, token="", status=None, slug="")


@router.post("/apps/new")
async def create_app(request: Request):
    form = await request.form()
    admin_form(request, str(form.get("csrf", "")))
    slug = str(form.get("slug", "")).strip().lower()
    data = {k: str(form.get(k, "")) for k in APP_FIELDS + ("enabled", "floating_button", "section")}
    try:
        if not core.SLUG_RE.match(slug) or slug == "hub":
            raise ValueError(t("The short name may contain only small letters, digits and -, like 'garden'."))
        clean = _clean_app_form(data)
        with db() as conn:
            if core.get_app(conn, slug):
                raise ValueError(t("Another app already uses that short name."))
    except (ValueError, core.EnvError) as err:
        flash(request, str(err), "error")
        return page(request, "admin_app.html", app=data | {"slug": slug}, token="", status=None, slug=slug,
                    is_new=True)
    secret = secrets.token_hex(24)
    with db() as conn:
        conn.execute(
            "INSERT INTO apps (slug, name, icon, description, upstream, folder, token_key, services, enabled, "
            "floating_button, position, secret, in_other, section) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (slug, clean["name"], clean["icon"], clean["description"], clean["upstream"], clean["folder"],
             clean["token_key"], clean["services"], clean["enabled"], clean["floating_button"], clean["position"],
             secret, int(bool(clean["section"])), clean["section"]))
        core.log_activity(conn, "admin", f"Added app {clean['name']}")
    text = f"{clean['name']} added."
    try:
        version = await _apply_icon(form, slug)
        if version:
            with db() as conn:
                conn.execute("UPDATE apps SET icon_image = ? WHERE slug = ?", (version, slug))
    except core.IconError as err:
        text += f" {err}"
    if clean["folder"]:
        try:
            core.write_env(clean["folder"], "HUB_SECRET", secret)
            text += " Its link key was written to its .env: restart it to apply."
        except (core.EnvError, OSError) as err:
            text += f" The link key could not be written to its .env ({err})."
    flash(request, text)
    return go(f"/hub/admin/apps/{slug}")


def _app_or_404(conn, slug: str):
    app = core.get_app(conn, slug)
    if not app:
        raise HTTPException(404, t("That app does not exist."))
    return app


@router.get("/apps/{slug}")
async def app_page(request: Request, slug: str):
    require_admin(request)
    with db() as conn:
        app = _app_or_404(conn, slug)
        users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    token = core.read_env(app["folder"], app["token_key"])
    return page(request, "admin_app.html", app=app, slug=slug, token=core.mask_token(token),
                status=await app_status(request, app), users=users,
                secret_written=bool(app["folder"]) and core.read_env(app["folder"], "HUB_SECRET") == app["secret"])


@router.post("/apps/{slug}")
async def save_app(request: Request, slug: str):
    form = await request.form()
    admin_form(request, str(form.get("csrf", "")))
    data = {k: str(form.get(k, "")) for k in APP_FIELDS + ("enabled", "floating_button", "section")}
    with db() as conn:
        _app_or_404(conn, slug)
    try:
        clean = _clean_app_form(data)
    except (ValueError, core.EnvError) as err:
        flash(request, str(err), "error")
        return go(f"/hub/admin/apps/{slug}")
    with db() as conn:
        conn.execute(
            "UPDATE apps SET name=?, icon=?, description=?, upstream=?, folder=?, token_key=?, services=?, "
            "enabled=?, floating_button=?, position=?, in_other=?, section=? WHERE slug=?",
            (clean["name"], clean["icon"], clean["description"], clean["upstream"], clean["folder"],
             clean["token_key"], clean["services"], clean["enabled"], clean["floating_button"], clean["position"],
             int(bool(clean["section"])), clean["section"], slug))
        core.log_activity(conn, "admin", f"Changed app {clean['name']}")
    try:
        version = await _apply_icon(form, slug)
    except core.IconError as err:
        flash(request, t("Saved, but the picture was not changed: {error}", error=str(err)), "error")
        return go(f"/hub/admin/apps/{slug}")
    if version is not None:
        with db() as conn:
            conn.execute("UPDATE apps SET icon_image = ? WHERE slug = ?", (version, slug))
            core.log_activity(conn, "admin", f"{'New picture' if version else 'Picture removed'} for app {clean['name']}")
    flash(request, t("Saved."))
    return go(f"/hub/admin/apps/{slug}")


@router.post("/apps/{slug}/token")
async def save_token(request: Request, slug: str, csrf: Annotated[str, Form()] = "",
                     token: Annotated[str, Form()] = ""):
    admin_form(request, csrf)
    token = token.strip()
    with db() as conn:
        app = _app_or_404(conn, slug)
    if not TOKEN_RE.match(token):
        flash(request, t("That does not look like a bot token from @BotFather (digits, a colon, then letters)."),
              "error")
        return go(f"/hub/admin/apps/{slug}")
    try:
        bot = await core.telegram(token, "getMe")
    except core.TelegramError as err:
        flash(request, t("Telegram did not accept this token: {error}", error=err), "error")
        return go(f"/hub/admin/apps/{slug}")
    try:
        core.write_env(app["folder"], app["token_key"], token)
    except (core.EnvError, OSError) as err:
        flash(request, t("The token is valid but could not be saved: {error}", error=err), "error")
        return go(f"/hub/admin/apps/{slug}")
    with db() as conn:
        conn.execute("UPDATE apps SET bot_username = ? WHERE slug = ?", (bot.get("username", ""), slug))
        core.log_activity(conn, "admin", f"Changed the Telegram bot of {app['name']} to @{bot.get('username', '')}")
    flash(request, t("Bot @{bot} saved in the app's .env. Restart the app to use it.", bot=bot.get("username", "")))
    return go(f"/hub/admin/apps/{slug}")


@router.post("/apps/{slug}/check-bot")
async def check_bot(request: Request, slug: str, csrf: Annotated[str, Form()] = ""):
    admin_form(request, csrf)
    with db() as conn:
        app = _app_or_404(conn, slug)
    try:
        bot = await core.telegram(core.read_env(app["folder"], app["token_key"]), "getMe")
    except core.TelegramError as err:
        flash(request, t("Bot check failed: {error}", error=err), "error")
        return go(f"/hub/admin/apps/{slug}")
    with db() as conn:
        conn.execute("UPDATE apps SET bot_username = ? WHERE slug = ?", (bot.get("username", ""), slug))
    flash(request, t("The bot works: @{bot}.", bot=bot.get("username", "")))
    return go(f"/hub/admin/apps/{slug}")


@router.post("/apps/{slug}/secret")
def write_secret(request: Request, slug: str, csrf: Annotated[str, Form()] = "", renew: Annotated[str, Form()] = ""):
    admin_form(request, csrf)
    with db() as conn:
        app = _app_or_404(conn, slug)
        secret = secrets.token_hex(24) if renew else app["secret"]
        try:
            core.write_env(app["folder"], "HUB_SECRET", secret)
        except (core.EnvError, OSError) as err:
            flash(request, t("Could not write the link key: {error}", error=err), "error")
            return go(f"/hub/admin/apps/{slug}")
        conn.execute("UPDATE apps SET secret = ? WHERE slug = ?", (secret, slug))
        core.log_activity(conn, "admin", f"Wrote the link key of {app['name']}")
    flash(request, t("Link key written to the app's .env. Restart the app to apply it."))
    return go(f"/hub/admin/apps/{slug}")


async def restart_units(units: list[str]) -> list[tuple[str, bool, str]]:
    results = []
    for unit in units:
        if sys.platform.startswith("win"):
            results.append((unit, False, t("Restarting works only on the Pi.")))
            continue
        cmd = ["systemctl", "--user", "restart", unit[5:]] if unit.startswith("user:") else \
            ["sudo", "-n", "systemctl", "restart", unit]
        try:
            proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE,
                                                        stderr=asyncio.subprocess.STDOUT)
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=60)
        except (OSError, asyncio.TimeoutError) as err:
            results.append((unit, False, str(err) or t("timed out")))
            continue
        text = out.decode(errors="replace").strip()[-300:]
        if "password is required" in text:
            text = t("needs the Pi password. To allow it, run once on the Pi: {command}",
                     command=f"echo \"$USER ALL=(root) NOPASSWD: /usr/bin/systemctl restart {unit}\" | "
                             f"sudo tee /etc/sudoers.d/{unit}")
        results.append((unit, proc.returncode == 0, text))
    return results


@router.post("/apps/{slug}/restart")
async def restart_app(request: Request, slug: str, csrf: Annotated[str, Form()] = ""):
    admin_form(request, csrf)
    with db() as conn:
        app = _app_or_404(conn, slug)
    units = core.parse_services(app["services"])
    if not units:
        flash(request, t("No services are listed for this app."), "error")
        return go(f"/hub/admin/apps/{slug}")
    results = await restart_units(units)
    with db() as conn:
        core.log_activity(conn, "admin", f"Restarted {app['name']}: " + ", ".join(
            f"{u} {'ok' if ok else 'failed'}" for u, ok, _ in results))
    failed = [f"{u}: {text}" for u, ok, text in results if not ok]
    if failed:
        flash(request, t("Not everything restarted.") + " " + " | ".join(failed), "error")
    else:
        flash(request, t("Restarted: {services}.", services=", ".join(u for u, _, _ in results)))
    return go(f"/hub/admin/apps/{slug}")


@router.post("/apps/{slug}/grant-all")
def grant_all(request: Request, slug: str, csrf: Annotated[str, Form()] = ""):
    admin_form(request, csrf)
    with db() as conn:
        app = _app_or_404(conn, slug)
        conn.execute("INSERT OR IGNORE INTO grants (user_id, app_slug) SELECT id, ? FROM users", (slug,))
        core.log_activity(conn, "admin", f"Gave every user access to {app['name']}")
    flash(request, t("Every user can now open {app}.", app=app["name"]))
    return go(f"/hub/admin/apps/{slug}")


@router.post("/apps/{slug}/delete")
def delete_app(request: Request, slug: str, csrf: Annotated[str, Form()] = ""):
    admin_form(request, csrf)
    with db() as conn:
        app = _app_or_404(conn, slug)
        conn.execute("DELETE FROM apps WHERE slug = ?", (slug,))
        core.log_activity(conn, "admin", f"Removed app {app['name']} from the hub")
    core.delete_icon(slug)
    flash(request, f"{app['name']} removed from the hub. The app itself and its data are untouched.")
    return go("/hub/admin/apps")


# ------------------------------------------------------------------ settings and activity

@router.get("/settings")
def settings_page(request: Request):
    with db() as conn:
        apps = core.list_apps(conn)
        values = {k: core.get_setting(conn, k) for k in ("login_app", "admin_telegram_id", "admin_name")}
        cutoff = time.time() - settings.session_days * 86400
        sessions = conn.execute("SELECT COUNT(*) FROM sessions WHERE created_at >= ?", (cutoff,)).fetchone()[0]
    return page(request, "admin_settings.html", apps=apps, values=values, sessions=sessions)


@router.post("/sessions/end-others")
def end_other_sessions(request: Request, csrf: Annotated[str, Form()] = ""):
    """Signs out every device but this one (e.g. after a phone was lost or a link was shared by mistake)."""
    admin_form(request, csrf)
    with db() as conn:
        ended = conn.execute("DELETE FROM sessions WHERE sid != ?", (request.session.get("sid", ""),)).rowcount
        core.log_activity(conn, "admin", f"Signed out every other device ({ended})")
    flash(request, t("Signed out {n} other devices. People log in again with a new code.", n=ended))
    return go("/hub/admin/settings")


@router.post("/settings")
def save_settings(request: Request, csrf: Annotated[str, Form()] = "", login_app: Annotated[str, Form()] = "",
                  admin_telegram_id: Annotated[str, Form()] = "", admin_name: Annotated[str, Form()] = ""):
    admin_form(request, csrf)
    with db() as conn:
        if login_app and not core.get_app(conn, login_app):
            raise HTTPException(400, t("Unknown app"))
        core.set_setting(conn, "login_app", login_app)
        core.set_setting(conn, "admin_telegram_id", "".join(ch for ch in admin_telegram_id if ch.isdigit()))
        core.set_setting(conn, "admin_name", admin_name.strip()[:80])
        core.log_activity(conn, "admin", "Changed the hub settings")
    flash(request, t("Saved."))
    return go("/hub/admin/settings")


@router.get("/activity")
def activity_page(request: Request):
    with db() as conn:
        rows = conn.execute("SELECT * FROM activity ORDER BY id DESC LIMIT 200").fetchall()
    return page(request, "admin_activity.html", rows=rows)
