"""Doctors: contacts, a log of past visits and the next visits. Visits are Calendar appointments linked to a doctor."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from . import services as svc
from .i18n import t
from .models import Doctor, Event

_URL_RX = re.compile(r"https?://[^\s<>\"'`]+", re.I)


def clean_url(value: str) -> str:
    """A website as a safe http(s) link ("" if it is not one). "www.x.it" becomes "https://www.x.it"."""
    value = (value or "").strip()
    if not value:
        return ""
    if not re.match(r"[a-z][a-z0-9+.-]*://", value, re.I):
        value = "https://" + value
    return value[:300] if _URL_RX.fullmatch(value) else ""


def tel_link(phone: str) -> str:
    return re.sub(r"[^\d+]", "", phone or "")


def list_doctors(s: Session, q: str = "") -> list[Doctor]:
    query = select(Doctor).options(selectinload(Doctor.visits)).order_by(func.lower(Doctor.name))
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(Doctor.name.ilike(like) | Doctor.specialty.ilike(like) | Doctor.address.ilike(like)
                            | Doctor.notes.ilike(like))
    return list(s.scalars(query))


def save_doctor(s: Session, doctor: Doctor | None, *, name: str, specialty: str = "", phone: str = "", email: str = "",
                website: str = "", address: str = "", notes: str = "") -> Doctor:
    name = (name or "").strip()[:150]
    if not name:
        raise ValueError(t("Write the doctor's name"))
    website_clean = clean_url(website)
    if website.strip() and not website_clean:
        raise ValueError(t("The website is not a valid address"))
    if doctor is None:
        doctor = Doctor(name=name)
        s.add(doctor)
    doctor.name = name
    doctor.specialty = (specialty or "").strip()[:100]
    doctor.phone = (phone or "").strip()[:60]
    doctor.email = (email or "").strip()[:150]
    doctor.website = website_clean
    doctor.address = (address or "").strip()[:300]
    doctor.notes = (notes or "").strip()
    s.commit()
    return doctor


def delete_doctor(s: Session, doctor: Doctor) -> None:
    """The visits stay in the Calendar, without the doctor."""
    for ev in s.scalars(select(Event).where(Event.doctor_id == doctor.id)):
        ev.doctor_id = None
    s.flush()
    s.delete(doctor)
    s.commit()


def _upcoming(ev: Event, current: datetime) -> bool:
    return not ev.done and ev.starts_at >= current - timedelta(hours=6)


def next_visits(doctor: Doctor, current: datetime | None = None) -> list[Event]:
    current = current or svc.now()
    return [e for e in doctor.visits if _upcoming(e, current)]


def past_visits(doctor: Doctor, current: datetime | None = None) -> list[Event]:
    """Newest first."""
    current = current or svc.now()
    return [e for e in reversed(doctor.visits) if not _upcoming(e, current)]


def add_visit(s: Session, doctor: Doctor, when: datetime, *, title: str = "", notes: str = "", outcome: str = "",
              remind: int | None = 1440) -> Event:
    """A visit is a medical appointment in the Calendar. A visit in the past is logged as done, without a reminder."""
    ev = svc.add_event(s, title.strip() or t("Visit: {name}", name=doctor.name), when, kind="appointment",
                       category="medical", location=doctor.address, notes=notes, remind_minutes_before=remind or 0)
    ev.doctor_id = doctor.id
    ev.outcome = (outcome or "").strip()
    if when < svc.now() - timedelta(hours=1):
        ev.done, ev.reminded = True, True
    s.commit()
    return ev


def linkable_events(s: Session) -> list[Event]:
    """Appointments without a doctor (last 6 months and the future), e.g. imported from Google Calendar."""
    current = svc.now()
    return list(s.scalars(
        select(Event).where(Event.doctor_id.is_(None), Event.kind == "appointment", Event.source != "todo",
                            Event.starts_at >= current - timedelta(days=183))
        .order_by(Event.starts_at).limit(80)))


def link(s: Session, doctor: Doctor, ev: Event) -> None:
    ev.doctor_id = doctor.id
    if not ev.location and doctor.address and ev.source != "gcal":
        ev.location = doctor.address
    s.commit()


def text_summary(s: Session, q: str = "") -> str:
    """For Telegram: /doctors [name]."""
    docs = list_doctors(s, q)
    if not docs:
        return t("No doctors found.") if q else t("No doctors yet: add them on the website (🩺 Doctors).")
    current = svc.now()
    lines = []
    for d in docs:
        line = f"🩺 {d.name}" + (f" — {d.specialty}" if d.specialty else "")
        if d.phone:
            line += f"\n   📞 {d.phone}"
        if d.email:
            line += f"\n   ✉️ {d.email}"
        if d.website:
            line += f"\n   🌐 {d.website}"
        if d.address:
            line += f"\n   📍 {d.address}"
        nxt = next_visits(d, current)
        if nxt:
            line += "\n   🗓 " + t("Next visit") + ": " + nxt[0].starts_at.strftime("%a %d/%m/%Y %H:%M")
        past = past_visits(d, current)
        if past:
            line += "\n   ↩ " + t("Last visit") + ": " + past[0].starts_at.strftime("%d/%m/%Y")
        lines.append(line)
    return "\n\n".join(lines)
