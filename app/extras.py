"""Documents, milestones, health diary, stock tracker and the family digest."""

from __future__ import annotations

import mimetypes
import re
import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import services as svc
from .i18n import LabelDict, N_, t, tn
from .config import settings
from .models import Document, HealthEntry, Measurement, Milestone, Photo, StockItem

# ---------------------------------------------------------------- documents

DOC_CATEGORIES = LabelDict({
    "identity": N_("🪪 Identity & civil status"), "insurance": N_("🛡 Insurance"), "medical": N_("🩺 Medical"),
    "administration": N_("🏛 Administration"), "other": N_("📁 Other"),
})
DOC_KEYWORDS = {
    "insurance": ("insurance", "assicura", "assurance", "versicher", "lamal", "card", "tessera"),
    "identity": ("birth", "nascita", "naissance", "geburt", "passport", "passaporto", "id ", "identity", "permit", "permis"),
    "medical": ("medical", "doctor", "pediatric", "vaccin", "prescription", "ricetta", "lab", "report", "referto"),
    "administration": ("commune", "comune", "allocation", "tax", "contract", "contratto"),
}


def guess_category(title: str) -> str:
    t = f" {title.lower()} "
    for cat, words in DOC_KEYWORDS.items():
        if any(w in t for w in words):
            return cat
    return "other"


def safe_name(name: str) -> str:
    name = re.sub(r"[^\w.\- ]+", "_", name).strip(" .") or "file"
    return name[:120]


def save_document(s: Session, data: bytes, original_name: str, title: str = "", category: str = "",
                  mime: str = "", source: str = "web", telegram_unique_id: str = "", notes: str = "") -> tuple[Document, bool]:
    if telegram_unique_id:
        existing = s.scalar(select(Document).where(Document.telegram_unique_id == telegram_unique_id))
        if existing:
            return existing, False
    original_name = safe_name(original_name or "document")
    title = (title or original_name.rsplit(".", 1)[0]).strip()[:200]
    sub = svc.now().strftime("%Y/%m")
    rel = f"{sub}/{uuid.uuid4().hex[:10]}_{original_name}"
    (settings.doc_dir / sub).mkdir(parents=True, exist_ok=True)
    (settings.doc_dir / rel).write_bytes(data)
    doc = Document(
        title=title, category=category if category in DOC_CATEGORIES else guess_category(title),
        filename=rel, original_name=original_name, mime=mime or mimetypes.guess_type(original_name)[0] or "application/octet-stream",
        size=len(data), notes=notes, source=source, telegram_unique_id=telegram_unique_id,
    )
    s.add(doc)
    s.commit()
    return doc, True


def delete_document(s: Session, doc: Document) -> None:
    path = settings.doc_dir / doc.filename
    if path.is_file():
        path.unlink()
    s.delete(doc)
    s.commit()


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


# ---------------------------------------------------------------- milestones

MILESTONE_SUGGESTIONS = [
    N_("First smile"), N_("First laugh"), N_("Holds head up"), N_("Follows objects with eyes"), N_("Grasps a toy"),
    N_("Rolls over (tummy to back)"), N_("Rolls over (back to tummy)"), N_("Sleeps through the night"), N_("First solid food"),
    N_("Sits without support"), N_("First tooth"), N_("Crawls"), N_("Says \"mama\" / \"papa\""), N_("Waves bye-bye"),
    N_("Pulls to stand"), N_("First steps"), N_("First word"), N_("First haircut"), N_("First bath"), N_("First trip"),
]


def milestones(s: Session) -> list[Milestone]:
    return list(s.scalars(select(Milestone).order_by(Milestone.achieved_on.desc(), Milestone.id.desc())))


def add_milestone(s: Session, title: str, on: date | None = None, notes: str = "", photo_id: int | None = None) -> Milestone:
    m = Milestone(title=title.strip()[:200], achieved_on=on or svc.today(), notes=notes.strip(), photo_id=photo_id)
    s.add(m)
    s.commit()
    return m


# ---------------------------------------------------------------- health diary

FEVER_C = 38.0


def health_entries(s: Session, since: datetime | None = None, until: datetime | None = None) -> list[HealthEntry]:
    q = select(HealthEntry).order_by(HealthEntry.at.desc())
    if since:
        q = q.where(HealthEntry.at >= since)
    if until:
        q = q.where(HealthEntry.at < until)
    return list(s.scalars(q))


def add_health(s: Session, temperature: float | None = None, symptoms: str = "", notes: str = "",
               at: datetime | None = None, method: str = "") -> HealthEntry:
    if temperature is not None and not 30 <= temperature <= 45:
        raise ValueError(t("Temperature should be in °C (30–45)"))
    e = HealthEntry(at=at or svc.now(), temperature_c=temperature, symptoms=symptoms.strip()[:300],
                    notes=notes.strip(), method=method)
    s.add(e)
    s.commit()
    return e


HEALTH_METHODS = (N_("rectal"), N_("ear"), N_("armpit"), N_("forehead"))
SYMPTOMS = (
    N_("cough"), N_("runny nose"), N_("fever"), N_("vomiting"), N_("diarrhea"), N_("constipation"), N_("rash"),
    N_("colic"), N_("reflux"), N_("poor feeding"), N_("unusually sleepy"), N_("teething"), N_("ear pain"),
    N_("eye discharge"),
)


def health_line(e: HealthEntry) -> str:
    parts = [f"{e.at:%d/%m %H:%M}"]
    if e.temperature_c is not None:
        parts.append(f"🌡 {e.temperature_c:.1f} °C" + (" 🔥" if e.temperature_c >= FEVER_C else "") + (f" ({t(e.method)})" if e.method else ""))
    if e.symptoms:
        parts.append(f"🤧 {e.symptoms}")
    if e.notes:
        parts.append(f"📝 {e.notes}")
    return " · ".join(parts)


# ---------------------------------------------------------------- stock

STOCK_PRESETS = [
    (N_("Diapers"), N_("pcs"), 30, 1, "diaper"), (N_("Wipes"), N_("packs"), 2, 1, ""), (N_("Formula"), N_("boxes"), 1, 1, ""),
    (N_("Diaper cream"), N_("tubes"), 1, 1, ""), (N_("Vitamin D drops"), N_("bottles"), 1, 1, ""),
]


def stock_items(s: Session) -> list[StockItem]:
    return list(s.scalars(select(StockItem).order_by(StockItem.name)))


def find_stock(s: Session, name: str) -> StockItem | None:
    name = name.strip().lower()
    items = stock_items(s)
    return next((i for i in items if i.name.lower() == name), None) or next((i for i in items if name in i.name.lower()), None)


def adjust_stock(s: Session, item: StockItem, change: str) -> StockItem:
    """'+50', '-2' or '20' (set)."""
    change = change.strip().replace(",", ".")
    value = float(change)
    if change.startswith(("+", "-")):
        item.quantity = max(item.quantity + value, 0)
    else:
        item.quantity = max(value, 0)
    if item.quantity > item.low_threshold:
        item.alerted = False
    s.commit()
    return item


def is_low(item: StockItem) -> bool:
    return item.low_threshold > 0 and item.quantity <= item.low_threshold


def low_stock_alerts(s: Session) -> list[StockItem]:
    """Items that just became low (alert once until restocked)."""
    out = []
    for item in stock_items(s):
        if is_low(item) and not item.alerted:
            item.alerted = True
            out.append(item)
        elif not is_low(item) and item.alerted:
            item.alerted = False
    s.commit()
    return out


def qty(v: float) -> str:
    return f"{v:g}"


def stock_text(s: Session) -> str:
    items = stock_items(s)
    if not items:
        return "📦 No stock items yet. Add them in the web app (Stock)."
    lines = ["📦 Stock:"]
    for i in items:
        lines.append(f"{'⚠️' if is_low(i) else '•'} {i.name}: {qty(i.quantity)} {i.unit}" + (f" (alert ≤ {qty(i.low_threshold)})" if i.low_threshold else ""))
    lines.append("\nUpdate: /stock diapers +50 · /stock wipes -1 · /stock formula 3")
    return "\n".join(lines)


# ---------------------------------------------------------------- family digest

def week_photos(s: Session, days: int = 7, limit: int = 10) -> list[Photo]:
    since = svc.now() - timedelta(days=days)
    photos = list(s.scalars(select(Photo).where(Photo.uploaded_at >= since, Photo.private.is_(False)).order_by(Photo.uploaded_at)))
    if len(photos) > limit:  # spread the selection over the week
        step = len(photos) / limit
        photos = [photos[int(i * step)] for i in range(limit)]
    return photos


def family_caption(s: Session, days: int = 7) -> str:
    profile = svc.get_profile(s)
    lines = ["🍍 " + t("{name}'s week", name=profile.name)]
    if profile.birth_date:
        lines[0] += " · " + t("{age} old", age=svc.age_str(profile.birth_date))
    w = s.scalar(select(Measurement).where(Measurement.weight_kg.is_not(None)).order_by(Measurement.measured_on.desc()).limit(1))
    h = s.scalar(select(Measurement).where(Measurement.height_cm.is_not(None)).order_by(Measurement.measured_on.desc()).limit(1))
    if w or h:
        lines.append("📏 " + " · ".join(x for x in (f"{w.weight_kg:g} kg" if w else "", f"{h.height_cm:g} cm" if h else "") if x))
    since = svc.today() - timedelta(days=days)
    ms = list(s.scalars(select(Milestone).where(Milestone.achieved_on >= since).order_by(Milestone.achieved_on)))
    if ms:
        lines.append("🌟 " + ", ".join(m.title for m in ms))
    lines.append(t("With love 💗"))
    return "\n".join(lines)


def week_photos_zip(s: Session, ids: list[int]) -> bytes:
    """The chosen photos of the week in one zip (for computers, where the share menu cannot send files)."""
    import io
    import zipfile

    wanted = set(ids)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for n, p in enumerate((p for p in week_photos(s, limit=100) if p.id in wanted), 1):
            path = settings.photo_dir / p.filename
            if path.is_file():
                z.write(path, f"{p.uploaded_at:%Y-%m-%d}_{n:02d}{path.suffix.lower() or '.jpg'}")
    return buf.getvalue()


WHATSAPP_REMIND_KEY = "whatsapp_share_reminder"


def whatsapp_reminder_on(s: Session) -> bool:
    return svc.kv_get(s, WHATSAPP_REMIND_KEY, "1") != "0"


def whatsapp_reminder_text(s: Session) -> str | None:
    """Weekly nudge to the parents: the photos are ready to share in the family WhatsApp group."""
    n = photo_count_week(s)
    if not n or not whatsapp_reminder_on(s):
        return None
    link = f"{settings.public_url}/photos/week" if settings.public_url else t("🖼 Photos → 📤 Share this week's photos")
    return t("📸 This week's photos ({n}) are ready for the family WhatsApp group: open {link} on your phone and tap Share.",
             n=n, link=link)


def family_digest_due(s: Session) -> bool:
    current = svc.now()
    if current.weekday() != settings.family_digest_weekday or current.hour < settings.family_digest_hour:
        return False
    key = "last_family_digest"
    if svc.kv_get(s, key) == current.date().isoformat():
        return False
    svc.kv_set(s, key, current.date().isoformat())
    return True


async def send_family_digest(bot, s: Session, chat_ids: set[int] | None = None) -> int:
    """Send this week's photos + caption. Returns number of chats reached."""
    from telegram import InputMediaPhoto

    chat_ids = chat_ids if chat_ids is not None else svc.family_chat_ids(s)
    photos = [p for p in week_photos(s) if (settings.photo_dir / p.filename).is_file()
              and (settings.photo_dir / p.filename).stat().st_size < 10_000_000]
    caption = family_caption(s)
    sent = 0
    for chat_id in chat_ids:
        try:
            if photos:
                media = [InputMediaPhoto((settings.photo_dir / p.filename).read_bytes(), caption=caption if i == 0 else None)
                         for i, p in enumerate(photos)]
                await bot.send_media_group(chat_id, media)
            else:
                await bot.send_message(chat_id, caption + "\n(No new photos this week)")
            sent += 1
        except Exception as exc:  # one failing chat shouldn't stop the others
            import logging

            logging.getLogger(__name__).warning("Family digest to %s failed: %s", chat_id, exc)
    return sent


def photo_count_week(s: Session) -> int:
    return s.scalar(select(func.count(Photo.id)).where(Photo.uploaded_at >= svc.now() - timedelta(days=7), Photo.private.is_(False))) or 0
