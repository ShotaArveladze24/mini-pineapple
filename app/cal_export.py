"""Export a Calendar entry: "Add to Google Calendar" link, .ics file (any calendar app), WhatsApp message."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode

from . import i18n
from .config import settings
from .i18n import t
from .models import Event

DURATION = timedelta(hours=1)  # appointments have no end time here


def _all_day(ev: Event) -> bool:
    return ev.kind == "deadline" or ev.all_day


def _details(ev: Event) -> str:
    parts = [ev.notes.strip()] if ev.notes.strip() else []
    if ev.doctor_id and ev.doctor:
        d = ev.doctor
        parts.append("🩺 " + " · ".join(x for x in (d.name, d.specialty, d.phone) if x))
    return "\n".join(parts)


def google_url(ev: Event) -> str:
    """Opens Google Calendar with the event filled in: the user only taps Save."""
    if _all_day(ev):
        day = ev.starts_at.date()
        dates = f"{day:%Y%m%d}/{day + timedelta(days=1):%Y%m%d}"
    else:
        dates = f"{ev.starts_at:%Y%m%dT%H%M%S}/{ev.starts_at + DURATION:%Y%m%dT%H%M%S}"
    q = {"action": "TEMPLATE", "text": ev.title, "dates": dates, "ctz": settings.tz.key}
    if ev.location:
        q["location"] = ev.location
    details = _details(ev)
    if details:
        q["details"] = details
    return "https://calendar.google.com/calendar/render?" + urlencode(q, quote_via=quote)


def when_text(ev: Event) -> str:
    return i18n.fmt(ev.starts_at, "%a %d/%m/%Y" if _all_day(ev) else "%a %d/%m/%Y %H:%M")


def whatsapp_text(ev: Event) -> str:
    lines = [f"🗓 {ev.title}", f"📅 {when_text(ev)}"]
    if ev.location:
        lines.append(f"📍 {ev.location}")
    details = _details(ev)
    if details:
        lines.append(details)
    lines.append("")
    lines.append(t("Add it to Google Calendar:") + " " + google_url(ev))
    return "\n".join(lines)


def whatsapp_url(ev: Event) -> str:
    """Opens WhatsApp (app on the phone, WhatsApp Web on a computer) with the message ready: pick the chat or group."""
    return "https://wa.me/?text=" + quote(whatsapp_text(ev))


def _esc(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def _fold(line: str) -> str:
    out, cur = [], line.encode("utf-8")
    while len(cur) > 73:
        cut = 73
        while cut and (cur[cut] & 0xC0) == 0x80:  # don't split a UTF-8 character
            cut -= 1
        out.append(cur[:cut].decode("utf-8"))
        cur = cur[cut:]
    out.append(cur.decode("utf-8"))
    return "\r\n ".join(out)


def _utc(dt: datetime) -> str:
    return dt.replace(tzinfo=settings.tz).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def ics(ev: Event) -> str:
    """An iCalendar file with one event (Apple Calendar, Outlook, Google Calendar import, …)."""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Mini Pineapple//Calendar//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", "BEGIN:VEVENT", f"UID:{ev.uid}@mini-pineapple",
             f"DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"]
    if _all_day(ev):
        day = ev.starts_at.date()
        lines += [f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}"]
    else:
        lines += [f"DTSTART:{_utc(ev.starts_at)}", f"DTEND:{_utc(ev.starts_at + DURATION)}"]
    lines.append(f"SUMMARY:{_esc(ev.title)}")
    if ev.location:
        lines.append(f"LOCATION:{_esc(ev.location)}")
    details = _details(ev)
    if details:
        lines.append(f"DESCRIPTION:{_esc(details)}")
    if 0 <= ev.remind_minutes_before <= 60 * 24 * 60 and ev.source != "todo":
        lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_esc(ev.title)}",
                  f"TRIGGER:-PT{ev.remind_minutes_before}M", "END:VALARM"]
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(_fold(x) for x in lines) + "\r\n"


def ics_filename(ev: Event) -> str:
    safe = "".join(c if c.isalnum() else "-" for c in ev.title)[:40].strip("-") or "event"
    return f"{ev.starts_at:%Y-%m-%d}-{safe}.ics"
