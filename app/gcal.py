"""Google Calendar → Mini Pineapple, without the Google API.

Every calendar in Google Calendar has a "Secret address in iCal format" (an .ics link). The app downloads it every
SYNC_MINUTES and copies the events into the Calendar page. It is one-way: Google is the source for these events,
so changes made to them in Google show up here at the next sync, and events added here are not sent to Google.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import date, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import services as svc
from .config import settings
from .db import SessionLocal
from .i18n import t
from .models import Event

log = logging.getLogger("mini_pineapple.gcal")

SOURCE = "gcal"
SYNC_MINUTES = 20
PAST_DAYS, FUTURE_DAYS = 60, 400  # events in this window are kept in step with Google
MAX_BYTES = 10 * 1024 * 1024
NO_REMINDER = -1
KV_URLS, KV_REMIND, KV_STATUS = "gcal_urls", "gcal_remind", "gcal_status"

MEDICAL_WORDS = ("pediatr", "doctor", "dott", "medic", "médic", "vaccin", "hospital", "ospedale", "clinic", "arzt",
                 "visita", "controllo", "check-up", "dentist", "farmac", "pharm")
BUREAU_WORDS = ("comune", "commune", "gemeinde", "ufficio", "office", "tax", "tasse", "assicura", "insurance",
                "assurance", "notai", "notary", "ambasciata", "consolat", "permesso", "permit")


# ---------------------------------------------------------------- settings

def get_urls(s: Session) -> list[str]:
    return [u for u in svc.kv_get(s, KV_URLS, "").split("\n") if u.strip()]


def normalise_url(url: str) -> str:
    url = url.strip()
    if url.startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    if not url.startswith("https://"):
        raise ValueError(t("The calendar link must start with https:// (use the “Secret address in iCal format”)"))
    return url


def set_urls(s: Session, urls: list[str]) -> None:
    svc.kv_set(s, KV_URLS, "\n".join(normalise_url(u) for u in urls if u.strip()))


def get_remind(s: Session) -> int:
    try:
        return int(svc.kv_get(s, KV_REMIND, str(NO_REMINDER)))
    except ValueError:
        return NO_REMINDER


def get_status(s: Session) -> dict:
    try:
        return json.loads(svc.kv_get(s, KV_STATUS, "") or "{}")
    except ValueError:
        return {}


def mask(url: str) -> str:
    """Show enough of a secret link to recognise it, not enough to use it."""
    return url[:45] + "…" + url[-12:] if len(url) > 60 else url[:20] + "…"


def feed_id(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:8]


# ---------------------------------------------------------------- parsing

def _local(value) -> tuple[datetime, bool]:
    """iCal start → (naive local datetime, all_day)."""
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(settings.tz).replace(tzinfo=None)
        return value.replace(microsecond=0), False
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day), True
    raise ValueError(f"unsupported date {value!r}")


def _key_part(value) -> str:
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(settings.tz).replace(tzinfo=None).isoformat()
    return value.isoformat()


def guess_category(text: str) -> str:
    low = text.lower()
    if any(w in low for w in MEDICAL_WORDS):
        return "medical"
    if any(w in low for w in BUREAU_WORDS):
        return "bureaucratic"
    return "other"


def parse(ics: bytes, fid: str, start: datetime, end: datetime) -> dict[str, dict]:
    """Occurrences between start and end, keyed by a stable id (recurring events expanded)."""
    import icalendar
    import recurring_ical_events

    cal = icalendar.Calendar.from_ical(ics)
    out = {}
    for comp in recurring_ical_events.of(cal, skip_bad_series=True).between(start, end):
        if str(comp.get("STATUS", "")).upper() == "CANCELLED":
            continue
        dtstart = comp.get("DTSTART")
        if dtstart is None:
            continue
        starts_at, all_day = _local(dtstart.dt)
        rid = comp.get("RECURRENCE-ID")
        key = f"{fid}|{comp.get('UID', '')}|{_key_part(rid.dt if rid is not None else dtstart.dt)}"
        title = str(comp.get("SUMMARY", "")).strip() or t("(no title)")
        location = str(comp.get("LOCATION", "")).strip()
        notes = str(comp.get("DESCRIPTION", "")).strip()
        out[key[:300]] = {
            "title": title[:200], "starts_at": starts_at, "all_day": all_day, "location": location[:200],
            "notes": notes[:2000], "category": guess_category(f"{title} {location} {notes}"),
        }
    return out


# ---------------------------------------------------------------- sync

def download(url: str) -> bytes:
    with httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": "MiniPineapple-calendar-sync"}) as c:
        r = c.get(url)
        r.raise_for_status()
        if len(r.content) > MAX_BYTES:
            raise ValueError("calendar file too large")
        return r.content


def apply(s: Session, fid: str, items: dict[str, dict], start: datetime, remind: int) -> dict[str, int]:
    """Bring this feed's events in the window in line with the downloaded items."""
    existing = {e.external_id: e for e in s.scalars(
        select(Event).where(Event.source == SOURCE, Event.external_id.like(f"{fid}|%")))}
    added = updated = removed = 0
    for key, it in items.items():
        ev = existing.pop(key, None)
        minutes = 0 if remind == NO_REMINDER else remind
        if ev is None:
            ev = Event(source=SOURCE, external_id=key, kind="appointment", done=False, **it,
                       remind_minutes_before=minutes)
            ev.reminded = remind == NO_REMINDER or ev.starts_at - timedelta(minutes=minutes) < svc.now()
            s.add(ev)
            added += 1
            continue
        changed = False
        for field, value in it.items():
            if getattr(ev, field) != value:
                setattr(ev, field, value)
                changed = True
        if ev.remind_minutes_before != minutes:
            ev.remind_minutes_before, changed = minutes, True
        if changed:
            ev.reminded = remind == NO_REMINDER or ev.starts_at - timedelta(minutes=minutes) < svc.now()
            updated += 1
    for ev in existing.values():  # gone from Google (deleted or moved out of the window)
        if ev.starts_at >= start:
            s.delete(ev)
            removed += 1
    s.commit()
    return {"added": added, "updated": updated, "removed": removed}


def sync_all() -> dict:
    """Download every configured calendar and update the events. Safe to call from a thread."""
    with SessionLocal() as s:
        urls, remind = get_urls(s), get_remind(s)
    now = svc.now()
    start, end = now - timedelta(days=PAST_DAYS), now + timedelta(days=FUTURE_DAYS)
    status = {"at": now.isoformat(timespec="minutes"), "calendars": len(urls), "events": 0, "errors": []}
    for url in urls:
        fid = feed_id(url)
        try:
            items = parse(download(url), fid, start, end)
            with SessionLocal() as s:
                result = apply(s, fid, items, start, remind)
            status["events"] += len(items)
            log.info("Calendar %s: %d events (%s)", fid, len(items), result)
        except Exception as exc:  # keep the events we already have if Google can't be reached
            log.warning("Calendar %s could not be synced: %s", fid, exc)
            status["errors"].append(f"{mask(url)}: {type(exc).__name__}: {str(exc)[:150]}")
    with SessionLocal() as s:
        svc.kv_set(s, KV_STATUS, json.dumps(status))
    return status


def remove_feed_events(s: Session, url: str, from_date: datetime | None = None) -> int:
    """When a calendar is disconnected: drop its events (by default only from today on, history stays)."""
    from_date = from_date or datetime.combine(svc.today(), datetime.min.time())
    evs = list(s.scalars(select(Event).where(Event.source == SOURCE, Event.external_id.like(f"{feed_id(url)}|%"),
                                             Event.starts_at >= from_date)))
    for ev in evs:
        s.delete(ev)
    s.commit()
    return len(evs)


async def sync_loop() -> None:
    """Runs for the life of the app: first sync shortly after start, then every SYNC_MINUTES."""
    await asyncio.sleep(30)
    while True:
        try:
            with SessionLocal() as s:
                has_urls = bool(get_urls(s))
            if has_urls:
                await asyncio.to_thread(sync_all)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Calendar sync failed")
        await asyncio.sleep(SYNC_MINUTES * 60)
