"""Telegram commands: care log, medicines, health diary, milestones, documents, stock."""

from __future__ import annotations

import asyncio
import re
from datetime import timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup, ReplyKeyboardRemove, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

from . import care, diary, extras, meds
from . import services as svc
from .bot import authorized, reply
from .config import settings
from .db import SessionLocal
from .models import Document, Medicine, Photo

HELP_MORE = """
<b>Care</b>  (add a time: <code>@14:30</code> or <code>-20m</code>)
/feed — buttons · /breast left [min] · /bottle 90 [f|m] · /stop
/diaper wet|dirty|both · /sleep · /wake · /pump 120
/sleep @13:10 @14:40 — log a past sleep
/last — status · /day — today's summary · /menu — one-tap buttons
/stats [7|14|30] — sleep, feeds and diapers per day, with averages

<b>Daily diary</b>
/diary — today's diary (notes + everything logged) · /diary yesterday · /diary 03/12
/diary 😊 <i>First walk in the park</i> — add a note (start with 😊 😌 😐 😢 😴 🤒 for the mood)

<b>Health</b>
/temp 38.2 [notes] · /symptom cough, runny nose · /health
/meds — medicines · /give <i>name</i> [mg]

<b>Milestones &amp; documents</b>
/milestone <i>First smile</i> (reply to a photo to attach it) or caption a photo <code>#milestone First smile</code>
Send a PDF/file, or a photo with caption <code>#doc Insurance card</code> · /docs · /doc 3

<b>Stock</b>
/stock · /stock diapers +50 · /stock wipes 2"""

MENU = ReplyKeyboardMarkup(
    [[KeyboardButton("🍼 Feed"), KeyboardButton("🧷 Diaper"), KeyboardButton("😴 Sleep")],
     [KeyboardButton("👶 Status"), KeyboardButton("📊 Today"), KeyboardButton("📔 Diary")]],
    resize_keyboard=True, is_persistent=True,
)
MENU_TEXTS = {"🍼 Feed", "🧷 Diaper", "😴 Sleep", "👶 Status", "📊 Today", "📔 Diary"}
DATE_ARG_RE = re.compile(r"^\d{1,2}[/.]\d{1,2}(?:[/.]\d{2,4})?$")


def _src() -> str:
    return "telegram"


def feed_keyboard() -> InlineKeyboardMarkup:
    with SessionLocal() as s:
        st = care.status(s)
    rows = []
    if st["feeding"]:
        other = "right" if st["feeding"].detail == "breast_left" else "left"
        rows.append([InlineKeyboardButton("⏹ Stop feeding", callback_data="cf:stop"),
                     InlineKeyboardButton(f"🔄 Switch to {other}", callback_data=f"cf:{other}")])
    else:
        nxt = st["next_side"]
        rows.append([InlineKeyboardButton(("➡️ " if nxt == "left" else "") + "🤱 Left", callback_data="cf:left"),
                     InlineKeyboardButton(("➡️ " if nxt == "right" else "") + "🤱 Right", callback_data="cf:right")])
    rows.append([InlineKeyboardButton(f"🍼 {ml}", callback_data=f"cb:{ml}:f") for ml in (60, 90, 120, 150)])
    rows.append([InlineKeyboardButton(f"🍼 {ml} breast milk", callback_data=f"cb:{ml}:m") for ml in (60, 90, 120)])
    return InlineKeyboardMarkup(rows)


DIAPER_KB = InlineKeyboardMarkup([[InlineKeyboardButton("💧 Wet", callback_data="cd:wet"),
                                   InlineKeyboardButton("💩 Dirty", callback_data="cd:dirty"),
                                   InlineKeyboardButton("💧💩 Both", callback_data="cd:both")]])


# ------------------------------------------------------------------ care

@authorized
async def cmd_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text("Buttons are ready below 👇  (/hide to remove them)", reply_markup=MENU)


@authorized
async def cmd_hide(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text("Buttons hidden. /menu brings them back.", reply_markup=ReplyKeyboardRemove())


@authorized
async def cmd_feed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as s:
        text = care.status_text(s)
    await update.effective_message.reply_text(text + "\n\nLog a feed:", reply_markup=feed_keyboard())


@authorized
async def cmd_breast(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    when, args = care.split_when(context.args or [])
    side = {"l": "left", "left": "left", "sx": "left", "sinistro": "left", "r": "right", "right": "right",
            "dx": "right", "destro": "right"}.get((args[0] if args else "").lower())
    if not side:
        await reply(update, "Usage: /breast left|right [minutes] [@14:30]")
        return
    with SessionLocal() as s:
        if len(args) > 1 and args[1].isdigit():
            care.log_breast(s, side, int(args[1]), when, _src())
            await reply(update, f"✅ Breast {side}, {args[1]} min logged.")
        else:
            ev = care.start_breast(s, side, when, _src())
            await reply(update, f"🤱 Breast {side} started at {ev.start_at:%H:%M}. /stop when done.")


@authorized
async def cmd_bottle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    when, args = care.split_when(context.args or [])
    if not args or not args[0].isdigit():
        await reply(update, "Usage: /bottle 90 [f = formula | m = breast milk] [@14:30]")
        return
    milk = "breastmilk" if len(args) > 1 and args[1].lower() in ("m", "e", "breastmilk", "expressed", "materno") else "formula"
    with SessionLocal() as s:
        ev = care.log_bottle(s, int(args[0]), milk, when, source=_src())
    await reply(update, f"✅ {care.describe(ev)}")


@authorized
async def cmd_stop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    when, _ = care.split_when(context.args or [])
    with SessionLocal() as s:
        ev = care.stop_running(s, "feed", when)
        if ev:
            await reply(update, f"✅ {care.describe(ev)}")
            return
        ev = care.stop_running(s, "sleep", when)
    await reply(update, f"✅ {care.describe(ev)}" if ev else "Nothing is running.")


@authorized
async def cmd_diaper(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    when, args = care.split_when(context.args or [])
    if not args:
        await update.effective_message.reply_text("Which diaper?", reply_markup=DIAPER_KB)
        return
    with SessionLocal() as s:
        ev = care.log_diaper(s, args[0].lower(), when, source=_src())
    await reply(update, f"✅ {care.describe(ev)}")


@authorized
async def cmd_sleep(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    times = [t for t in (care.parse_when_token(a) for a in args if a[:1] in "@-") if t]
    with SessionLocal() as s:
        if len(times) >= 2:  # /sleep @13:10 @14:40 -> finished sleep
            start, end = times[0], times[1]
            if start > end and start - end < timedelta(hours=12) and start.date() == end.date():
                start, end = end, start  # times given in the wrong order
            elif start.date() > end.date():
                start -= timedelta(days=1)  # @22:00 @06:00: 22:00 was the evening before
            try:
                ev = care.log_sleep(s, start, end, source=_src())
            except ValueError as exc:
                await reply(update, f"❌ {exc}")
                return
            await reply(update, f"✅ {care.describe(ev)}")
            return
        ev = care.start_sleep(s, times[0] if times else None, _src())
    await reply(update, f"😴 Sleep started at {ev.start_at:%H:%M}. /wake when the baby wakes up.\n"
                        "Already over? /sleep @13:10 @14:40 logs it in one go.")


@authorized
async def cmd_wake(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    when, _ = care.split_when(context.args or [])
    with SessionLocal() as s:
        ev = care.stop_running(s, "sleep", when)
    await reply(update, f"👀 {care.describe(ev)}" if ev else "No sleep is running. Log one with /sleep @13:00 then /wake.")


@authorized
async def cmd_pump(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    when, args = care.split_when(context.args or [])
    if not args or not args[0].isdigit():
        await reply(update, "Usage: /pump 120 [@14:30]")
        return
    with SessionLocal() as s:
        care.log_pump(s, int(args[0]), when, _src())
    await reply(update, f"✅ Pumped {args[0]} ml")


@authorized
async def cmd_last(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as s:
        await reply(update, care.status_text(s))


@authorized
async def cmd_day(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    offset = 1 if (context.args and context.args[0].lower() in ("yesterday", "ieri")) else 0
    with SessionLocal() as s:
        await reply(update, care.day_text(s, offset))


@authorized
async def cmd_yesterday(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as s:
        await reply(update, care.day_text(s, 1))


@authorized
async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    days = int(context.args[0]) if context.args and context.args[0].isdigit() else 7
    days = min(max(days, 1), 31)
    with SessionLocal() as s:
        await reply(update, care.stats_text(s, days))


@authorized
async def cmd_diary(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    parts = (update.effective_message.text or "").split(maxsplit=1)
    text = parts[1].strip() if len(parts) > 1 else ""
    day = svc.today()
    if text.lower() in ("yesterday", "ieri"):
        day, text = day - timedelta(days=1), ""
    elif text.lower() in ("today", "oggi"):
        text = ""
    elif DATE_ARG_RE.match(text):
        try:
            day, text = svc.parse_date(text), ""
        except ValueError:
            pass
    with SessionLocal() as s:
        if text:
            try:
                e = diary.add_entry(s, text, source=_src())
            except ValueError as exc:
                await reply(update, f"❌ {exc}")
                return
            await reply(update, f"📔 Saved in today's diary at {e.at:%H:%M}{(' ' + e.mood) if e.mood else ''}. /diary shows the whole day.")
            return
        await reply(update, diary.diary_text(s, day))


@authorized
async def on_menu_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.effective_message.text
    if text == "🍼 Feed":
        await cmd_feed.__wrapped__(update, context)
    elif text == "🧷 Diaper":
        await update.effective_message.reply_text("Which diaper?", reply_markup=DIAPER_KB)
    elif text == "😴 Sleep":
        with SessionLocal() as s:
            if care.running(s, "sleep"):
                ev = care.stop_running(s, "sleep")
                msg = f"👀 {care.describe(ev)}"
            else:
                ev = care.start_sleep(s, source=_src())
                msg = f"😴 Sleep started at {ev.start_at:%H:%M}. Tap 😴 again when the baby wakes up."
        await reply(update, msg)
    elif text == "👶 Status":
        with SessionLocal() as s:
            await reply(update, care.status_text(s))
    elif text == "📊 Today":
        with SessionLocal() as s:
            await reply(update, care.day_text(s))
    elif text == "📔 Diary":
        with SessionLocal() as s:
            await reply(update, diary.diary_text(s, svc.today()))


@authorized
async def on_care_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    await q.answer()
    kind, *rest = q.data.split(":")
    with SessionLocal() as s:
        if kind == "cf":
            if rest[0] == "stop":
                ev = care.stop_running(s, "feed")
                msg = f"✅ {care.describe(ev)}" if ev else "Nothing running."
            else:
                ev = care.start_breast(s, rest[0], source=_src())
                msg = f"🤱 Breast {rest[0]} started at {ev.start_at:%H:%M}."
        elif kind == "cb":
            ev = care.log_bottle(s, int(rest[0]), "breastmilk" if rest[1] == "m" else "formula", source=_src())
            msg = f"✅ {care.describe(ev)}"
        elif kind == "cd":
            ev = care.log_diaper(s, rest[0], source=_src())
            msg = f"✅ {care.describe(ev)}"
        else:
            msg = "?"
    markup = feed_keyboard() if kind == "cf" and not msg.startswith("✅") else None
    await q.edit_message_text(msg, reply_markup=markup)


# ------------------------------------------------------------------ medicines

@authorized
async def cmd_meds(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as s:
        items = meds.active(s)
        if not items:
            await reply(update, "💊 No medicines yet. Add them in the web app (Meds).")
            return
        text = "\n".join(meds.status_line(s, m) for m in items) + "\n\nLog a dose: /give <name> [mg]"
    await reply(update, text)


async def _give(update_or_query, med_id: int, mg: float | None, force: bool) -> tuple[str, InlineKeyboardMarkup | None]:
    with SessionLocal() as s:
        med = s.get(Medicine, med_id)
        if not med:
            return "❌ Medicine not found", None
        if mg is None:
            sug = meds.suggestion(s, med)
            mg = sug.get("mg") if sug else None
        warnings = meds.check(s, med, svc.now(), mg)
        if warnings and not force:
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("⚠️ Log anyway", callback_data=f"mdf:{med.id}:{'' if mg is None else mg}"),
                                        InlineKeyboardButton("Cancel", callback_data="mdx")]])
            return "⚠️ Check before giving " + med.name + ":\n• " + "\n• ".join(warnings), kb
        d = meds.give(s, med, amount_mg=mg)
        nxt = meds.next_allowed(s, med)
        return f"✅ {med.name}: {d.amount_text} at {d.given_at:%H:%M}" + (f"\n⏳ Next allowed at {nxt:%H:%M}" if nxt else ""), None


@authorized
async def cmd_give(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    mg = None
    if args and args[-1].replace(",", ".").replace(".", "", 1).isdigit():
        mg = float(args[-1].replace(",", "."))
        args = args[:-1]
    with SessionLocal() as s:
        med = meds.find(s, " ".join(args)) if args else None
        names = ", ".join(m.name for m in meds.active(s))
    if not med:
        await reply(update, f"Usage: /give <name> [mg]\nMedicines: {names or 'none yet'}")
        return
    text, kb = await _give(update, med.id, mg, force=False)
    await reply(update, text, reply_markup=kb)


@authorized
async def on_med_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    await q.answer()
    parts = q.data.split(":")
    if parts[0] == "mdx":
        await q.edit_message_text("Not logged.")
        return
    mg = float(parts[2]) if len(parts) > 2 and parts[2] else None
    text, kb = await _give(q, int(parts[1]), mg, force=parts[0] == "mdf")
    await q.edit_message_text(text, reply_markup=kb)


# ------------------------------------------------------------------ health

@authorized
async def cmd_temp(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    try:
        t = svc.parse_number(args[0]) if args else None
    except ValueError:
        t = None
    if t is None:
        await reply(update, "Usage: /temp 38.2 [notes]")
        return
    try:
        with SessionLocal() as s:
            e = extras.add_health(s, temperature=t, notes=" ".join(args[1:]))
            line = extras.health_line(e)
            profile = svc.get_profile(s)
    except ValueError as exc:
        await reply(update, f"❌ {exc}")
        return
    msg = f"✅ {line}"
    if t >= extras.FEVER_C:
        young = profile.birth_date and (svc.today() - profile.birth_date).days < 91
        msg += "\n🔥 Fever." + (" Under 3 months: call the pediatrician or emergency service now." if young else "")
    await reply(update, msg)


@authorized
async def cmd_symptom(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = " ".join(context.args or []).strip()
    if not text:
        await reply(update, "Usage: /symptom cough, runny nose")
        return
    with SessionLocal() as s:
        e = extras.add_health(s, symptoms=text)
        await reply(update, f"✅ {extras.health_line(e)}")


@authorized
async def cmd_health(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    with SessionLocal() as s:
        entries = extras.health_entries(s)[:10]
        if not entries:
            await reply(update, "🌡 No measurements yet. /temp 37.5 or /symptom cough")
            return
        link = f"\n\nPrintable summary: {settings.public_url}/health/summary" if settings.public_url else ""
        await reply(update, "🌡 Measurements (latest):\n" + "\n".join(extras.health_line(e) for e in entries) + link)


# ------------------------------------------------------------------ milestones

async def _photo_from_reply(update: Update) -> int | None:
    msg = update.effective_message.reply_to_message
    if not msg or not msg.photo:
        return None
    uid = msg.photo[-1].file_unique_id
    from sqlalchemy import select

    with SessionLocal() as s:
        photo = s.scalar(select(Photo).where(Photo.telegram_unique_id == uid))
        if photo:
            return photo.id
    tg_file = await msg.photo[-1].get_file()
    data = bytes(await tg_file.download_as_bytearray())

    def _save():
        with SessionLocal() as s:
            return svc.save_photo(s, data, caption=msg.caption or "", source="telegram", telegram_unique_id=uid)[0].id

    return await asyncio.to_thread(_save)


@authorized
async def cmd_milestone(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    title = " ".join(context.args or []).strip()
    if not title:
        with SessionLocal() as s:
            items = extras.milestones(s)[:10]
        lines = ["🌟 Milestones:"] + [f"• {m.achieved_on:%d/%m/%Y} {m.title}" for m in items] if items else ["🌟 No milestones yet."]
        await reply(update, "\n".join(lines) + "\n\nAdd: /milestone First smile (reply to a photo to attach it)")
        return
    photo_id = await _photo_from_reply(update)
    with SessionLocal() as s:
        m = extras.add_milestone(s, title, photo_id=photo_id)
    await reply(update, f"🌟 Saved: {m.title} ({m.achieved_on:%d/%m/%Y})" + (" with photo 📸" if photo_id else ""))


# ------------------------------------------------------------------ documents

async def save_tg_document(update: Update, item, title: str, filename: str, mime: str) -> str:
    tg_file = await item.get_file()
    data = bytes(await tg_file.download_as_bytearray())

    def _save():
        with SessionLocal() as s:
            doc, created = extras.save_document(s, data, filename, title, "", mime, "telegram", item.file_unique_id)
            return doc.id, doc.title, extras.DOC_CATEGORIES.get(doc.category, doc.category), created

    did, dtitle, cat, created = await asyncio.to_thread(_save)
    return (f"📁 Document saved (#{did}): {dtitle} · {cat}" if created else f"📁 Already saved (#{did})") + \
        "\nChange title or category in the web app (Docs)."


def _expense_caption(caption: str) -> str | None:
    """'/expense 45 pharmacy' (or #expense, #spesa, #gasto) as a caption → '45 pharmacy'."""
    m = re.match(r"^[/#](expense|spesa|gasto)(@\w+)?\b\s*(.*)$", caption or "", re.I | re.S)
    return m.group(3).strip() if m else None


@authorized
async def on_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Non-image files are stored as documents."""
    d = update.effective_message.document
    if not d:
        return
    if d.file_size and d.file_size > 20_000_000:
        await reply(update, "❌ Telegram bots can only download files up to 20 MB. Upload it in the web app instead.")
        return
    caption = (update.effective_message.caption or "").strip()
    expense = _expense_caption(caption)
    if expense is not None:
        await save_tg_expense(update, d, expense, d.file_name or "receipt", d.mime_type or "")
        return
    title = caption.removeprefix("#doc").strip()
    await reply(update, await save_tg_document(update, d, title, d.file_name or "document", d.mime_type or ""))


@authorized
async def cmd_docs(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from sqlalchemy import select

    with SessionLocal() as s:
        docs = list(s.scalars(select(Document).order_by(Document.category, Document.title)))
    if not docs:
        await reply(update, "📁 No documents yet. Send me a PDF or a photo with caption #doc <title>.")
        return
    lines = ["📁 Documents:"]
    for cat, label in extras.DOC_CATEGORIES.items():
        items = [d for d in docs if d.category == cat]
        if items:
            lines.append(f"\n{label}")
            lines += [f"#{d.id} {d.title}" for d in items]
    await reply(update, "\n".join(lines) + "\n\nGet one: /doc <id>")


@authorized
async def cmd_doc(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    if not args or not args[0].lstrip("#").isdigit():
        await reply(update, "Usage: /doc <id>  (see /docs)")
        return
    with SessionLocal() as s:
        d = s.get(Document, int(args[0].lstrip("#")))
    if not d or not (settings.doc_dir / d.filename).is_file():
        await reply(update, "❌ Document not found")
        return
    with (settings.doc_dir / d.filename).open("rb") as fh:
        await update.effective_message.reply_document(fh, filename=d.original_name, caption=d.title)


# ------------------------------------------------------------------ stock

@authorized
async def cmd_stock(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args or []
    with SessionLocal() as s:
        if len(args) >= 2:
            item = extras.find_stock(s, " ".join(args[:-1]))
            if not item:
                await reply(update, f"❌ No item called “{' '.join(args[:-1])}”\n\n{extras.stock_text(s)}")
                return
            try:
                extras.adjust_stock(s, item, args[-1])
            except ValueError:
                await reply(update, "Usage: /stock <item> +50 | -1 | 20")
                return
            await reply(update, f"✅ {item.name}: {extras.qty(item.quantity)} {item.unit}" + (" ⚠️ low" if extras.is_low(item) else ""))
            return
        await reply(update, extras.stock_text(s))


# ------------------------------------------------------------------ finance

EXPENSE_USAGE = ("Usage: /expense <amount> [category] <description> [#insurance]\n"
                 "e.g. /expense 45.50 pharmacy paracetamol\n/expense 120 doctors check-up #insurance\n"
                 "/expense yesterday 18.90 diapers\nA photo of the bill with that caption also saves the receipt.")


def _expense_buttons(e) -> InlineKeyboardMarkup:
    from . import finance as fin

    ins = fin.insurance_state(e)
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("🏥 Not for the insurance" if ins else "🏥 For the insurance", callback_data=f"fx:i:{e.id}"),
        InlineKeyboardButton("↩ Undo", callback_data=f"fx:d:{e.id}"),
    ]])


def _expense_saved(s, e) -> str:
    from . import finance as fin

    cur = fin.currency(s)
    txt = "💶 Saved: " + fin.expense_line(e, cur)
    if fin.insurance_state(e) == "todo":
        txt += "\n📤 To submit to the insurance"
    month = fin.query(s, start=svc.today().replace(day=1), end=svc.today())
    return txt + f"\n\nThis month: {fin.money(sum(x.amount for x in month), cur)}"


def _add_expense(text: str, source: str = "telegram"):
    from . import finance as fin

    with SessionLocal() as s:
        e = fin.save_expense(s, None, source=source, **fin.parse_telegram(s, text))
        return e.id


@authorized
async def cmd_expense(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from . import finance as fin

    text = " ".join(context.args or [])
    if not text:
        with SessionLocal() as s:
            cats = ", ".join(f"{c.icon} {c.name}" for c in fin.categories(s))
        await reply(update, EXPENSE_USAGE + "\n\nCategories: " + cats)
        return
    try:
        eid = await asyncio.to_thread(_add_expense, text)
    except ValueError as exc:
        await reply(update, ("❌ " + str(exc) + "\n\n" if str(exc) != "usage" else "") + EXPENSE_USAGE)
        return
    with SessionLocal() as s:
        from .models import Expense

        e = s.get(Expense, eid)
        await reply(update, _expense_saved(s, e), reply_markup=_expense_buttons(e))


async def save_tg_expense(update: Update, item, text: str, filename: str, mime: str) -> None:
    """A photo or PDF of a bill sent with the caption /expense …: the expense with its receipt."""
    from . import finance as fin
    from .models import Expense

    try:
        eid = await asyncio.to_thread(_add_expense, text)
    except ValueError as exc:
        await reply(update, ("❌ " + str(exc) + "\n\n" if str(exc) != "usage" else "") + EXPENSE_USAGE)
        return
    tg_file = await item.get_file()
    data = bytes(await tg_file.download_as_bytearray())
    with SessionLocal() as s:
        e = s.get(Expense, eid)
        fin.save_receipt(s, e, data, filename, mime)
        await reply(update, _expense_saved(s, e) + "\n📎 Receipt saved", reply_markup=_expense_buttons(e))


@authorized
async def cmd_expenses(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from . import finance as fin

    with SessionLocal() as s:
        cur = fin.currency(s)
        items = fin.query(s)[:10]
        month = fin.query(s, start=svc.today().replace(day=1), end=svc.today())
        todo = fin.query(s, insurance="todo")
        if not items:
            await reply(update, "💶 No expenses yet.\n\n" + EXPENSE_USAGE)
            return
        lines = ["💶 Last expenses:"] + [fin.expense_line(e, cur) for e in items]
        lines.append(f"\nThis month: {fin.money(sum(e.amount for e in month), cur)} ({len(month)})")
        if todo:
            lines.append(f"📤 To submit to the insurance: {len(todo)} ({fin.money(sum(e.amount for e in todo), cur)}) → /submitted")
        lines.append("Report: /finance [month|lastmonth|year|lastyear|all]")
        await reply(update, "\n".join(lines))


FINANCE_PERIODS = {"month": "month", "mese": "month", "mes": "month", "lastmonth": "last_month", "last": "last_month",
                   "year": "year", "anno": "year", "año": "year", "ano": "year", "lastyear": "last_year", "all": "all",
                   "tutto": "all", "todo": "all"}


@authorized
async def cmd_finance(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from . import finance as fin

    period = FINANCE_PERIODS.get(((context.args or ["month"])[0]).lower(), "month")
    with SessionLocal() as s:
        text = fin.report_text(s, period)
    link = f"\n\nFull report: {settings.public_url}/finance/report" if settings.public_url else ""
    await reply(update, text + link)


@authorized
async def cmd_submitted(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from . import finance as fin

    ids = [int(a.lstrip("#")) for a in (context.args or []) if a.lstrip("#").isdigit()]
    with SessionLocal() as s:
        cur = fin.currency(s)
        if ids:
            n = fin.mark_submitted(s, ids)
            await reply(update, f"✅ {n} marked as submitted to the insurance today.")
            return
        todo = fin.query(s, insurance="todo")
        if not todo:
            await reply(update, "✅ Nothing to submit to the insurance.")
            return
        lines = ["📤 To submit to the insurance:"] + [fin.expense_line(e, cur) for e in todo]
        lines.append(f"\nTotal {fin.money(sum(e.amount for e in todo), cur)}\nWhen sent: /submitted <id> <id>… or /submitted all")
        if (context.args or [""])[0].lower() in ("all", "tutti", "todos"):
            n = fin.mark_submitted(s, [e.id for e in todo])
            await reply(update, f"✅ {n} marked as submitted to the insurance today.")
            return
        await reply(update, "\n".join(lines))


@authorized
async def on_expense_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from . import finance as fin
    from .models import Expense

    q = update.callback_query
    await q.answer()
    _, action, eid = q.data.split(":")
    with SessionLocal() as s:
        e = s.get(Expense, int(eid))
        if e is None:
            await q.edit_message_text("This expense no longer exists.")
            return
        if action == "d":
            line = fin.expense_line(e, fin.currency(s))
            fin.delete_expense(s, e)
            await q.edit_message_text("🗑 Removed: " + line)
            return
        fin.set_insurance(e, "" if fin.insurance_state(e) else "todo")
        s.commit()
        await q.edit_message_text(_expense_saved(s, e), reply_markup=_expense_buttons(e))


# ------------------------------------------------------------------ doctors

@authorized
async def cmd_doctors(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from . import doctors

    with SessionLocal() as s:
        await reply(update, doctors.text_summary(s, " ".join(context.args or [])))


# ------------------------------------------------------------------ registration

def register(app: Application) -> None:
    """Called by bot.build_application before the catch-all text/photo handlers."""
    cmds = {
        ("menu",): cmd_menu, ("hide",): cmd_hide, ("feed", "poppata"): cmd_feed, ("breast", "seno"): cmd_breast,
        ("bottle", "biberon"): cmd_bottle, ("stop",): cmd_stop, ("diaper", "pannolino"): cmd_diaper,
        ("sleep", "nanna"): cmd_sleep, ("wake", "sveglia"): cmd_wake, ("pump", "tiralatte"): cmd_pump,
        ("last", "ultimo"): cmd_last, ("day",): cmd_day, ("yesterday", "ieri"): cmd_yesterday,
        ("stats", "statistiche"): cmd_stats, ("diary", "diario"): cmd_diary,
        ("meds",): cmd_meds, ("give",): cmd_give, ("temp", "febbre"): cmd_temp, ("symptom",): cmd_symptom,
        ("health",): cmd_health, ("milestone",): cmd_milestone, ("docs",): cmd_docs, ("doc",): cmd_doc,
        ("stock",): cmd_stock, ("doctors", "medici", "medicos"): cmd_doctors,
        ("expense", "spesa", "gasto"): cmd_expense, ("expenses", "spese", "gastos"): cmd_expenses,
        ("finance", "finanze", "finanzas"): cmd_finance, ("submitted", "inviate", "enviados"): cmd_submitted,
    }
    for names, fn in cmds.items():
        app.add_handler(CommandHandler(list(names), fn))
    app.add_handler(MessageHandler(filters.TEXT & filters.Regex("^(" + "|".join(re.escape(t) for t in MENU_TEXTS) + ")$"), on_menu_text))
    app.add_handler(MessageHandler(filters.Document.ALL & ~filters.Document.IMAGE, on_document))
    app.add_handler(CallbackQueryHandler(on_care_button, pattern=r"^c[fbd]:"))
    app.add_handler(CallbackQueryHandler(on_med_button, pattern=r"^md[fx]?(:|$)"))
    app.add_handler(CallbackQueryHandler(on_todo_button, pattern=r"^td:\d+$"))
    app.add_handler(CallbackQueryHandler(on_expense_button, pattern=r"^fx:[id]:\d+$"))


@authorized
async def on_todo_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from .models import TodoTask

    q = update.callback_query
    await q.answer()
    with SessionLocal() as s:
        task = s.get(TodoTask, int(q.data.split(":")[1]))
        if task is None:
            await q.edit_message_text("This task no longer exists.")
            return
        if not task.done:
            task.done, task.done_at = True, svc.now()
            s.commit()
        await q.edit_message_text(f"✅ Done: {task.title}")


COMMANDS_MORE = [
    ("menu", "One-tap care buttons"), ("feed", "Log a feed"), ("diaper", "Log a diaper"), ("sleep", "Baby fell asleep"),
    ("wake", "Baby woke up"), ("last", "Last feed, diaper, sleep"), ("day", "Today's care summary"),
    ("diary", "Daily diary, or add a note"), ("stats", "Sleep, feeds, diapers per day"),
    ("temp", "Record a temperature"), ("symptom", "Record symptoms"), ("health", "Measurements: temperature, symptoms"),
    ("meds", "Medicines"), ("give", "Log a medicine dose"), ("milestone", "Record a milestone"),
    ("docs", "List documents"), ("stock", "Stock levels"), ("doctors", "Doctors: contacts and next visits"),
    ("expense", "Add an expense"), ("expenses", "Last expenses"), ("finance", "Expense report"),
    ("submitted", "Bills sent to the insurance"),
]
