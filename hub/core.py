"""Hub settings, database, .env files of the apps, Telegram calls and login codes."""

import hashlib
import hmac
import io
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

from hub.i18n import N_, t
from dotenv import dotenv_values

BASE_DIR = Path(__file__).resolve().parent.parent  # the mini-pineapple folder


def _truthy(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "yes", "on")


class HubSettings:
    """Read from the environment, then from mini-pineapple's .env (the hub lives in that repo)."""

    def __init__(self) -> None:
        env = {k: v for k, v in dotenv_values(BASE_DIR / ".env").items() if v is not None}
        env.update(os.environ)

        def get(key: str, default: str = "") -> str:
            return (env.get(key) or default).strip()

        # The Admin password; by default the same APP_PASSWORD used by Mini Pineapple until now.
        self.admin_password = get("HUB_ADMIN_PASSWORD") or get("APP_PASSWORD")
        data_dir = get("HUB_DATA_DIR")
        self.data_dir = Path(data_dir) if data_dir else BASE_DIR / "data" / "hub"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.data_dir.chmod(0o700)  # the database holds every app's link key
        except OSError:
            pass
        self.db_path = self.data_dir / "hub.db"
        # The hub is reached over HTTPS (Tailscale Funnel), so its cookies are sent only over HTTPS. Set
        # HUB_COOKIE_SECURE=false only to test it over plain http on another computer than this one.
        self.cookie_secure = _truthy(get("HUB_COOKIE_SECURE", "true"))
        self.session_days = int(get("HUB_SESSION_DAYS", "30") or 30)
        # The .env files the Admin menu may edit must be inside this folder (the Pi user's home).
        self.apps_root = Path(get("HUB_APPS_ROOT") or Path.home()).resolve()
        self.seed_apps = _truthy(get("HUB_SEED_APPS", "true"))
        key_file = self.data_dir / "secret_key"
        if not key_file.exists():
            key_file.write_text(secrets.token_hex(32))
            try:
                key_file.chmod(0o600)
            except OSError:
                pass
        self.secret_key = key_file.read_text().strip()


settings = HubSettings()

# ------------------------------------------------------------------ database

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    telegram_id INTEGER NOT NULL UNIQUE,
    name TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    all_apps INTEGER NOT NULL DEFAULT 0,
    verified_at TEXT,
    last_login_at TEXT,
    last_app TEXT,
    lang TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS apps (
    slug TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    icon TEXT NOT NULL DEFAULT '🧩',
    description TEXT NOT NULL DEFAULT '',
    upstream TEXT NOT NULL,
    folder TEXT NOT NULL DEFAULT '',
    token_key TEXT NOT NULL DEFAULT 'TELEGRAM_BOT_TOKEN',
    bot_username TEXT NOT NULL DEFAULT '',
    services TEXT NOT NULL DEFAULT '',
    secret TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    floating_button INTEGER NOT NULL DEFAULT 0,
    in_other INTEGER NOT NULL DEFAULT 0,
    section TEXT NOT NULL DEFAULT '',
    icon_image TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS grants (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    app_slug TEXT NOT NULL REFERENCES apps(slug) ON DELETE CASCADE,
    PRIMARY KEY (user_id, app_slug)
);
CREATE TABLE IF NOT EXISTS codes (
    telegram_id INTEGER PRIMARY KEY,
    code_hash TEXT NOT NULL,
    expires_at REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    sent_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    sid TEXT PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    admin INTEGER NOT NULL DEFAULT 0,
    admin_key TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    seen_at REAL NOT NULL,
    ip TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    who TEXT NOT NULL,
    what TEXT NOT NULL
);
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with db() as conn:
        conn.executescript(SCHEMA)
        conn.execute("PRAGMA journal_mode = WAL")
    for suffix in ("", "-wal", "-shm"):  # private: it holds the link keys of the apps
        try:
            Path(str(settings.db_path) + suffix).chmod(0o600)
        except OSError:
            pass
    with db() as conn:
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(apps)")}
        if "in_other" not in columns:  # added later: hubs created before keep their data
            conn.execute("ALTER TABLE apps ADD COLUMN in_other INTEGER NOT NULL DEFAULT 0")
        if "section" not in columns:  # folders replaced the single "in OTHER" tick: those apps go to Other
            conn.execute("ALTER TABLE apps ADD COLUMN section TEXT NOT NULL DEFAULT ''")
            conn.execute("UPDATE apps SET section = 'other' WHERE in_other = 1")
        if "icon_image" not in columns:  # a picture instead of the emoji (Admin → Apps & bots)
            conn.execute("ALTER TABLE apps ADD COLUMN icon_image TEXT NOT NULL DEFAULT ''")
        if "lang" not in {r["name"] for r in conn.execute("PRAGMA table_info(users)")}:  # each person's language
            conn.execute("ALTER TABLE users ADD COLUMN lang TEXT NOT NULL DEFAULT ''")
        for key, moves in LAYOUT_CHANGES:  # each applied once: afterwards the Admin decides
            if get_setting(conn, key):
                continue
            set_setting(conn, key, "1")
            for slug, section in moves.items():
                conn.execute("UPDATE apps SET section = ?, in_other = ? WHERE slug = ?", (section, int(bool(section)), slug))


# ------------------------------------------------------------------ each person's language (hub and apps)

def _admin_row(conn):
    """The Admin's own row among the people, if the Admin linked a Telegram ID that is also a person."""
    tid = get_setting(conn, "admin_telegram_id")
    return conn.execute("SELECT id, lang FROM users WHERE telegram_id = ?", (int(tid),)).fetchone() if tid.isdigit() else None


def admin_language(conn) -> str:
    row = _admin_row(conn)
    return row["lang"] if row else get_setting(conn, "admin_lang")


def set_language(conn, uid: int | None, code: str) -> None:
    """uid None: the Admin. code "" = follow the browser."""
    if uid is None:
        row = _admin_row(conn)
        if not row:
            set_setting(conn, "admin_lang", code)
            return
        uid = row["id"]
    conn.execute("UPDATE users SET lang = ? WHERE id = ?", (code, uid))


# ------------------------------------------------------------------ app pictures (instead of the emoji)

ICON_SIZE = 256
ICON_MAX_BYTES = 8 * 1024 * 1024


class IconError(ValueError):
    pass


def icon_path(slug: str) -> Path:
    return settings.data_dir / "icons" / f"{slug}.png"


def save_icon(slug: str, data: bytes) -> str:
    """Stores the picture as a square PNG (re-drawn by Pillow, so only real pictures get through) and returns
    its version, which goes into the app's icon_image so browsers fetch the new one."""
    if not SLUG_RE.match(slug):
        raise IconError(t("That app does not exist."))
    if not data:
        raise IconError(t("The picture is empty."))
    if len(data) > ICON_MAX_BYTES:
        raise IconError(t("The picture is too large (max 8 MB)."))
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = 40_000_000  # a small file that unpacks into a huge picture is refused
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
        image = ImageOps.exif_transpose(image).convert("RGBA")
    except Exception as err:  # anything Pillow cannot read is refused
        raise IconError(t("That file is not a picture (use PNG, JPEG, WebP or GIF).")) from err
    image = ImageOps.pad(image, (ICON_SIZE, ICON_SIZE), method=Image.LANCZOS, color=(0, 0, 0, 0))
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    path = icon_path(slug)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(out.getvalue())
    os.replace(tmp, path)
    return hashlib.sha256(out.getvalue()).hexdigest()[:12]


def delete_icon(slug: str) -> None:
    if SLUG_RE.match(slug):
        icon_path(slug).unlink(missing_ok=True)


# The folders at the bottom of the apps page: (key, name, icon, description)
FOLDERS = [
    ("tools", N_("Tools"), "🧰", N_("Documents, tasks and the Admin menu")),
    ("knowledge", N_("Knowledge"), "📚", N_("News, markets, languages and new projects")),
    ("other", N_("Other"), "📁", N_("More apps")),
]
SECTIONS = {key for key, *_ in FOLDERS}
# Moves of existing apps asked for by the user, each applied once (later the Admin decides, in Admin → Apps & bots)
LAYOUT_CHANGES = [
    ("layout:folders-v1", {"pnc": "tools", "docscan": "tools", "trending": "knowledge", "worldmonitor": "knowledge",
                           "ohlcpattern": "knowledge", "deutschpath": "knowledge"}),
    ("layout:wger-other", {"wger": "other"}),
]
MAIN_TILES = 9 - len(FOLDERS)  # a 3 x 3 grid: the apps, then a row of folders


def section_of(app) -> str:
    keys = app.keys() if hasattr(app, "keys") else app
    section = app["section"] if "section" in keys else ("other" if app["in_other"] else "")
    return section if section in SECTIONS else ""


def split_for_picker(apps: list) -> tuple[list, dict[str, list]]:
    """(apps on the main grid, {folder: its apps}). Apps beyond the first MAIN_TILES go to Other."""
    main = [a for a in apps if not section_of(a)]
    folders = {key: [a for a in apps if section_of(a) == key] for key in SECTIONS}
    folders["other"] = main[MAIN_TILES:] + folders["other"]
    return main[:MAIN_TILES], folders


def get_setting(conn, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (key, value))


def log_activity(conn, who: str, what: str) -> None:
    conn.execute("INSERT INTO activity (who, what) VALUES (?, ?)", (who[:80], what[:300]))
    conn.execute("DELETE FROM activity WHERE id <= (SELECT MAX(id) FROM activity) - 500")


# ------------------------------------------------------------------ users and apps

def list_apps(conn, enabled_only: bool = False) -> list[sqlite3.Row]:
    sql = "SELECT * FROM apps" + (" WHERE enabled = 1" if enabled_only else "") + " ORDER BY position, name"
    return conn.execute(sql).fetchall()


def get_app(conn, slug: str):
    return conn.execute("SELECT * FROM apps WHERE slug = ?", (slug,)).fetchone()


def get_user(conn, user_id: int):
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def user_by_telegram(conn, telegram_id: int):
    return conn.execute("SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()


def user_app_slugs(conn, user) -> set[str]:
    """Enabled apps this user may open."""
    if user["all_apps"]:
        return {a["slug"] for a in list_apps(conn, enabled_only=True)}
    rows = conn.execute(
        "SELECT g.app_slug FROM grants g JOIN apps a ON a.slug = g.app_slug WHERE g.user_id = ? AND a.enabled = 1",
        (user["id"],)).fetchall()
    return {r["app_slug"] for r in rows}


def telegram_ids_for_app(conn, slug: str) -> list[int]:
    """Telegram IDs of the active people who may use this app (for its bot), plus the Admin's
    linked ID. Empty if the app is disabled."""
    app = get_app(conn, slug)
    if not app or not app["enabled"]:
        return []
    rows = conn.execute(
        "SELECT telegram_id FROM users WHERE active = 1 AND (all_apps = 1 OR id IN "
        "(SELECT user_id FROM grants WHERE app_slug = ?))", (slug,)).fetchall()
    ids = {r["telegram_id"] for r in rows}
    admin_tid = get_setting(conn, "admin_telegram_id")
    if admin_tid.isdigit():
        ids.add(int(admin_tid))
    return sorted(ids)


def set_grants(conn, user_id: int, slugs: set[str]) -> None:
    conn.execute("DELETE FROM grants WHERE user_id = ?", (user_id,))
    known = {a["slug"] for a in list_apps(conn)}
    conn.executemany("INSERT INTO grants (user_id, app_slug) VALUES (?, ?)",
                     [(user_id, s) for s in sorted(slugs & known)])


SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")
UNIT_RE = re.compile(r"^(user:)?[A-Za-z0-9@_][A-Za-z0-9@._-]*$")  # never starting with - (an option)
ENV_KEY_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")


def parse_services(text: str) -> list[str]:
    """'mini-pineapple, user:pieapple-diet-web' -> validated systemd unit names."""
    out = []
    for part in re.split(r"[,\s]+", text or ""):
        part = part.strip()
        if part and UNIT_RE.match(part):
            out.append(part)
    return out


# ------------------------------------------------------------------ .env files of the apps

class EnvError(Exception):
    pass


def env_path(folder: str) -> Path:
    """The .env of an app folder, refusing anything outside the apps root."""
    if not folder:
        raise EnvError(t("No folder set for this app."))
    path = Path(folder).expanduser().resolve()
    root = settings.apps_root
    if path != root and root not in path.parents:
        raise EnvError(t("The folder must be inside {root}.", root=root))
    if not path.is_dir():
        raise EnvError(t("That folder does not exist on this computer."))
    return path / ".env"


def read_env(folder: str, key: str) -> str:
    try:
        path = env_path(folder)
    except EnvError:
        return ""
    if not path.exists():
        return ""
    return (dotenv_values(path).get(key) or "").strip()


_PLAIN = re.compile(r"^[A-Za-z0-9_:\-./@+=]*$")


def write_env(folder: str, key: str, value: str) -> None:
    """Set KEY=value in the app's .env, keeping every other line. The file stays private (600)."""
    if not ENV_KEY_RE.match(key):
        raise EnvError(t("Invalid setting name."))
    if "\n" in value or "\r" in value:
        raise EnvError(t("The value cannot contain line breaks."))
    path = env_path(folder)
    line = f"{key}={value}" if _PLAIN.match(value) else f'{key}="' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    pattern = re.compile(rf"^\s*(export\s+)?{re.escape(key)}\s*=")
    replaced = False
    for i, existing in enumerate(lines):
        if pattern.match(existing):
            if not replaced:
                lines[i] = line
            else:
                lines[i] = None  # drop duplicates
            replaced = True
    lines = [x for x in lines if x is not None]
    if not replaced:
        lines.append(line)
    tmp = path.with_name(".env.hub-tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        tmp.chmod(0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def mask_token(token: str) -> str:
    """'123456:ABC…xyz' -> '123456:••••wxyz' (the bot id is public, the rest is the secret)."""
    if not token:
        return ""
    bot_id, _, rest = token.partition(":")
    return f"{bot_id}:••••{rest[-4:]}" if rest else "••••"


# ------------------------------------------------------------------ Telegram

class TelegramError(Exception):
    pass


async def telegram(token: str, method: str, **params) -> dict:
    """Calls the Bot API. Error messages never contain the token."""
    if not token:
        raise TelegramError(t("No bot token configured."))
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(f"https://api.telegram.org/bot{token}/{method}", json=params)
        data = r.json()
    except (httpx.HTTPError, ValueError):
        raise TelegramError(t("Telegram could not be reached.")) from None
    if not data.get("ok"):
        raise TelegramError(str(data.get("description") or "Telegram refused the request.").replace(token, "•••"))
    return data["result"]


def explain_send_error(err: TelegramError, bot_username: str) -> str:
    text = str(err)
    bot = f"@{bot_username}" if bot_username else t("the bot")
    if "chat not found" in text or "bot can't initiate" in text or "Forbidden" in text:
        return t("Telegram did not deliver it: this person must first open {bot} on Telegram and press Start.", bot=bot)
    return t("Telegram did not deliver it: {error}", error=text)


# ------------------------------------------------------------------ login codes

CODE_TTL = 10 * 60
RESEND_AFTER = 60
MAX_ATTEMPTS = 5


def _code_hash(telegram_id: int, code: str) -> str:
    return hmac.new(settings.secret_key.encode(), f"{telegram_id}:{code}".encode(), hashlib.sha256).hexdigest()


def new_code(conn, telegram_id: int, now: float | None = None) -> str | None:
    """A fresh 6-digit code, or None if one was sent less than a minute ago."""
    now = now or time.time()
    row = conn.execute("SELECT sent_at FROM codes WHERE telegram_id = ?", (telegram_id,)).fetchone()
    if row and now - row["sent_at"] < RESEND_AFTER:
        return None
    code = f"{secrets.randbelow(1_000_000):06d}"
    conn.execute(
        "INSERT INTO codes (telegram_id, code_hash, expires_at, attempts, sent_at) VALUES (?, ?, ?, 0, ?) "
        "ON CONFLICT(telegram_id) DO UPDATE SET code_hash = excluded.code_hash, expires_at = excluded.expires_at, "
        "attempts = 0, sent_at = excluded.sent_at",
        (telegram_id, _code_hash(telegram_id, code), now + CODE_TTL, now))
    return code


def check_code(conn, telegram_id: int, code: str, now: float | None = None) -> bool:
    """True once for the right code; a code dies after 10 minutes or 5 wrong tries."""
    now = now or time.time()
    code = re.sub(r"\D", "", code or "")
    row = conn.execute("SELECT * FROM codes WHERE telegram_id = ?", (telegram_id,)).fetchone()
    if not row or row["expires_at"] < now or row["attempts"] >= MAX_ATTEMPTS:
        return False
    if len(code) == 6 and hmac.compare_digest(row["code_hash"], _code_hash(telegram_id, code)):
        conn.execute("DELETE FROM codes WHERE telegram_id = ?", (telegram_id,))
        return True
    conn.execute("UPDATE codes SET attempts = attempts + 1 WHERE telegram_id = ?", (telegram_id,))
    return False


class Throttle:
    """At most `limit` events per key in `window` seconds (in memory: resets on restart)."""

    def __init__(self, limit: int, window: int) -> None:
        self.limit, self.window, self.events = limit, window, {}

    def _prune(self) -> None:
        if len(self.events) > 5000:  # many different keys (addresses): forget the old ones
            now = time.time()
            self.events = {k: v for k, v in self.events.items() if v and now - v[-1] < self.window}

    def blocked(self, key: str) -> bool:
        now = time.time()
        recent = [t for t in self.events.get(key, []) if now - t < self.window]
        self.events[key] = recent
        return len(recent) >= self.limit

    def hit(self, key: str) -> None:
        self._prune()
        self.events.setdefault(key, []).append(time.time())

    def clear(self, key: str) -> None:
        self.events.pop(key, None)


# ------------------------------------------------------------------ sessions
# The session cookie holds only a random session id; the session itself is in the database, so logging out,
# removing a person or changing the Admin password ends it at once (a copied cookie stops working too).

SEEN_EVERY = 600  # how often "last seen" is written


def admin_key() -> str:
    """Changes when the Admin password changes: Admin sessions made with the old password end."""
    return hmac.new(settings.secret_key.encode(), b"admin:" + (settings.admin_password or "").encode(),
                    hashlib.sha256).hexdigest()[:24]


def create_session(conn, user_id: int | None = None, admin: bool = False, ip: str = "") -> str:
    sid = secrets.token_urlsafe(32)
    now = time.time()
    conn.execute("INSERT INTO sessions (sid, user_id, admin, admin_key, created_at, seen_at, ip) VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (sid, user_id, int(admin), admin_key() if admin else "", now, now, ip[:64]))
    conn.execute("DELETE FROM sessions WHERE created_at < ?", (now - settings.session_days * 86400,))
    return sid


def get_session(conn, sid: str):
    """The session row if it is still valid (not ended, not expired, Admin password unchanged)."""
    if not sid or not isinstance(sid, str):
        return None
    row = conn.execute("SELECT * FROM sessions WHERE sid = ?", (sid,)).fetchone()
    if not row:
        return None
    now = time.time()
    if now - row["created_at"] > settings.session_days * 86400 or (
            row["admin"] and not hmac.compare_digest(row["admin_key"], admin_key())):
        conn.execute("DELETE FROM sessions WHERE sid = ?", (sid,))
        return None
    if now - row["seen_at"] > SEEN_EVERY:
        conn.execute("UPDATE sessions SET seen_at = ? WHERE sid = ?", (now, sid))
    return row


def end_session(conn, sid: str) -> None:
    if sid:
        conn.execute("DELETE FROM sessions WHERE sid = ?", (sid,))


# ------------------------------------------------------------------ first start

def seed_apps() -> None:
    """On the first start, register the apps found next to the hub (this Pi's layout)."""
    if not settings.seed_apps:
        return
    with db() as conn:
        if conn.execute("SELECT 1 FROM apps LIMIT 1").fetchone():
            return
        candidates = [
            ("mini-pineapple", "Mini Pineapple", "🍍", N_("Baby tracker: care, health, photos, calendar, finance"),
             "http://127.0.0.1:8000", BASE_DIR, "mini-pineapple"),
            ("diet", "Pieapple Diet", "🥗", N_("Meal plan, recipes, groceries and diet tracking"),
             "http://127.0.0.1:8001", BASE_DIR.parent / "pieapple-diet-bot", "user:pieapple-diet-web, user:pieapple-diet-bot"),
        ]
        for pos, (slug, name, icon, desc, upstream, folder, services) in enumerate(candidates):
            if not folder.is_dir():
                continue
            secret = secrets.token_hex(24)
            conn.execute(
                "INSERT INTO apps (slug, name, icon, description, upstream, folder, services, secret, position) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (slug, name, icon, desc, upstream, str(folder), services, secret, pos))
            try:
                write_env(str(folder), "HUB_SECRET", secret)
            except (EnvError, OSError):
                pass
            if not get_setting(conn, "login_app"):
                set_setting(conn, "login_app", slug)
            log_activity(conn, "hub", f"Registered app {name}")
        _seed_users(conn)


# Apps added after the first start: registered once at the next start if their folder is there.
# (slug, name, icon, description, upstream, folder name next to the hub, services, token setting, folder
#  ('' = main page, or tools / knowledge / other),
#  floating 🍍 Hub button: for apps without their own Hub button)
LATER_APPS = [
    ("pnc", "PNC Organizer", "🗂", N_("Team tasks: projects, deadlines, reminders, Eisenhower matrix"),
     "http://127.0.0.1:8002", "pnc-organizer-bot", "user:pnc-organizer-web, user:pnc-organizer-bot", "TASKBOT_TOKEN",
     "tools", 0),
    ("trending", "GitHub Trending", "📈", N_("New GitHub projects ranked by stars, by category, with bookmarks"),
     "http://127.0.0.1:8003", "scan_new_programs_rasp", "user:scan-new-programs-web, user:scan-new-programs-rasp",
     "TELEGRAM_BOT_TOKEN", "knowledge", 0),
    # Third-party app (github.com/koala73/worldmonitor) in Docker, without a bot: deploy/worldmonitor/install.sh
    ("worldmonitor", "World Monitor", "🌍", N_("Live world map: conflicts, disasters, shipping, markets and news"),
     "http://127.0.0.1:8004", "worldmonitor", "user:worldmonitor", "TELEGRAM_BOT_TOKEN", "knowledge", 1),
    # Our fork of github.com/tempusoneps/ohlcpattern (MIT) with a web app (Yahoo Finance, watchlists):
    # deploy/ohlcpattern/install.sh. webapp/serve.py has its own 🍍 Hub bar, so no floating button
    ("ohlcpattern", "OHLC Patterns", "🕯", N_("Find candlestick patterns in price charts (OHLC data)"),
     "http://127.0.0.1:8006", "ohlcpattern", "user:ohlcpattern", "TELEGRAM_BOT_TOKEN", "knowledge", 0),
    # Third-party app (github.com/sjelodari/DeutschPath, AGPL-3.0), FastAPI + Next.js behind deploy/deutschpath/serve.py,
    # which adds a 🍍 Hub bar: deploy/deutschpath/install.sh
    ("deutschpath", "DeutschPath", "🇩🇪", N_("Learn German: book reader, vocabulary, grammar and AI conversations"),
     "http://127.0.0.1:8007", "deutschpath", "user:deutschpath, user:deutschpath-api, user:deutschpath-web",
     "TELEGRAM_BOT_TOKEN", "knowledge", 0),
    # Our fork of github.com/wger-project/wger (AGPL-3.0), branch "pineapple", with a coach: plan wizard, YouTube
    # videos and playlists, Italian. Docker stack: deploy/wger/install.sh. Signs people in from the hub headers and
    # has its own 🍍 Hub button in the menu bar. In the Other folder
    ("wger", "Fitness Coach", "🏋️", N_("Workout plans for beginners and intermediates, exercise videos and playlists"),
     "http://127.0.0.1:8008", "wger", "user:wger", "TELEGRAM_BOT_TOKEN", "other", 0),
    # Third-party app (github.com/babybuddy/babybuddy, BSD-2-Clause) in Docker, with our small "pineapple" module
    # (Italian, sign-in from the hub headers): deploy/babybuddy/install.sh. No Hub button of its own: floating button
    ("babybuddy", "Baby Buddy", "👶", N_("Newborn care diary: feedings, sleep, nappies, growth and more"),
     "http://127.0.0.1:8009", "babybuddy", "user:babybuddy", "TELEGRAM_BOT_TOKEN", "", 1),
    # Ours (docscan/ in this repository): photos of documents → compact PDFs kept on the Pi, with tags and position:
    # deploy/docscan/install.sh. Its page has its own 🍍 Hub bar, so no floating button
    ("docscan", "DocScan", "📄", N_("Photograph documents and save them as small PDFs, with tags and position"),
     "http://127.0.0.1:8010", "docscan", "user:docscan", "TELEGRAM_BOT_TOKEN", "tools", 0),
    # Third-party static page (github.com/topinii/pomodoro-clock, no licence file: the Pi downloads it, this repo
    # does not copy it), served by deploy/pomodoro/serve.py. No Hub button of its own: floating button
    ("pomodoro", "PomodoroClock", "🍅", N_("Pomodoro timer: focused work sessions and short breaks"),
     "http://127.0.0.1:8011", "pomodoro-clock", "user:pomodoro", "TELEGRAM_BOT_TOKEN", "tools", 1),
    # Third-party app (github.com/tianma-if/edgeever, AGPL-3.0), its official Docker image: deploy/edgeever/install.sh.
    # Keeps its own login (accounts inside EdgeEver). No Hub button of its own: floating button
    ("notetaker", "Note_Taker", "📝", N_("Notes and knowledge base: notebooks, rich notes, whiteboards, mind maps"),
     "http://127.0.0.1:8012", "edgeever", "user:edgeever", "TELEGRAM_BOT_TOKEN", "knowledge", 1),
    # Ours: tgtghistory/ in this repo, reads the tgtg scanner's sent-notifications database: deploy/tgtghistory/install.sh
    ("tgtghistory", "TGTG History", "🛍️", N_("Too Good To Go: the offers the scanner sent on Telegram, with links"),
     "http://127.0.0.1:8013", "tgtg-history", "user:tgtg-history", "TELEGRAM_BOT_TOKEN", "other", 1),
    # Ours: ytaudio/ in this repo. YouTube → small audio files on the Pi (yt-dlp + ffmpeg), played in the browser to
    # save mobile data: deploy/ytaudio/install.sh. No Hub button of its own: floating button
    ("ytaudio", "YT Audio", "🎧", N_("YouTube as audio only: the Pi converts videos to small files you can play"),
     "http://127.0.0.1:8014", "yt-audio", "user:yt-audio", "TELEGRAM_BOT_TOKEN", "tools", 1),
    # Ours: tpgjourney/ in this repo. Live TPG (Geneva) departures for saved journeys with changes, and the best way
    # through them (transport.opendata.ch): deploy/tpgjourney/install.sh. No Hub button of its own: floating button
    ("tpgjourney", "TPG Journey", "🚌", N_("Geneva buses and trams: next departures on your journeys, and the best connection"),
     "http://127.0.0.1:8015", "tpg-journey", "user:tpg-journey", "TELEGRAM_BOT_TOKEN", "tools", 1),
    # Third-party app (github.com/AndreaBonn/text-to-speech, GPL-3.0), unchanged, run by deploy/ttsreader/serve.py
    # (hub secret, one reader per person): deploy/ttsreader/install.sh. No Hub button of its own: floating button
    ("ttsreader", "TTS Reader", "🗣️", N_("Documents and texts read aloud (Italian and English voices), saved as MP3"),
     "http://127.0.0.1:8017", "tts-reader", "user:tts-reader", "TELEGRAM_BOT_TOKEN", "tools", 1),
    # Third-party phone app (github.com/zDarius21/GamesLobby, MIT): the Pi builds its web version, served by
    # deploy/gameslobby/serve.py (hub secret, a 🍍 button on its lobby only): deploy/gameslobby/install.sh. In Other.
    # No floating button: it would cover the cards in the games
    ("gameslobby", "GamesLobby", "🎲", N_("Card games, chess, Sudoku, solitaires and daily puzzles, against the computer"),
     "http://127.0.0.1:8016", "gameslobby", "user:gameslobby", "TELEGRAM_BOT_TOKEN", "other", 0),
    # Third-party app (github.com/nextcloud, AGPL-3.0), the official Docker images with PostgreSQL and Redis:
    # deploy/nextcloud/install.sh. Keeps its own login. No floating button (it would cover Nextcloud's menu):
    # its logo goes back to the hub
    ("nextcloud", "Nextcloud", "☁️", N_("Your own cloud: files, photos, calendar, contacts and sharing, on the Pi"),
     "http://127.0.0.1:8018", "nextcloud", "user:nextcloud", "TELEGRAM_BOT_TOKEN", "tools", 0),
    # Ours: homeorg/ in this repo. Where things are kept (objects and documents, photos, details), as house › room ›
    # place (GVA, TVK…): deploy/homeorg/install.sh. Its page has its own 🍍 Hub bar, so no floating button
    ("homeorg", "Home Organizer", "🏠", N_("Where did I put it? Objects and documents, with photos, in every room and drawer"),
     "http://127.0.0.1:8019", "home-organizer", "user:home-organizer", "TELEGRAM_BOT_TOKEN", "tools", 0),
    # Ours: offerscout/ in this repo. AI agents (Claude or Gemini, with web search) look every morning for offers on
    # the products set in it: online shops delivering to Switzerland and shops in Geneva. deploy/offerscout/install.sh.
    # Its page has its own 🍍 Hub bar; its Telegram bot (optional) sends the morning digest
    ("offerscout", "Offer Scout", "🏷️", N_("Agents that look every morning for offers on what you want to buy, online in Switzerland and in Geneva shops"),
     "http://127.0.0.1:8020", "offer-scout", "user:offer-scout", "TELEGRAM_BOT_TOKEN", "tools", 0),
    # Ours: fundscout/ in this repo. Calls for funding that UN agencies can apply to, found by another AI session
    # (with web search) and imported as JSON files; favourites sent by e-mail. deploy/fundscout/install.sh.
    # Its page has its own 🍍 Hub bar
    ("fundscout", "Funding Scout", "💰", N_("Calls for funding that UN agencies can apply to, with favourites to send by e-mail"),
     "http://127.0.0.1:8021", "funding-scout", "user:funding-scout", "TELEGRAM_BOT_TOKEN", "knowledge", 0),
    # Ours: podcasts/ in this repo. Podcast feeds and YouTube channels in one player, new episodes downloaded every
    # morning: deploy/podcasts/install.sh. Its page has its own 🍍 Hub button
    ("podcasts", "Podcasts", "🎙️", N_("Podcasts and YouTube as audio: new episodes every morning, playlists, favourites, on the Pi or the phone"),
     "http://127.0.0.1:8022", "podcast-player", "user:podcast-player", "TELEGRAM_BOT_TOKEN", "tools", 0),
]

# Settings in each app's .env that list who its bot allowed before the hub (shown in Admin → Access)
ENV_ID_KEYS = {
    "mini-pineapple": ("TELEGRAM_ALLOWED_CHAT_IDS",),
    "diet": ("OWNER_TELEGRAM_ID", "EXTRA_TELEGRAM_IDS"),
    "pnc": ("TASKBOT_ALLOWED_USERS",),
    "trending": ("OWNER_TELEGRAM_ID",),
}


# Apps taken out of the hub: their button (and who could open it) is removed once, at the next start.
# The app itself is uninstalled on the Pi by deploy/autoupdate/tasks/ (or by hand, see its docs).
RETIRED_APPS = {"gameanything": "Game-Anything", "neoturf": "NeoTurf Scotland"}


def retire_apps() -> None:
    with db() as conn:
        for slug, name in RETIRED_APPS.items():
            if get_setting(conn, f"retired:{slug}"):
                continue
            set_setting(conn, f"retired:{slug}", "1")
            set_setting(conn, f"registered:{slug}", "1")  # never registered again
            if get_app(conn, slug):
                conn.execute("DELETE FROM grants WHERE app_slug = ?", (slug,))
                conn.execute("DELETE FROM apps WHERE slug = ?", (slug,))
                log_activity(conn, "hub", f"Removed app {name} (retired)")
            delete_icon(slug)


def register_later_apps() -> None:
    """Register the apps of LATER_APPS once (an app the Admin deletes is not added back).

    The people its bot already allows get access to it, so nobody loses the bot.
    """
    if not settings.seed_apps:
        return
    with db() as conn:
        for slug, name, icon, desc, upstream, folder_name, services, token_key, section, button in LATER_APPS:
            if get_setting(conn, f"registered:{slug}"):
                continue
            folder = BASE_DIR.parent / folder_name
            if not folder.is_dir():
                continue
            set_setting(conn, f"registered:{slug}", "1")
            if get_app(conn, slug):
                continue
            secret = secrets.token_hex(24)
            pos = conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM apps").fetchone()[0]
            conn.execute(
                "INSERT INTO apps (slug, name, icon, description, upstream, folder, token_key, services, secret, "
                "position, in_other, section, floating_button) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (slug, name, icon, desc, upstream, str(folder), token_key, services, secret, pos, int(bool(section)),
                 section, button))
            try:
                write_env(str(folder), "HUB_SECRET", secret)
            except (EnvError, OSError):
                pass
            added = grant_env_people(conn, slug)
            log_activity(conn, "hub", f"Registered app {name}; {added} person(s) from its bot's settings")


def relocate_moved_apps() -> None:
    """Follow apps whose folder was moved: when an app's folder is gone and a folder of the same name is next to
    the hub (all the apps moved together, e.g. into ~/Webapp_PNC), use that one. Without it the hub cannot read
    the apps' .env files, so the login bot has no token and no login code is sent."""
    with db() as conn:
        for app in conn.execute("SELECT slug, name, folder FROM apps WHERE folder != ''").fetchall():
            old = Path(app["folder"])
            if old.is_dir():
                continue
            new = BASE_DIR.parent / old.name
            if not new.is_dir() or new.resolve() == old.resolve():
                continue
            root = settings.apps_root
            if new.resolve() != root and root not in new.resolve().parents:
                continue
            conn.execute("UPDATE apps SET folder = ? WHERE slug = ?", (str(new), app["slug"]))
            log_activity(conn, "hub", f"App {app['name']} moved: its folder is now {new}")


def env_allowed_ids(conn, slug: str) -> set[int]:
    """Telegram IDs listed in the app's own .env (who its bot allowed before the hub)."""
    app = get_app(conn, slug)
    if not app or slug not in ENV_ID_KEYS or not app["folder"]:
        return set()
    try:
        path = env_path(app["folder"])
    except EnvError:
        return set()
    return _env_ids(path.parent, *ENV_ID_KEYS[slug])


def grant_env_people(conn, slug: str) -> int:
    """Give the app to everyone its .env lists, adding them to the hub if needed. Returns how many."""
    n = 0
    for tid in sorted(env_allowed_ids(conn, slug)):
        user = user_by_telegram(conn, tid)
        if user:
            if user["all_apps"]:
                continue
            uid = user["id"]
        else:
            uid = conn.execute("INSERT INTO users (telegram_id) VALUES (?)", (tid,)).lastrowid
        n += conn.execute("INSERT OR IGNORE INTO grants (user_id, app_slug) VALUES (?, ?)", (uid, slug)).rowcount
    return n


def _env_ids(folder: Path, *keys: str) -> set[int]:
    values = dotenv_values(folder / ".env") if (folder / ".env").exists() else {}
    ids = set()
    for key in keys:
        for part in (values.get(key) or "").replace(" ", "").split(","):
            if part.isdigit():  # private chats only: group ids are negative
                ids.add(int(part))
    return ids


def _seed_users(conn) -> None:
    """Give hub access to the people the apps' bots already allow, for the apps they already use."""
    if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
        return
    wanted: dict[int, set[str]] = {}
    if get_app(conn, "mini-pineapple"):
        ids = _env_ids(BASE_DIR, "TELEGRAM_ALLOWED_CHAT_IDS")
        try:
            baby = sqlite3.connect(BASE_DIR / "data" / "baby.db")
            ids |= {r[0] for r in baby.execute(
                "SELECT chat_id FROM telegram_chat WHERE approved = 1 AND role = 'parent' AND chat_id > 0")}
            baby.close()
        except sqlite3.Error:
            pass
        for tid in ids:
            wanted.setdefault(tid, set()).add("mini-pineapple")
    diet = get_app(conn, "diet")
    if diet:
        for tid in _env_ids(Path(diet["folder"]), "OWNER_TELEGRAM_ID", "EXTRA_TELEGRAM_IDS"):
            wanted.setdefault(tid, set()).add("diet")
    for tid, slugs in sorted(wanted.items()):
        cur = conn.execute("INSERT INTO users (telegram_id) VALUES (?)", (tid,))
        set_grants(conn, cur.lastrowid, slugs)
    if wanted:
        log_activity(conn, "hub", f"Added {len(wanted)} person(s) already allowed by the apps' bots")


async def refresh_from_telegram() -> None:
    """Fill in missing bot usernames and people's names (best effort, at startup)."""
    with db() as conn:
        apps = [dict(a) for a in list_apps(conn) if not a["bot_username"]]
        login = get_app(conn, get_setting(conn, "login_app"))
        nameless = [u["telegram_id"] for u in conn.execute("SELECT telegram_id FROM users WHERE name = ''")]
    for app in apps:
        try:
            bot = await telegram(read_env(app["folder"], app["token_key"]), "getMe")
        except TelegramError:
            continue
        with db() as conn:
            conn.execute("UPDATE apps SET bot_username = ? WHERE slug = ?", (bot.get("username", ""), app["slug"]))
    if not login or not nameless:
        return
    token = read_env(login["folder"], login["token_key"])
    for tid in nameless:
        try:
            chat = await telegram(token, "getChat", chat_id=tid)
        except TelegramError:
            continue
        name = " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x) or chat.get("username", "")
        with db() as conn:
            conn.execute("UPDATE users SET name = ? WHERE telegram_id = ? AND name = ''", (name[:80], tid))
