"""Daily diary: your own notes plus a timeline built from everything logged that day."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from . import care
from . import services as svc
from .i18n import LabelDict, N_, fmt, t, tn
from .extras import health_line
from .models import DiaryEntry, Event, HealthEntry, Measurement, MedicineDose, Milestone, Photo, VaccineDose

MOODS = {"😊": N_("happy"), "😌": N_("calm"), "😐": N_("so-so"), "😢": N_("fussy"), "😴": N_("sleepy"), "🤒": N_("unwell")}


def day_bounds(d: date) -> tuple[datetime, datetime]:
    day0 = datetime.combine(d, datetime.min.time())
    return day0, day0 + timedelta(days=1)


def split_mood(text: str) -> tuple[str, str]:
    """'😊 great day' -> ('😊', 'great day')."""
    text = text.strip()
    for m in MOODS:
        if text.startswith(m):
            return m, text[len(m):].strip()
    return "", text


def add_entry(s: Session, text: str, at: datetime | None = None, mood: str = "", source: str = "web") -> DiaryEntry:
    if not mood:
        mood, text = split_mood(text)
    text = text.strip()
    if not text and not mood:
        raise ValueError(t("Write something for the diary"))
    e = DiaryEntry(at=at or svc.now(), text=text[:4000], mood=mood if mood in MOODS else "", source=source)
    s.add(e)
    s.commit()
    return e


def entries(s: Session, d: date) -> list[DiaryEntry]:
    a, b = day_bounds(d)
    return list(s.scalars(select(DiaryEntry).where(DiaryEntry.at >= a, DiaryEntry.at < b).order_by(DiaryEntry.at)))


def photos(s: Session, d: date) -> list[Photo]:
    a, b = day_bounds(d)
    return list(s.scalars(select(Photo).where(Photo.uploaded_at >= a, Photo.uploaded_at < b).order_by(Photo.uploaded_at)))


def _item(at: datetime | None, icon: str, text: str, kind: str, **extra) -> dict:
    return {"at": at, "icon": icon, "text": text, "kind": kind, **extra}


def timeline(s: Session, d: date) -> list[dict]:
    """Everything that happened on day d. Items without a time (at=None) come first."""
    a, b = day_bounds(d)
    items: list[dict] = []

    # care log
    for e in care.events_between(s, a, b):
        if e.kind == "sleep" and e.end_at:
            text = "😴 " + t("Sleep until {time} ({duration})", time=f"{e.end_at:%H:%M}",
                             duration=care.fmt_duration(care._minutes(e.start_at, e.end_at)))
        else:
            text = care.describe(e).split(" ", 1)[1]
        if e.notes and not e.notes.startswith("babybot#"):
            text += f" · {e.notes}"
        items.append(_item(e.start_at, "", text, "care", care_kind=e.kind))
    for e in care.sleeps_overlapping(s, a, b):  # night sleep that began the evening before
        if e.start_at < a and e.end_at and e.end_at < b:
            items.append(_item(e.end_at, "👀", t("Woke up after {duration} (asleep since {time} the day before)",
                                                 duration=care.fmt_duration(care._minutes(e.start_at, e.end_at)),
                                                 time=f"{e.start_at:%H:%M}"), "care", care_kind="sleep"))

    for dose in s.scalars(select(MedicineDose).options(selectinload(MedicineDose.medicine))
                          .where(MedicineDose.given_at >= a, MedicineDose.given_at < b)):
        text = dose.medicine.name + (f" {dose.amount_text}" if dose.amount_text else "")
        items.append(_item(dose.given_at, "💊", text + (f" · {dose.notes}" if dose.notes else ""), "med"))

    for h in s.scalars(select(HealthEntry).where(HealthEntry.at >= a, HealthEntry.at < b)):
        items.append(_item(h.at, "🩺", health_line(h).split(" · ", 1)[-1], "health", fever=bool(h.temperature_c and h.temperature_c >= 38)))

    for ev in s.scalars(select(Event).where(Event.starts_at >= a, Event.starts_at < b)):
        icon = "⏰" if ev.kind == "deadline" else "📅"
        items.append(_item(ev.starts_at, icon, ev.title + (f" · {ev.location}" if ev.location else ""), "event"))

    for m in s.scalars(select(Measurement).where(Measurement.measured_on == d)):
        parts = [f"{m.weight_kg:.2f} kg" if m.weight_kg else "", f"{m.height_cm:g} cm" if m.height_cm else "",
                 t("head {cm} cm", cm=f"{m.head_cm:g}") if m.head_cm else ""]
        items.append(_item(None, "📏", " · ".join(p for p in parts if p), "growth"))

    for ms in s.scalars(select(Milestone).where(Milestone.achieved_on == d)):
        items.append(_item(None, "🌟", ms.title, "milestone"))

    for v in s.scalars(select(VaccineDose).where(VaccineDose.given_on == d)):
        items.append(_item(None, "💉", f"{t(v.name) if v.name else ''} — {t(v.dose_label) if v.dose_label else ''}".strip(" —"), "vaccine"))

    for n in entries(s, d):
        items.append(_item(n.at, n.mood or "📝", n.text, "note", id=n.id))

    for p in photos(s, d):
        items.append(_item(p.uploaded_at, "📷", p.caption or t("Photo"), "photo", id=p.id))

    return sorted(items, key=lambda i: (i["at"] is not None, i["at"] or a))


def title(s: Session, d: date) -> str:
    profile = svc.get_profile(s)
    age = f" · {svc.age_str(profile.birth_date, d)}" if profile.birth_date and d >= profile.birth_date else ""
    return f"{fmt(d, '%A %d/%m/%Y')}{age}"


def diary_text(s: Session, d: date) -> str:
    a, _ = day_bounds(d)
    sm = care.day_summary(s, a)
    lines = [f"📔 Diary · {title(s, d)}"]
    if sm["logged"]:
        lines.append(f"🍼 {sm['feeds']} feeds · 🧷 {sm['diapers']} diapers · 😴 {care.fmt_duration(sm['sleep_minutes'])}"
                     f" ({sm['sleeps']} sleeps, longest {care.fmt_duration(sm['longest_sleep'])})")
    items = timeline(s, d)
    notes = [i for i in items if i["kind"] == "note"]
    if notes:
        lines.append("")
        lines += [f"{i['icon']} {i['at']:%H:%M} {i['text']}" for i in notes]
    others = [i for i in items if i["kind"] != "note"]
    if others:
        lines.append("")
        for i in others[-40:]:
            when = f"{i['at']:%H:%M} " if i["at"] else ""
            lines.append(f"{when}{(i['icon'] + ' ') if i['icon'] else ''}{i['text']}")
    if len(lines) == 1:
        lines.append("Nothing yet. Add a note with /diary <text>, e.g. /diary 😊 First walk in the park")
    return "\n".join(lines)
