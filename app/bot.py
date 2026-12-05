"""Telegram bot: same functions as the web app, via chat commands."""

from __future__ import annotations

import asyncio
import functools
import logging
from datetime import time

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from . import services as svc
from . import vaccines as vx
from .config import settings
from .db import SessionLocal
from .models import Article, Event, Photo, Playlist

log = logging.getLogger(__name__)

HELP = """🍍 <b>Mini Pineapple</b>

<b>Growth</b>
/weight 4.35 [date] — weight (kg or grams)
/height 55.5 [date] — height in cm
/head 37 [date] — head circumference in cm
/growth — latest measurements

<b>Calendar</b> (add <code>#medical</code> or <code>#bureaucratic</code>)
<code>/event 12/12/2026 10:30 Pediatrician #medical</code>
<code>/deadline 31/12/2026 Register birth #bureaucratic</code>
/events — upcoming · /today — summary
/done 12 — mark item done

<b>Vaccines</b>
/vaccines — next visit, overdue, progress
/vaccinated 12 [date] — mark dose #12 given (several: 12,13)

<b>Videos</b>
/playlists — list · /videos <i>name</i> — show a playlist
/addvideo <i>playlist</i> | <i>url</i> [| title]
…or just send me a link and pick the playlist

<b>Knowledge</b>
/kb <i>word</i> — search · /kb — list repositories
/article 7 — read an article
/note <i>repo</i> | <i>title</i> | <i>text</i>

<b>Photos</b>
Send me a picture to save it (the caption is kept)
/photos — count and last picture

Dates: <code>dd/mm/yyyy</code>, <code>dd/mm</code>, <code>today</code>, <code>tomorrow</code>"""

COMMANDS = [
    BotCommand("help", "What I can do"),
    BotCommand("weight", "Record weight"),
    BotCommand("height", "Record height"),
    BotCommand("head", "Record head circumference"),
    BotCommand("growth", "Latest measurements"),
    BotCommand("event", "Add an appointment"),
    BotCommand("deadline", "Add a deadline"),
    BotCommand("events", "Upcoming appointments and deadlines"),
    BotCommand("today", "Today's summary"),
    BotCommand("done", "Mark an item done"),
    BotCommand("vaccines", "Vaccination plan: next visit"),
    BotCommand("vaccinated", "Mark a vaccine dose as given"),
    BotCommand("playlists", "Video playlists"),
    BotCommand("videos", "Videos in a playlist"),
    BotCommand("addvideo", "Add a video to a playlist"),
    BotCommand("kb", "Search the knowledge base"),
    BotCommand("article", "Read an article"),
    BotCommand("note", "Add a knowledge article"),
    BotCommand("photos", "Photo count and last picture"),
    BotCommand("id", "Show this chat's id"),
]


def _chat_name(update: Update) -> str:
    chat = update.effective_chat
    user = update.effective_user
    if chat and chat.title:
        return chat.title
    if user:
        return " ".join(x for x in (user.first_name, user.last_name) if x) + (f" (@{user.username})" if user.username else "")
    return ""


def authorized(func):
    """Only approved chats may use the bot. Unknown chats are registered as pending."""

    @functools.wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat = update.effective_chat
        if chat is None:
            return
        with SessionLocal() as s:
            role = svc.chat_role(s, chat.id)
            if role is None:
                svc.register_chat(s, chat.id, _chat_name(update))
        ok = role == "parent"
        if role == "family":
            if update.effective_message and not update.callback_query:
                await update.effective_message.reply_text(
                    "💗 Hi! This chat receives a weekly photo digest of the baby. Nothing else to do here."
                )
            return
        if not ok:
            if update.callback_query:
                await update.callback_query.answer("Not authorised")
            elif update.effective_message:
                await update.effective_message.reply_text(
                    f"👋 Hi! This bot is private.\nYour chat id is {chat.id}.\n"
                    "Ask the owner to approve it in the web app (Settings → Telegram)."
                )
            return
        return await func(update, context)

    return wrapper


async def reply(update: Update, text: str, html: bool = False, **kwargs) -> None:
    # Telegram limit is 4096 chars
    for i in range(0, len(text), 4000):
        await update.effective_message.reply_text(
            text[i:i + 4000],
            parse_mode=ParseMode.HTML if html else None,
            disable_web_page_preview=True,
            **kwargs,
        )


# ------------------------------------------------------------------ general

@authorized
async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from .bot_more import HELP_MORE

    await reply(update, HELP + "\n" + HELP_MORE, html=True)


async def cmd_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(f"This chat id is {update.effective_chat.id}")


# ------------------------------------------------------------------ growth

async def _measure(update: Update, context: ContextTypes.DEFAULT_TYPE, field: str, unit: str) -> None:
    args = context.args or []
    if not args:
        await reply(update, f"Usage: /{field} <value> [date]   e.g. /{field} {'4.2' if field == 'weight' else '55'}")
        return
    try:
        value = svc.parse_weight(args[0]) if field == "weight" else svc.parse_number(args[0])
        on = svc.parse_date(" ".join(args[1:])) if len(args) > 1 else svc.today()
    except ValueError as exc:
        await reply(update, f"❌ {exc}")
        return
    column = {"weight": "weight_kg", "height": "height_cm", "head": "head_cm"}[field]
    with SessionLocal() as s:
        svc.add_measurement(s, on, **{column: value})
        profile = svc.get_profile(s)
        age = f" (age {svc.age_str(profile.birth_date, on)})" if profile.birth_date else ""
    await reply(update, f"✅ {field.capitalize()} {value:g} {unit} saved for {on:%d/%m/%Y}{age}")


@authorized
async def cmd_weight(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _measure(update, context, "weight", "kg")


@authorized
async def cmd_height(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _measure(update, context, "height", "cm")


@authorized
async def cmd_head(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _measure(update, context, "head", "cm")


@authorized
async def cmd_growth(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as s:
        await reply(update, svc.growth_summary(s))


# ------------------------------------------------------------------ calendar

async def _add_event(update: Update, context: ContextTypes.DEFAULT_TYPE, kind: str) -> None:
    text = " ".join(context.args or [])
    usage = (
        "Usage: /event <date> [HH:MM] <title> [#medical|#bureaucratic]\n"
        "e.g. /event 12/12/2026 10:30 Pediatrician visit #medical"
        if kind == "appointment"
        else "Usage: /deadline <date> <title> [#medical|#bureaucratic]\n"
        "e.g. /deadline 31/12/2026 Register birth at the commune #bureaucratic"
    )
    category, text = svc.extract_category(text)
    try:
        when, title = svc.parse_when(text, default_time=time(9, 0))
    except ValueError as exc:
        await reply(update, f"❌ {exc}\n\n{usage}" if text else usage)
        return
    if not title:
        await reply(update, usage)
        return
    with SessionLocal() as s:
        ev = svc.add_event(s, title=title, starts_at=when, kind=kind, category=category)
        line = svc.event_line(ev)
        remind = svc.REMIND_OPTIONS.get(ev.remind_minutes_before, f"{ev.remind_minutes_before} min before")
    await reply(update, f"✅ Saved:\n{line}\n🔔 Reminder: {remind.lower()} (change it in the web app)")


@authorized
async def cmd_event(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _add_event(update, context, "appointment")


@authorized
async def cmd_deadline(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _add_event(update, context, "deadline")


@authorized
async def cmd_events(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as s:
        events = svc.open_events(s, limit=20)
        if not events:
            await reply(update, "No upcoming appointments or deadlines 🎉")
            return
        await reply(update, "🗓 Upcoming:\n" + "\n".join(svc.event_line(e) for e in events) + "\n\nMark done with /done <id>")


@authorized
async def cmd_today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as s:
        await reply(update, svc.digest_text(s) or "Nothing planned in the next 7 days 🎉")


@authorized
async def cmd_done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    if not args or not args[0].lstrip("#").isdigit():
        await reply(update, "Usage: /done <id>  (ids are shown by /events)")
        return
    with SessionLocal() as s:
        ev = s.get(Event, int(args[0].lstrip("#")))
        if not ev:
            await reply(update, "❌ No item with that id")
            return
        ev.done = True
        s.commit()
        await reply(update, f"✅ Done: {ev.title}")


# ------------------------------------------------------------------ vaccines

def vaccine_buttons(items) -> InlineKeyboardMarkup | None:
    """Buttons to mark doses of a visit as given today."""
    pending = [d for d in items if not d.given_on and not d.skipped]
    if not pending:
        return None
    rows = []
    if len(pending) > 1:
        rows.append([InlineKeyboardButton(f"✅ All {len(pending)} given today", callback_data=f"vxd:{pending[0].due_date.isoformat()}")])
    rows += [[InlineKeyboardButton(f"✅ #{d.id} {d.vaccine} given today", callback_data=f"vx:{d.id}")] for d in pending[:6]]
    return InlineKeyboardMarkup(rows)


@authorized
async def cmd_vaccines(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as s:
        text = vx.summary_text(s)
        nv = vx.next_visit(s)
        markup = vaccine_buttons(nv[1]) if nv and (nv[0] - svc.today()).days <= 30 else None
    await reply(update, text, reply_markup=markup)


@authorized
async def cmd_vaccinated(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    ids = [int(x) for x in (args[0] if args else "").replace("#", "").split(",") if x.strip().isdigit()]
    if not ids:
        await reply(update, "Usage: /vaccinated <id>[,<id>] [date]\nIds are shown by /vaccines")
        return
    try:
        on = svc.parse_date(" ".join(args[1:])) if len(args) > 1 else svc.today()
    except ValueError as exc:
        await reply(update, f"❌ {exc}")
        return
    with SessionLocal() as s:
        done = vx.mark_given(s, ids, on)
        if not done:
            await reply(update, "❌ No dose with that id (see /vaccines)")
            return
        lines = [f"✅ Given on {on:%d/%m/%Y}:"] + [f"• {d.name} — {d.dose_label}" for d in done]
        nv = vx.next_visit(s)
        if nv:
            lines.append(f"\nNext: {nv[0]:%d/%m/%Y} ({vx.days_text(nv[0])}) · {nv[1][0].age_label}")
    await reply(update, "\n".join(lines) + "\nAdd product/lot in the web app if you like.")


@authorized
async def on_vaccine_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    await q.answer()
    kind, value = q.data.split(":", 1)
    with SessionLocal() as s:
        if kind == "vxd":
            done = vx.mark_visit_given(s, svc.parse_date(value))
        else:
            done = vx.mark_given(s, [int(value)])
        text = (q.message.text or "") + "\n\n" + (
            "✅ Marked as given today:\n" + "\n".join(f"• {d.name} — {d.dose_label}" for d in done)
            if done else "Nothing left to mark."
        )
        nv = vx.next_visit(s)
        markup = vaccine_buttons([d for d in nv[1]]) if nv and kind == "vx" and nv[0] <= svc.today() + svc.timedelta(days=30) else None
    await q.edit_message_text(text[:4000], reply_markup=markup)


# ------------------------------------------------------------------ videos

@authorized
async def cmd_playlists(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as s:
        pls = svc.list_playlists(s)
        if not pls:
            await reply(update, "No playlists yet. Send me a video link to start one.")
            return
        lines = ["🎬 Playlists:"] + [f"• {p.name} ({len(p.videos)})" for p in pls]
        await reply(update, "\n".join(lines) + "\n\nShow one with /videos <name>")


@authorized
async def cmd_videos(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    name = " ".join(context.args or [])
    with SessionLocal() as s:
        pl = svc.find_playlist(s, name)
        if not pl:
            await reply(update, "Usage: /videos <playlist name>  (see /playlists)")
            return
        if not pl.videos:
            await reply(update, f"🎬 {pl.name} is empty")
            return
        lines = [f"🎬 {pl.name}"] + [
            f"{i}. {v.title}" + (f"\n   {v.url}" if v.title != v.url else "") for i, v in enumerate(pl.videos, 1)
        ]
        await reply(update, "\n".join(lines))


async def _add_video(playlist_name: str | None, playlist_id: int | None, url: str, title: str = "") -> str:
    if not title:
        title = await asyncio.to_thread(svc.fetch_title, url)
    with SessionLocal() as s:
        pl = s.get(Playlist, playlist_id) if playlist_id else svc.get_or_create_playlist(s, playlist_name or "Inbox")
        if not pl:
            return "❌ Playlist not found"
        v = svc.add_video(s, pl, url, title)
        return f"✅ Added to “{pl.name}”: {v.title}"


@authorized
async def cmd_addvideo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    parts = [p.strip() for p in " ".join(context.args or []).split("|")]
    if len(parts) < 2 or not svc.URL_RE.match(parts[1]):
        await reply(update, "Usage: /addvideo <playlist> | <url> [| title]")
        return
    title = parts[2] if len(parts) > 2 else ""
    await reply(update, await _add_video(parts[0], None, parts[1], title))


@authorized
async def on_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A plain message with a link: ask which playlist to add it to."""
    m = svc.URL_RE.search(update.effective_message.text or "")
    if not m:
        await reply(update, "Send /help to see what I can do.")
        return
    context.user_data["pending_url"] = m.group(0)
    with SessionLocal() as s:
        pls = svc.list_playlists(s)
    buttons = [[InlineKeyboardButton(p.name, callback_data=f"pl:{p.id}")] for p in pls[:20]]
    if not any(p.name.lower() == "inbox" for p in pls):
        buttons.append([InlineKeyboardButton("📥 Inbox (new)", callback_data="pl:inbox")])
    buttons.append([InlineKeyboardButton("✖ Cancel", callback_data="pl:cancel")])
    await update.effective_message.reply_text("Add this video to which playlist?", reply_markup=InlineKeyboardMarkup(buttons))


@authorized
async def on_playlist_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    await q.answer()
    choice = q.data.split(":", 1)[1]
    url = context.user_data.pop("pending_url", None)
    if choice == "cancel" or not url:
        await q.edit_message_text("Cancelled." if choice == "cancel" else "Link expired, please send it again.")
        return
    if choice == "inbox":
        msg = await _add_video("Inbox", None, url)
    else:
        msg = await _add_video(None, int(choice), url)
    await q.edit_message_text(msg)


# ------------------------------------------------------------------ knowledge

@authorized
async def cmd_kb(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = " ".join(context.args or []).strip()
    with SessionLocal() as s:
        if not query:
            repos = svc.list_repos(s)
            if not repos:
                await reply(update, "No knowledge repositories yet.\nAdd one with /note <repo> | <title> | <text>")
                return
            lines = ["📚 Repositories:"] + [f"• {r.name} ({len(r.articles)} articles)" for r in repos]
            await reply(update, "\n".join(lines) + "\n\nSearch with /kb <word>")
            return
        results = svc.search_articles(s, query, limit=10)
        if not results:
            await reply(update, f"Nothing found for “{query}”")
            return
        lines = [f"🔎 Results for “{query}”:"]
        for a in results:
            lines.append(f"#{a.id} [{a.repo.name}] {a.title}\n   {svc.snippet(a.content, query, 90)}")
        await reply(update, "\n".join(lines) + "\n\nRead with /article <id>")


@authorized
async def cmd_article(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    if not args or not args[0].lstrip("#").isdigit():
        await reply(update, "Usage: /article <id>  (ids are shown by /kb)")
        return
    with SessionLocal() as s:
        a = s.get(Article, int(args[0].lstrip("#")))
        if not a:
            await reply(update, "❌ Article not found")
            return
        text = f"📖 {a.title}\n[{a.repo.name}]" + (f"  🏷 {a.tags}" if a.tags else "") + f"\n\n{a.content}"
        if a.source_url:
            text += f"\n\n🔗 {a.source_url}"
        await reply(update, text)


@authorized
async def cmd_note(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    raw = update.effective_message.text.split(maxsplit=1)
    parts = [p.strip() for p in (raw[1] if len(raw) > 1 else "").split("|", 2)]
    if len(parts) < 2 or not parts[1]:
        await reply(update, "Usage: /note <repository> | <title> | <text>\ne.g. /note Feeding | Bottle temperature | 37°C, test on the wrist")
        return
    content = parts[2] if len(parts) > 2 else ""
    url = m.group(0) if (m := svc.URL_RE.search(content)) else ""
    with SessionLocal() as s:
        repo = svc.get_or_create_repo(s, parts[0])
        a = svc.add_article(s, repo, parts[1], content, source_url=url)
        await reply(update, f"✅ Saved #{a.id} in “{repo.name}”: {a.title}")


# ------------------------------------------------------------------ photos

def _store_photo(data: bytes, caption: str, unique_id: str) -> tuple[int, bool]:
    with SessionLocal() as s:
        photo, created = svc.save_photo(s, data, caption=caption, source="telegram", telegram_unique_id=unique_id)
        return photo.id, created


@authorized
async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    if msg.photo:
        item = msg.photo[-1]  # largest size
    elif msg.document and (msg.document.mime_type or "").startswith("image/"):
        item = msg.document
    else:
        return
    caption = (msg.caption or "").strip()
    from .bot_more import _expense_caption, save_tg_expense

    expense = _expense_caption(caption)
    if expense is not None:  # a photo of a bill
        name = getattr(item, "file_name", None) or f"receipt_{svc.now():%Y%m%d_%H%M%S}.jpg"
        await save_tg_expense(update, item, expense, name, getattr(item, "mime_type", None) or "image/jpeg")
        return
    if caption.lower().startswith("#doc"):  # a scan of a document, not a baby photo
        from .bot_more import save_tg_document

        name = getattr(item, "file_name", None) or f"scan_{svc.now():%Y%m%d_%H%M%S}.jpg"
        await msg.reply_text(await save_tg_document(update, item, caption[4:].strip(), name, getattr(item, "mime_type", None) or "image/jpeg"))
        return
    milestone = ""
    if caption.lower().startswith("#milestone"):
        milestone = caption[len("#milestone"):].strip() or "Milestone"
    tg_file = await item.get_file()
    data = bytes(await tg_file.download_as_bytearray())
    photo_id, created = await asyncio.to_thread(_store_photo, data, milestone or caption, item.file_unique_id)
    if milestone:
        from .extras import add_milestone

        with SessionLocal() as s:
            add_milestone(s, milestone, photo_id=photo_id)
        await msg.reply_text(f"🌟 Milestone saved: {milestone} (photo #{photo_id})")
        return
    await msg.reply_text(f"📸 Saved (#{photo_id})" if created else f"📸 Already saved (#{photo_id})")


@authorized
async def cmd_photos(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from sqlalchemy import select

    with SessionLocal() as s:
        count = svc.photo_count(s)
        last = s.scalar(select(Photo).order_by(Photo.uploaded_at.desc()).limit(1))
    link = f"\nGallery: {settings.public_url}/photos" if settings.public_url else ""
    if not last:
        await reply(update, "No photos yet. Send me a picture!")
        return
    await reply(update, f"🖼 {count} photos saved.{link}")
    path = settings.photo_dir / last.filename
    if path.is_file() and path.stat().st_size < 10_000_000:
        with path.open("rb") as fh:
            await update.effective_message.reply_photo(fh, caption=last.caption or f"Last photo ({last.uploaded_at:%d/%m/%Y})")


# ------------------------------------------------------------------ setup

async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.exception("Bot error", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text("⚠️ Something went wrong, please try again.")
        except Exception:
            pass


def build_application() -> Application:
    app = Application.builder().token(settings.telegram_token).build()
    app.add_handler(CommandHandler(["start", "help"], cmd_help))
    app.add_handler(CommandHandler("id", cmd_id))
    app.add_handler(CommandHandler("weight", cmd_weight))
    app.add_handler(CommandHandler("height", cmd_height))
    app.add_handler(CommandHandler("head", cmd_head))
    app.add_handler(CommandHandler("growth", cmd_growth))
    app.add_handler(CommandHandler("event", cmd_event))
    app.add_handler(CommandHandler("deadline", cmd_deadline))
    app.add_handler(CommandHandler("events", cmd_events))
    app.add_handler(CommandHandler("today", cmd_today))
    app.add_handler(CommandHandler("done", cmd_done))
    app.add_handler(CommandHandler(["vaccines", "vaccini"], cmd_vaccines))
    app.add_handler(CommandHandler("vaccinated", cmd_vaccinated))
    app.add_handler(CommandHandler("playlists", cmd_playlists))
    app.add_handler(CommandHandler("videos", cmd_videos))
    app.add_handler(CommandHandler("addvideo", cmd_addvideo))
    app.add_handler(CommandHandler("kb", cmd_kb))
    app.add_handler(CommandHandler("article", cmd_article))
    app.add_handler(CommandHandler("note", cmd_note))
    app.add_handler(CommandHandler("photos", cmd_photos))
    from .bot_more import register

    register(app)  # care, meds, health, milestones, documents, stock
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, on_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_link))
    app.add_handler(CallbackQueryHandler(on_playlist_choice, pattern=r"^pl:"))
    app.add_handler(CallbackQueryHandler(on_vaccine_button, pattern=r"^vxd?:"))
    app.add_error_handler(on_error)
    return app
