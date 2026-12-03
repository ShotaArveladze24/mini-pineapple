"""Background loop: sends event reminders and the morning summary on Telegram."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from sqlalchemy import select

from . import services as svc
from .config import settings
from .db import SessionLocal
from .models import Event

log = logging.getLogger(__name__)


def _due_reminders() -> list[tuple[int, str]]:
    """Return (event_id, message) for reminders due now; skip ones far in the past."""
    out = []
    current = svc.now()
    with SessionLocal() as s:
        candidates = s.scalars(select(Event).where(Event.done.is_(False), Event.reminded.is_(False)))
        for ev in candidates:
            if ev.starts_at - timedelta(minutes=ev.remind_minutes_before) > current:
                continue
            if ev.starts_at < current - timedelta(days=1):
                ev.reminded = True  # too old to be useful
                continue
            icon = svc.CATEGORIES.get(ev.category, "📌")
            what = "Deadline" if ev.kind == "deadline" else "Appointment"
            fmt = "%a %d/%m/%Y" if ev.kind == "deadline" else "%a %d/%m/%Y %H:%M"
            msg = f"🔔 {what} {svc.humanize_delta(ev.starts_at)}\n{icon} {ev.title}\n🕒 {ev.starts_at.strftime(fmt)}"
            if ev.location:
                msg += f"\n📍 {ev.location}"
            if ev.notes:
                msg += f"\n📝 {ev.notes}"
            msg += f"\n\nMark done: /done {ev.id}"
            out.append((ev.id, msg))
        s.commit()
    return out


def _mark_reminded(event_id: int) -> None:
    with SessionLocal() as s:
        ev = s.get(Event, event_id)
        if ev:
            ev.reminded = True
            s.commit()


def _digest_if_due() -> str | None:
    current = svc.now()
    if current.hour < settings.daily_digest_hour:
        return None
    with SessionLocal() as s:
        key = "last_digest"
        if svc.kv_get(s, key) == current.date().isoformat():
            return None
        svc.kv_set(s, key, current.date().isoformat())
        return svc.digest_text(s)


async def _broadcast(bot, text: str) -> bool:
    with SessionLocal() as s:
        chat_ids = svc.approved_chat_ids(s)
    sent = False
    for chat_id in chat_ids:
        try:
            await bot.send_message(chat_id, text, disable_web_page_preview=True)
            sent = True
        except Exception as exc:
            log.warning("Could not send to %s: %s", chat_id, exc)
    return sent


async def check_once(app) -> None:
    bot_app = getattr(app.state, "bot", None)
    if bot_app is None:
        return
    for event_id, msg in await asyncio.to_thread(_due_reminders):
        if await _broadcast(bot_app.bot, msg):
            await asyncio.to_thread(_mark_reminded, event_id)
    digest = await asyncio.to_thread(_digest_if_due)
    if digest:
        await _broadcast(bot_app.bot, digest)


async def reminder_loop(app) -> None:
    while True:
        try:
            await check_once(app)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Reminder loop error")
        await asyncio.sleep(60)
