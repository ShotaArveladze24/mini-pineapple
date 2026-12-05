"""Business logic shared by the web app and the Telegram bot."""

from __future__ import annotations

import io
import logging
import re
import uuid
from datetime import date, datetime, time, timedelta

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .config import settings
from .i18n import LabelDict, N_, tn
from .i18n import t as tr  # "t" is used as a variable name in this module
from .models import (
    KV,
    Article,
    BabyProfile,
    Event,
    KnowledgeRepo,
    Measurement,
    Photo,
    Playlist,
    TelegramChat,
    Video,
)

log = logging.getLogger(__name__)

CATEGORIES = {"medical": "🩺", "bureaucratic": "📄", "other": "📌"}
KINDS = LabelDict({"appointment": N_("Appointment"), "deadline": N_("Deadline")})
CATEGORY_ALIASES = {
    "medical": "medical", "med": "medical", "medico": "medical", "doctor": "medical",
    "bureaucratic": "bureaucratic", "bur": "bureaucratic", "admin": "bureaucratic",
    "burocrazia": "bureaucratic", "office": "bureaucratic",
    "other": "other", "altro": "other",
}
REMIND_OPTIONS = LabelDict({
    0: N_("At the time"), 60: N_("1 hour before"), 180: N_("3 hours before"), 1440: N_("1 day before"),
    2880: N_("2 days before"), 4320: N_("3 days before"), 10080: N_("1 week before"), 20160: N_("2 weeks before"),
})


# ---------------------------------------------------------------- time helpers

def now() -> datetime:
    """Current local time (naive, in the configured timezone)."""
    return datetime.now(settings.tz).replace(tzinfo=None, microsecond=0)


def today() -> date:
    return now().date()


DATE_FORMATS = ("%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y", "%d.%m.%y")
SHORT_DATE_RE = re.compile(r"^(\d{1,2})[/.](\d{1,2})$")
TIME_RE = re.compile(r"^(\d{1,2})[:.h](\d{2})$")


def parse_date(text: str) -> date:
    t = text.strip().lower()
    if t in ("", "today", "oggi"):
        return today()
    if t in ("yesterday", "ieri"):
        return today() - timedelta(days=1)
    if t in ("tomorrow", "domani"):
        return today() + timedelta(days=1)
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            pass
    m = SHORT_DATE_RE.match(t)
    if m:
        return date(today().year, int(m.group(2)), int(m.group(1)))
    raise ValueError(tr("Unrecognised date: {text} (use dd/mm/yyyy)", text=repr(text)))


def parse_time(text: str) -> time:
    m = TIME_RE.match(text.strip().lower())
    if not m:
        raise ValueError(tr("Unrecognised time: {text} (use HH:MM)", text=repr(text)))
    return time(int(m.group(1)), int(m.group(2)))


def parse_when(text: str, default_time: time = time(9, 0)) -> tuple[datetime, str]:
    """Parse '<date> [time] rest...' and return (datetime, rest)."""
    parts = text.split()
    if not parts:
        raise ValueError(tr("Missing date"))
    d = parse_date(parts[0])
    if SHORT_DATE_RE.match(parts[0]) and d < today():
        d = d.replace(year=d.year + 1)  # "05/01" in December means next January
    rest = parts[1:]
    t = default_time
    if rest:
        try:
            t = parse_time(rest[0])
            rest = rest[1:]
        except ValueError:
            pass
    return datetime.combine(d, t), " ".join(rest).strip()


def parse_number(text: str) -> float:
    try:
        return float(text.strip().replace(",", "."))
    except ValueError:
        raise ValueError(tr("“{text}” is not a number", text=text)) from None


def parse_weight(text: str) -> float:
    """Return kg. Accepts '4.2', '4,2', '4.2kg', '4200g', '4200'."""
    t = text.strip().lower().replace(" ", "")
    if t.endswith("kg"):
        v = parse_number(t[:-2])
    elif t.endswith("g"):
        v = parse_number(t[:-1]) / 1000
    else:
        v = parse_number(t)
        if v > 100:  # obviously grams
            v /= 1000
    if not 0.3 <= v <= 60:
        raise ValueError(tr("Weight out of range"))
    return round(v, 3)


def opt_float(text: str | None) -> float | None:
    if text is None or not str(text).strip():
        return None
    return parse_number(str(text))


def age_str(birth: date | None, on: date | None = None) -> str:
    if not birth:
        return ""
    on = on or today()
    days = (on - birth).days
    if days < 0:
        return tr("{n} days before birth", n=-days)
    if days < 14:
        return tn("{n} day", "{n} days", days)
    if days < 91:
        w, d = divmod(days, 7)
        return tr("{n} weeks", n=w) + (f" {d} d" if d else "")
    months = (on.year - birth.year) * 12 + on.month - birth.month - (1 if on.day < birth.day else 0)
    anchor_month = birth.month - 1 + months
    anchor_year = birth.year + anchor_month // 12
    anchor_month = anchor_month % 12 + 1
    try:
        anchor = date(anchor_year, anchor_month, birth.day)
    except ValueError:  # e.g. 31st in a short month
        anchor = date(anchor_year, anchor_month, 28)
    rem = (on - anchor).days
    years, months = divmod(months, 12)
    parts = []
    if years:
        parts.append(tn("{n} year", "{n} years", years))
    if months:
        parts.append(tn("{n} month", "{n} months", months))
    if rem and not years:
        parts.append(f"{rem} d")
    return " ".join(parts)


def humanize_delta(dt: datetime) -> str:
    delta = dt - now()
    secs = delta.total_seconds()
    future = secs >= 0
    secs = abs(secs)
    if secs < 3600:
        txt = f"{int(secs // 60)} min"
    elif secs < 86400 * 2:
        txt = f"{int(secs // 3600)} h"
    else:
        txt = tr("{n} days", n=int(secs // 86400))
    return tr("in {time}", time=txt) if future else tr("{duration} ago", duration=txt)


# ---------------------------------------------------------------- key/value

def kv_get(s: Session, key: str, default: str = "") -> str:
    row = s.get(KV, key)
    return row.value if row else default


def kv_set(s: Session, key: str, value: str) -> None:
    row = s.get(KV, key)
    if row:
        row.value = value
    else:
        s.add(KV(key=key, value=value))
    s.commit()


# ---------------------------------------------------------------- profile

def get_profile(s: Session) -> BabyProfile:
    p = s.get(BabyProfile, 1)
    if not p:
        p = BabyProfile(id=1, name="Baby")
        s.add(p)
        s.commit()
    return p


# ---------------------------------------------------------------- growth

def add_measurement(
    s: Session,
    on: date,
    weight_kg: float | None = None,
    height_cm: float | None = None,
    head_cm: float | None = None,
    notes: str | None = None,
) -> Measurement:
    """Add values for a day; values for the same day are merged into one row."""
    m = s.scalar(select(Measurement).where(Measurement.measured_on == on))
    if not m:
        m = Measurement(measured_on=on, notes="")
        s.add(m)
    if weight_kg is not None:
        m.weight_kg = weight_kg
    if height_cm is not None:
        m.height_cm = height_cm
    if head_cm is not None:
        m.head_cm = head_cm
    if notes:
        m.notes = notes
    s.commit()
    return m


def list_measurements(s: Session, newest_first: bool = True) -> list[Measurement]:
    order = Measurement.measured_on.desc() if newest_first else Measurement.measured_on
    return list(s.scalars(select(Measurement).order_by(order)))


def growth_summary(s: Session, limit: int = 6) -> str:
    profile = get_profile(s)
    rows = list_measurements(s)[:limit]
    if not rows:
        return "No measurements yet. Try /weight 4.2 or /height 55"
    lines = [f"📈 Growth of {profile.name}" + (f" ({age_str(profile.birth_date)})" if profile.birth_date else "")]
    for m in rows:
        vals = []
        if m.weight_kg is not None:
            vals.append(f"{m.weight_kg:g} kg")
        if m.height_cm is not None:
            vals.append(f"{m.height_cm:g} cm")
        if m.head_cm is not None:
            vals.append(f"head {m.head_cm:g} cm")
        age = f" · {age_str(profile.birth_date, m.measured_on)}" if profile.birth_date else ""
        lines.append(f"• {m.measured_on:%d/%m/%Y}{age}: " + ", ".join(vals))
    weights = [m for m in rows if m.weight_kg is not None]
    if len(weights) >= 2:
        a, b = weights[1], weights[0]
        days = max((b.measured_on - a.measured_on).days, 1)
        diff_g = (b.weight_kg - a.weight_kg) * 1000
        lines.append(f"\nLast change: {diff_g:+.0f} g in {days} days ({diff_g / days:+.0f} g/day)")
    return "\n".join(lines)


# ---------------------------------------------------------------- events

def default_remind(kind: str) -> int:
    return 1440 if kind == "appointment" else 4320


def add_event(
    s: Session,
    title: str,
    starts_at: datetime,
    kind: str = "appointment",
    category: str = "other",
    location: str = "",
    notes: str = "",
    remind_minutes_before: int | None = None,
) -> Event:
    ev = Event(
        title=title.strip(),
        starts_at=starts_at,
        kind=kind if kind in KINDS else "appointment",
        category=category if category in CATEGORIES else "other",
        location=location.strip(),
        notes=notes.strip(),
        remind_minutes_before=default_remind(kind) if remind_minutes_before is None else remind_minutes_before,
    )
    ev.reminded = ev.starts_at - timedelta(minutes=ev.remind_minutes_before) < now() - timedelta(hours=1)
    s.add(ev)
    s.commit()
    return ev


def reset_reminder_if_future(ev: Event) -> None:
    ev.reminded = ev.starts_at - timedelta(minutes=ev.remind_minutes_before) < now()


def _open_filter():
    """Not done, and either a deadline (stays visible when overdue) or not long past."""
    today0 = datetime.combine(today(), time())
    return (Event.done.is_(False)) & (
        (Event.kind == "deadline") | (Event.starts_at >= now() - timedelta(hours=6))
        | (Event.all_day.is_(True) & (Event.starts_at >= today0))
    )


def open_events(s: Session, limit: int | None = None, within_days: int | None = None) -> list[Event]:
    q = select(Event).where(_open_filter()).order_by(Event.starts_at)
    if within_days is not None:
        q = q.where(Event.starts_at <= now() + timedelta(days=within_days))
    if limit:
        q = q.limit(limit)
    return list(s.scalars(q))


def past_events(s: Session, limit: int = 30) -> list[Event]:
    q = select(Event).where(~_open_filter()).order_by(Event.starts_at.desc()).limit(limit)
    return list(s.scalars(q))


def extract_category(text: str) -> tuple[str, str]:
    """Find '#medical' / '#bureaucratic' hashtags in text."""
    category = "other"
    words = []
    for w in text.split():
        if w.startswith("#") and w[1:].lower() in CATEGORY_ALIASES:
            category = CATEGORY_ALIASES[w[1:].lower()]
        else:
            words.append(w)
    return category, " ".join(words)


def event_line(ev: Event) -> str:
    icon = CATEGORIES.get(ev.category, "📌")
    when = ev.starts_at.strftime("%a %d/%m/%Y") if ev.kind == "deadline" else ev.starts_at.strftime("%a %d/%m/%Y %H:%M")
    kind = "⏳ deadline" if ev.kind == "deadline" else ""
    overdue = " ⚠️ overdue" if ev.kind == "deadline" and ev.starts_at < now() and not ev.done else ""
    loc = f" @ {ev.location}" if ev.location else ""
    return f"#{ev.id} {icon} {when} — {ev.title}{loc} {kind}{overdue}".rstrip()


def digest_text(s: Session) -> str | None:
    """Morning summary: today's events, next 7 days, overdue deadlines, vaccinations."""
    from .vaccines import digest_lines

    t = today()
    events = open_events(s, within_days=7)
    vax = digest_lines(s)
    if not events and not vax:
        return None
    todays = [e for e in events if e.starts_at.date() == t]
    overdue = [e for e in events if e.starts_at.date() < t]
    later = [e for e in events if e.starts_at.date() > t]
    profile = get_profile(s)
    lines = [f"☀️ Good morning! Summary for {profile.name}" + (f" ({age_str(profile.birth_date)})" if profile.birth_date else "")]
    if overdue:
        lines.append("\n⚠️ Overdue:")
        lines += [event_line(e) for e in overdue]
    if todays:
        lines.append("\n📅 Today:")
        lines += [event_line(e) for e in todays]
    if later:
        lines.append("\n🗓 Next 7 days:")
        lines += [event_line(e) for e in later]
    lines += vax
    return "\n".join(lines)


# ---------------------------------------------------------------- videos

YT_RE = re.compile(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|embed/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})")
IG_RE = re.compile(r"instagram\.com/(p|reels?|tv)/([A-Za-z0-9_-]+)")
VIMEO_RE = re.compile(r"vimeo\.com/(?:video/)?(\d+)")
TIKTOK_RE = re.compile(r"tiktok\.com/@[^/]+/video/(\d+)")
URL_RE = re.compile(r"https?://\S+")


def detect_source(url: str) -> str:
    u = url.lower()
    for key, name in (
        ("youtube.com", "youtube"), ("youtu.be", "youtube"), ("instagram.com", "instagram"),
        ("tiktok.com", "tiktok"), ("vimeo.com", "vimeo"), ("facebook.com", "facebook"), ("fb.watch", "facebook"),
    ):
        if key in u:
            return name
    return "other"


def embed_url(url: str) -> str | None:
    if m := YT_RE.search(url):
        return f"https://www.youtube-nocookie.com/embed/{m.group(1)}"
    if m := IG_RE.search(url):
        kind = "reel" if m.group(1).startswith("reel") else m.group(1)
        return f"https://www.instagram.com/{kind}/{m.group(2)}/embed"
    if m := VIMEO_RE.search(url):
        return f"https://player.vimeo.com/video/{m.group(1)}"
    if m := TIKTOK_RE.search(url):
        return f"https://www.tiktok.com/embed/v2/{m.group(1)}"
    return None


def fetch_title(url: str) -> str:
    """Best-effort title lookup via oEmbed (YouTube / Vimeo). Blocking."""
    endpoints = {
        "youtube": "https://www.youtube.com/oembed",
        "vimeo": "https://vimeo.com/api/oembed.json",
    }
    endpoint = endpoints.get(detect_source(url))
    if not endpoint:
        return ""
    try:
        r = httpx.get(endpoint, params={"url": url, "format": "json"}, timeout=5)
        if r.status_code == 200:
            return r.json().get("title", "")[:300]
    except Exception as exc:  # network errors are not fatal
        log.info("Title lookup failed for %s: %s", url, exc)
    return ""


def get_or_create_playlist(s: Session, name: str) -> Playlist:
    name = name.strip() or "Inbox"
    pl = s.scalar(select(Playlist).where(func.lower(Playlist.name) == name.lower()))
    if not pl:
        pl = Playlist(name=name)
        s.add(pl)
        s.commit()
    return pl


def find_playlist(s: Session, name: str) -> Playlist | None:
    name = name.strip().lower()
    if not name:
        return None
    pl = s.scalar(select(Playlist).where(func.lower(Playlist.name) == name))
    return pl or s.scalar(select(Playlist).where(func.lower(Playlist.name).contains(name)))


def list_playlists(s: Session) -> list[Playlist]:
    return list(s.scalars(select(Playlist).order_by(Playlist.name)))


def add_video(s: Session, playlist: Playlist, url: str, title: str = "", notes: str = "") -> Video:
    pos = s.scalar(select(func.max(Video.position)).where(Video.playlist_id == playlist.id)) or 0
    v = Video(
        playlist_id=playlist.id, url=url.strip(), title=title.strip() or url.strip(),
        source=detect_source(url), notes=notes.strip(), position=pos + 1,
    )
    s.add(v)
    s.commit()
    return v


def move_video(s: Session, video: Video, direction: int) -> None:
    videos = list(s.scalars(select(Video).where(Video.playlist_id == video.playlist_id).order_by(Video.position)))
    i = videos.index(video)
    j = i + direction
    if 0 <= j < len(videos):
        videos[i], videos[j] = videos[j], videos[i]
        for pos, v in enumerate(videos, start=1):
            v.position = pos
        s.commit()


# ---------------------------------------------------------------- knowledge

def get_or_create_repo(s: Session, name: str) -> KnowledgeRepo:
    name = name.strip() or "General"
    repo = s.scalar(select(KnowledgeRepo).where(func.lower(KnowledgeRepo.name) == name.lower()))
    if not repo:
        repo = KnowledgeRepo(name=name)
        s.add(repo)
        s.commit()
    return repo


def list_repos(s: Session) -> list[KnowledgeRepo]:
    return list(s.scalars(select(KnowledgeRepo).order_by(KnowledgeRepo.name)))


def add_article(s: Session, repo: KnowledgeRepo, title: str, content: str = "", tags: str = "", source_url: str = "") -> Article:
    a = Article(repo_id=repo.id, title=title.strip(), content=content.strip(), tags=tags.strip(), source_url=source_url.strip())
    s.add(a)
    s.commit()
    return a


def search_articles(s: Session, query: str, limit: int = 30) -> list[Article]:
    like = f"%{query.strip()}%"
    q = (
        select(Article)
        .where(or_(Article.title.ilike(like), Article.content.ilike(like), Article.tags.ilike(like)))
        .order_by(Article.updated_at.desc())
        .limit(limit)
    )
    return list(s.scalars(q))


def snippet(text: str, query: str = "", width: int = 120) -> str:
    text = " ".join(text.split())
    if query:
        i = text.lower().find(query.lower())
        if i > 40:
            text = "…" + text[i - 40:]
    return text[:width] + ("…" if len(text) > width else "")


# ---------------------------------------------------------------- photos

def save_photo(
    s: Session,
    data: bytes,
    caption: str = "",
    source: str = "web",
    telegram_unique_id: str = "",
) -> tuple[Photo, bool]:
    """Store an image + thumbnail. Returns (photo, created)."""
    from PIL import Image, ImageOps

    if telegram_unique_id:
        existing = s.scalar(select(Photo).where(Photo.telegram_unique_id == telegram_unique_id))
        if existing:
            return existing, False

    stamp = now()
    sub = stamp.strftime("%Y/%m")
    base = f"{stamp:%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}"
    ext, thumb_rel = "jpg", ""
    try:
        img = Image.open(io.BytesIO(data))
        ext = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "GIF": "gif"}.get(img.format or "", "jpg")
        img = ImageOps.exif_transpose(img)
        img.thumbnail((480, 480))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        thumb_rel = f"{sub}/{base}.jpg"
        (settings.thumb_dir / sub).mkdir(parents=True, exist_ok=True)
        img.save(settings.thumb_dir / thumb_rel, "JPEG", quality=82)
    except Exception as exc:
        log.warning("Could not create thumbnail: %s", exc)

    rel = f"{sub}/{base}.{ext}"
    (settings.photo_dir / sub).mkdir(parents=True, exist_ok=True)
    (settings.photo_dir / rel).write_bytes(data)
    photo = Photo(filename=rel, thumb_filename=thumb_rel, caption=caption.strip(), source=source,
                  telegram_unique_id=telegram_unique_id)
    s.add(photo)
    s.commit()
    return photo, True


def delete_photo(s: Session, photo: Photo) -> None:
    for path in (settings.photo_dir / photo.filename, settings.thumb_dir / photo.thumb_filename if photo.thumb_filename else None):
        if path and path.is_file():
            path.unlink()
    s.delete(photo)
    s.commit()


def photo_count(s: Session) -> int:
    return s.scalar(select(func.count(Photo.id))) or 0


# ---------------------------------------------------------------- telegram chats

def chat_role(s: Session, chat_id: int) -> str | None:
    """'parent' (full access), 'family' (weekly digest only) or None (not approved)."""
    if chat_id in settings.allowed_chat_ids:
        return "parent"
    c = s.get(TelegramChat, chat_id)
    if not c or not c.approved:
        return None
    return c.role or "parent"


def chat_is_approved(s: Session, chat_id: int) -> bool:
    return chat_role(s, chat_id) == "parent"


def family_chat_ids(s: Session) -> set[int]:
    return set(s.scalars(select(TelegramChat.chat_id).where(TelegramChat.approved.is_(True), TelegramChat.role == "family")))


def register_chat(s: Session, chat_id: int, name: str) -> TelegramChat:
    c = s.get(TelegramChat, chat_id)
    if not c:
        c = TelegramChat(chat_id=chat_id, name=name, approved=chat_id in settings.allowed_chat_ids)
        s.add(c)
        s.commit()
    return c


def approved_chat_ids(s: Session) -> set[int]:
    ids = set(settings.allowed_chat_ids)
    ids |= set(s.scalars(select(TelegramChat.chat_id).where(TelegramChat.approved.is_(True), TelegramChat.role != "family")))
    return ids
