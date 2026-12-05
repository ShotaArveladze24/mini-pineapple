"""Background loop: sends event reminders and the morning summary on Telegram."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from sqlalchemy import select

from . import services as svc
from . import vaccines as vx
from .config import settings
from .db import SessionLocal
from .models import Event, VaccineDose

log = logging.getLogger(__name__)


def _due_reminders() -> list[tuple[int, str]]:
    """Return (event_id, message) for reminders due now; skip ones far in the past."""
    out = []
    current = svc.now()
    with SessionLocal() as s:
        # to-do deadlines are excluded: their task sends the reminder (once, with a ✅ Done button)
        candidates = s.scalars(select(Event).where(Event.done.is_(False), Event.reminded.is_(False), Event.source != "todo"))
        for ev in candidates:
            if ev.starts_at - timedelta(minutes=ev.remind_minutes_before) > current:
                continue
            if ev.starts_at < current - timedelta(days=1):
                ev.reminded = True  # too old to be useful
                continue
            icon = svc.CATEGORIES.get(ev.category, "📌")
            what = "Deadline" if ev.kind == "deadline" else "Appointment"
            fmt = "%a %d/%m/%Y" if ev.kind == "deadline" or ev.all_day else "%a %d/%m/%Y %H:%M"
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


def _due_vaccine_visits() -> list[tuple[list[int], str, str]]:
    """Visits whose reminder date has come: (dose ids, message, due ISO date)."""
    today = svc.today()
    horizon = today + timedelta(days=settings.vaccine_remind_days)
    out = []
    with SessionLocal() as s:
        pending = s.scalars(
            select(VaccineDose)
            .where(VaccineDose.given_on.is_(None), VaccineDose.skipped.is_(False), VaccineDose.reminded.is_(False))
            .where(VaccineDose.due_date <= horizon)
            .order_by(VaccineDose.due_date, VaccineDose.sort)
        )
        by_date: dict = {}
        for d in pending:
            by_date.setdefault(d.due_date, []).append(d)
        for due, items in by_date.items():
            title = "💉 Vaccination visit coming up — time to book the pediatrician" if due > today else "💉 Vaccinations due"
            msg = vx.visit_text(due, items, title) + "\n\nWhen done: tap below or /vaccinated <id>"
            out.append(([d.id for d in items], msg, due.isoformat()))
    return out


def _mark_vaccines_reminded(ids: list[int]) -> None:
    with SessionLocal() as s:
        for i in ids:
            d = s.get(VaccineDose, i)
            if d:
                d.reminded = True
        s.commit()


def _due_todo_reminders() -> list[tuple[int, str]]:
    from . import todo

    with SessionLocal() as s:
        return todo.due_reminders(s)


def _mark_todo_reminded(task_id: int) -> None:
    from .models import TodoTask

    with SessionLocal() as s:
        task = s.get(TodoTask, task_id)
        if task:
            task.reminded = True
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


async def _broadcast(bot, text: str, reply_markup=None) -> bool:
    with SessionLocal() as s:
        chat_ids = svc.approved_chat_ids(s)
    sent = False
    for chat_id in chat_ids:
        try:
            await bot.send_message(chat_id, text, disable_web_page_preview=True, reply_markup=reply_markup)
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
    for ids, msg, _due in await asyncio.to_thread(_due_vaccine_visits):
        from .bot import vaccine_buttons

        with SessionLocal() as s:
            markup = vaccine_buttons([s.get(VaccineDose, i) for i in ids])
        if await _broadcast(bot_app.bot, msg, markup):
            await asyncio.to_thread(_mark_vaccines_reminded, ids)
    for task_id, msg in await asyncio.to_thread(_due_todo_reminders):
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup

        markup = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Done", callback_data=f"td:{task_id}")]])
        if await _broadcast(bot_app.bot, msg, markup):
            await asyncio.to_thread(_mark_todo_reminded, task_id)
    digest = await asyncio.to_thread(_digest_if_due)
    if digest:
        await _broadcast(bot_app.bot, digest)
    await _care_meds_stock_family(bot_app)


def _collect_misc() -> tuple[str | None, list[tuple[int, str]], list[str], bool, str | None]:
    from . import care, extras, meds

    with SessionLocal() as s:
        feed = care.feed_reminder_due(s)
        due_meds = [(m.id, f"💊 Time for {m.name}" + (f" ({m.dose_text})" if m.dose_text else "") + f" — {slot}")
                    for m, slot in meds.due_regular(s)]
        low = [f"📦 Running low: {i.name} — {extras.qty(i.quantity)} {i.unit} left" for i in extras.low_stock_alerts(s)]
        week_due = extras.family_digest_due(s)  # once a week, at the family digest time
        family = week_due and bool(svc.family_chat_ids(s))
        whatsapp = extras.whatsapp_reminder_text(s) if week_due else None
    return feed, due_meds, low, family, whatsapp


async def _care_meds_stock_family(bot_app) -> None:
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    from . import extras

    feed, due_meds, low, family, whatsapp = await asyncio.to_thread(_collect_misc)
    if feed:
        await _broadcast(bot_app.bot, feed)
    for med_id, text in due_meds:
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Given", callback_data=f"md:{med_id}")]])
        await _broadcast(bot_app.bot, text, markup)
    for text in low:
        await _broadcast(bot_app.bot, text + "\nUpdate with /stock <name> +<qty>")
    if whatsapp:
        await _broadcast(bot_app.bot, whatsapp)
    if family:
        with SessionLocal() as s:
            await extras.send_family_digest(bot_app.bot, s)


async def reminder_loop(app) -> None:
    while True:
        try:
            await check_once(app)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Reminder loop error")
        await asyncio.sleep(60)
