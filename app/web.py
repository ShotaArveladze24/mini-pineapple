"""Web interface routes (server-rendered HTML)."""

from __future__ import annotations

import asyncio
import secrets
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import services as svc
from . import cal_export, care, diary, extras, i18n, todo
from . import vaccines as vx
from .config import settings
from .i18n import t
from .db import SessionLocal
from .models import (
    Article, CareEvent, Document, Event, KnowledgeRepo, Measurement, Photo, Playlist, TelegramChat, VaccineDose, Video,
)

router = APIRouter()
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.add_extension(i18n.AutoTranslate)
# ?v=… on the stylesheet so browsers fetch the new one after an update
CSS_VERSION = int(max(f.stat().st_mtime for f in (Path(__file__).parent / "static").iterdir() if f.is_file()))
templates.env.globals.update(
    css_version=CSS_VERSION, _=i18n.tm, _n=i18n.tmn, _t=i18n.tm, _js=i18n.js, lang=i18n.get_lang, LANGUAGES=i18n.LANGUAGES,
    CATEGORIES=svc.CATEGORIES, KINDS=svc.KINDS, REMIND_OPTIONS=svc.REMIND_OPTIONS, TODO_NO_REMINDER=todo.NO_REMINDER,
    google_url=cal_export.google_url, whatsapp_url=cal_export.whatsapp_url,
    embed_url=svc.embed_url, humanize=svc.humanize_delta, age_str=svc.age_str,
    login_enabled=bool(settings.app_password) or bool(settings.hub_secret), hub_mode=bool(settings.hub_secret),
    vx_status=vx.status, vx_labels=vx.STATUS_LABELS, vx_categories=vx.CATEGORY_LABELS, vx_days=vx.days_text,
)
templates.env.filters["d"] = lambda v: v.strftime("%d/%m/%Y") if v else ""
templates.env.filters["dt"] = lambda v: i18n.fmt(v, "%a %d/%m/%Y %H:%M")
templates.env.filters["fmt"] = i18n.fmt  # strftime with translated day/month names: {{ day|fmt('%A %d/%m') }}
templates.env.filters["tr"] = i18n.tm  # translate stored English text (vaccine names, labels…)
templates.env.filters["dtlocal"] = lambda v: v.strftime("%Y-%m-%dT%H:%M") if v else ""
templates.env.filters["num"] = lambda v: f"{v:g}" if v is not None else ""


def get_db():
    with SessionLocal() as s:
        yield s


DB = Annotated[Session, Depends(get_db)]


def render(request: Request, name: str, **ctx):
    ctx.setdefault("active", name.split(".")[0])
    return templates.TemplateResponse(request, name, ctx)


def go(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def get_or_404(s: Session, model, obj_id):
    obj = s.get(model, obj_id)
    if obj is None:
        raise HTTPException(404)
    return obj


# ---------------------------------------------------------------- auth

@router.get("/login")
def login_page(request: Request):
    if settings.hub_secret:
        return go("/hub/login")
    return render(request, "login.html", error="")


_failed_logins: dict[str, list[float]] = {}
MAX_FAILURES, WINDOW_SECONDS = 5, 15 * 60


@router.post("/login")
async def login(request: Request, password: Annotated[str, Form()] = ""):
    import time

    if settings.hub_secret:
        return go("/hub/login")

    ip = request.client.host if request.client else "?"
    recent = [t for t in _failed_logins.get(ip, []) if time.time() - t < WINDOW_SECONDS]
    if len(recent) >= MAX_FAILURES:
        return render(request, "login.html", error=i18n.t("Too many attempts. Try again in 15 minutes."))
    if settings.app_password and secrets.compare_digest(password.encode(), settings.app_password.encode()):
        _failed_logins.pop(ip, None)
        request.session.clear()
        request.session["auth"] = True
        return go("/")
    _failed_logins[ip] = recent + [time.time()]
    await asyncio.sleep(1)  # slow down guessing
    return render(request, "login.html", error=i18n.t("Wrong password"))


@router.get("/logout")
def logout(request: Request):
    request.session.clear()
    return go("/hub/logout" if settings.hub_secret else "/login")


@router.get("/healthz")
def healthz():
    return {"ok": True}


# ---------------------------------------------------------------- dashboard

@router.get("/")
def dashboard(request: Request, s: DB):
    profile = svc.get_profile(s)
    latest = svc.list_measurements(s)[:1]
    last_weight = s.scalar(select(Measurement).where(Measurement.weight_kg.is_not(None)).order_by(Measurement.measured_on.desc()).limit(1))
    last_height = s.scalar(select(Measurement).where(Measurement.height_cm.is_not(None)).order_by(Measurement.measured_on.desc()).limit(1))
    photos = list(s.scalars(select(Photo).order_by(Photo.uploaded_at.desc()).limit(8)))
    return render(
        request, "dashboard.html",
        profile=profile, latest=latest, last_weight=last_weight, last_height=last_height,
        events=svc.open_events(s, limit=6), photos=photos, photo_total=svc.photo_count(s),
        playlists=svc.list_playlists(s), repos=svc.list_repos(s), now=svc.now(),
        vax_next=vx.next_visit(s), vax_overdue=vx.overdue(s), vax_counts=vx.counts(s),
        care_st=care.status(s), care_ago=care.ago, care_fmt=care.fmt_duration,
        low_stock=[i for i in extras.stock_items(s) if extras.is_low(i)],
        milestones=extras.milestones(s)[:3], milestone_total=len(extras.milestones(s)),
        today_sum=care.day_summary(s, datetime.combine(svc.today(), datetime.min.time())),
        notes_today=len(diary.entries(s, svc.today())),
        **_todo_home(s),
    )


def _todo_home(s) -> dict:
    from . import todo

    overdue, today_ = todo.today_lists(s)
    return {"todo_today": overdue + today_, "todo_counts": todo.counts(s), "todo_colors": todo.PRIORITY_COLORS}


# ---------------------------------------------------------------- growth

@router.get("/growth")
def growth(request: Request, s: DB):
    profile = svc.get_profile(s)
    rows = svc.list_measurements(s)
    chrono = list(reversed(rows))
    chart = {
        "labels": [m.measured_on.strftime("%d/%m/%y") for m in chrono],
        "ages": [svc.age_str(profile.birth_date, m.measured_on) for m in chrono],
        "weight": [m.weight_kg for m in chrono],
        "height": [m.height_cm for m in chrono],
        "head": [m.head_cm for m in chrono],
    }
    from . import percentiles as pc

    who = None
    if profile.birth_date and profile.sex in ("male", "female"):
        fields = {"weight": "weight_kg", "length": "height_cm", "head": "head_cm"}
        who = {}
        for metric, field in fields.items():
            points = [{"x": round(pc.age_months(profile.birth_date, m.measured_on), 2), "y": getattr(m, field)}
                      for m in chrono if getattr(m, field) is not None
                      and 0 <= pc.age_months(profile.birth_date, m.measured_on) <= pc.MAX_MONTHS]
            last_age = max([pt["x"] for pt in points] + [pc.age_months(profile.birth_date, svc.today())])
            who[metric] = {"title": pc.METRICS[metric], "points": points, "curves": pc.curves(metric, profile.sex, last_age)}

    def pct(value, metric, on):
        v = pc.percentile(value, metric, profile.sex, profile.birth_date, on)
        return {"label": pc.label(v), "flag": pc.flag(v)} if v is not None else None

    return render(request, "growth.html", profile=profile, rows=rows, chart=chart, today=svc.today(), who=who, pct=pct)


@router.post("/growth")
def growth_add(
    s: DB,
    measured_on: Annotated[str, Form()],
    weight: Annotated[str, Form()] = "",
    height: Annotated[str, Form()] = "",
    head: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
):
    try:
        svc.add_measurement(
            s, datetime.strptime(measured_on, "%Y-%m-%d").date(),
            weight_kg=svc.parse_weight(weight) if weight.strip() else None,
            height_cm=svc.opt_float(height), head_cm=svc.opt_float(head), notes=notes,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return go("/growth")


@router.post("/growth/{mid}/delete")
def growth_delete(s: DB, mid: int):
    s.delete(get_or_404(s, Measurement, mid))
    s.commit()
    return go("/growth")


# ---------------------------------------------------------------- events

@router.get("/events")
def events(request: Request, s: DB):
    from . import doctors as dr

    return render(request, "events.html", upcoming=svc.open_events(s), past=svc.past_events(s), now=svc.now(),
                  gcal_on=bool(svc.kv_get(s, "gcal_urls", "")), doctors=dr.list_doctors(s))


def _set_doctor(s, ev: Event, doctor_id: str) -> None:
    from .models import Doctor

    doctor = s.get(Doctor, int(doctor_id)) if doctor_id.isdigit() and ev.category == "medical" else None
    ev.doctor_id = doctor.id if doctor else None
    if doctor and not ev.location:
        ev.location = doctor.address


def _event_form(title, kind, category, starts_at, location, notes, remind):
    try:
        when = datetime.fromisoformat(starts_at)
    except ValueError:
        raise HTTPException(400, t("Invalid date/time"))
    return dict(
        title=title.strip(), kind=kind, category=category, starts_at=when,
        location=location, notes=notes, remind_minutes_before=int(remind),
    )


@router.post("/events")
def events_add(
    s: DB,
    title: Annotated[str, Form()],
    starts_at: Annotated[str, Form()],
    kind: Annotated[str, Form()] = "appointment",
    category: Annotated[str, Form()] = "other",
    location: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
    remind: Annotated[str, Form()] = "1440",
    doctor_id: Annotated[str, Form()] = "",
):
    ev = svc.add_event(s, **_event_form(title, kind, category, starts_at, location, notes, remind))
    _set_doctor(s, ev, doctor_id)
    s.commit()
    return go("/events")


@router.post("/events/{eid}")
def events_update(
    s: DB,
    eid: int,
    title: Annotated[str, Form()],
    starts_at: Annotated[str, Form()],
    kind: Annotated[str, Form()] = "appointment",
    category: Annotated[str, Form()] = "other",
    location: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
    remind: Annotated[str, Form()] = "1440",
    doctor_id: Annotated[str, Form()] = "",
):
    ev = get_or_404(s, Event, eid)
    if ev.source == "todo":  # a to-do deadline: edited in the ToDo List
        return go(f"/todo/calendar/{ev.id}")
    if ev.source == "gcal":
        raise HTTPException(400, t("Comes from Google Calendar: change it there"))
    for k, v in _event_form(title, kind, category, starts_at, location, notes, remind).items():
        setattr(ev, k, v)
    _set_doctor(s, ev, doctor_id)
    svc.reset_reminder_if_future(ev)
    s.commit()
    return go("/events")


@router.get("/events/{eid}/ics")
def events_ics(s: DB, eid: int):
    from fastapi.responses import Response

    ev = get_or_404(s, Event, eid)
    return Response(cal_export.ics(ev), media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{cal_export.ics_filename(ev)}"'})


@router.post("/events/{eid}/toggle")
def events_toggle(s: DB, eid: int):
    ev = get_or_404(s, Event, eid)
    ev.done = not ev.done
    s.commit()
    return go("/events")


@router.post("/events/{eid}/delete")
def events_delete(s: DB, eid: int):
    s.delete(get_or_404(s, Event, eid))
    s.commit()
    return go("/events")


# ---------------------------------------------------------------- vaccines

def _date(value: str, default=None):
    if not value:
        return default
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(400, t("Invalid date"))


@router.get("/vaccines")
def vaccines(request: Request, s: DB):
    items = vx.doses(s)
    return render(
        request, "vaccines.html", profile=svc.get_profile(s), groups=vx.groups(items), counts=vx.counts(s),
        next_visit=vx.next_visit(s), today=svc.today(), schedule_name=vx.SCHEDULE_NAME,
        schedule_url=vx.SCHEDULE_URL, remind_days=settings.vaccine_remind_days,
    )


@router.post("/vaccines/load")
def vaccines_load(s: DB):
    profile = svc.get_profile(s)
    if not profile.birth_date:
        raise HTTPException(400, t("Set the birth date in Settings first"))
    vx.load_schedule(s, profile.birth_date)
    return go("/vaccines")


@router.post("/vaccines/add")
def vaccines_add(
    s: DB,
    name: Annotated[str, Form()],
    due_date: Annotated[str, Form()],
    dose_label: Annotated[str, Form()] = "",
    given_on: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
):
    due = _date(due_date)
    s.add(VaccineDose(
        vaccine=name.strip()[:50], name=name.strip(), dose_label=dose_label.strip(), category="custom",
        age_label="Added by you", due_date=due, due_manual=True, given_on=_date(given_on),
        notes=notes.strip(), reminded=due < svc.today(),
    ))
    s.commit()
    return go("/vaccines")


@router.post("/vaccines/visit")
def vaccines_visit(
    s: DB,
    due: Annotated[str, Form()],
    given_on: Annotated[str, Form()] = "",
    given_by: Annotated[str, Form()] = "",
):
    vx.mark_visit_given(s, _date(due), _date(given_on, svc.today()), given_by)
    return go("/vaccines")


@router.post("/vaccines/{did}/given")
def vaccines_given(
    s: DB, did: int,
    given_on: Annotated[str, Form()] = "",
    product: Annotated[str, Form()] = "",
    lot: Annotated[str, Form()] = "",
    given_by: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
):
    get_or_404(s, VaccineDose, did)
    vx.mark_given(s, [did], _date(given_on, svc.today()), product, lot, given_by, notes)
    return go(f"/vaccines#v{did}")


@router.post("/vaccines/{did}/edit")
def vaccines_edit(
    s: DB, did: int,
    due_date: Annotated[str, Form()],
    given_on: Annotated[str, Form()] = "",
    product: Annotated[str, Form()] = "",
    lot: Annotated[str, Form()] = "",
    given_by: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
):
    d = get_or_404(s, VaccineDose, did)
    new_due = _date(due_date)
    if new_due != d.due_date:
        d.due_date, d.due_manual = new_due, True
        d.reminded = new_due < svc.today()
    d.given_on = _date(given_on)
    d.product, d.lot, d.given_by, d.notes = product.strip(), lot.strip(), given_by.strip(), notes.strip()
    s.commit()
    return go(f"/vaccines#v{did}")


@router.post("/vaccines/{did}/skip")
def vaccines_skip(s: DB, did: int):
    d = get_or_404(s, VaccineDose, did)
    if not d.given_on:
        d.skipped = not d.skipped
        s.commit()
    return go(f"/vaccines#v{did}")


@router.post("/vaccines/{did}/delete")
def vaccines_delete(s: DB, did: int):
    s.delete(get_or_404(s, VaccineDose, did))
    s.commit()
    return go("/vaccines")


# ---------------------------------------------------------------- playlists

@router.get("/playlists")
def playlists(request: Request, s: DB):
    return render(request, "playlists.html", playlists=svc.list_playlists(s))


@router.post("/playlists")
def playlists_add(s: DB, name: Annotated[str, Form()], description: Annotated[str, Form()] = ""):
    pl = svc.get_or_create_playlist(s, name)
    if description:
        pl.description = description
        s.commit()
    return go(f"/playlists/{pl.id}")


@router.get("/playlists/{pid}")
def playlist_view(request: Request, s: DB, pid: int):
    pl = get_or_404(s, Playlist, pid)
    return render(request, "playlist.html", pl=pl, active="playlists")


@router.post("/playlists/{pid}")
def playlist_update(s: DB, pid: int, name: Annotated[str, Form()], description: Annotated[str, Form()] = ""):
    pl = get_or_404(s, Playlist, pid)
    pl.name, pl.description = name.strip() or pl.name, description
    s.commit()
    return go(f"/playlists/{pid}")


@router.post("/playlists/{pid}/delete")
def playlist_delete(s: DB, pid: int):
    s.delete(get_or_404(s, Playlist, pid))
    s.commit()
    return go("/playlists")


@router.post("/playlists/{pid}/videos")
def video_add(
    s: DB, pid: int,
    url: Annotated[str, Form()],
    title: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
):
    pl = get_or_404(s, Playlist, pid)
    if not svc.URL_RE.match(url.strip()):
        raise HTTPException(400, t("Please enter a full link starting with http(s)://"))
    svc.add_video(s, pl, url, title.strip() or svc.fetch_title(url.strip()), notes)
    return go(f"/playlists/{pid}")


@router.post("/videos/{vid}/move/{direction}")
def video_move(s: DB, vid: int, direction: str):
    v = get_or_404(s, Video, vid)
    svc.move_video(s, v, -1 if direction == "up" else 1)
    return go(f"/playlists/{v.playlist_id}")


@router.post("/videos/{vid}/delete")
def video_delete(s: DB, vid: int):
    v = get_or_404(s, Video, vid)
    pid = v.playlist_id
    s.delete(v)
    s.commit()
    return go(f"/playlists/{pid}")


# ---------------------------------------------------------------- knowledge

@router.get("/knowledge")
def knowledge(request: Request, s: DB, q: str = ""):
    results = svc.search_articles(s, q) if q.strip() else None
    return render(request, "knowledge.html", repos=svc.list_repos(s), q=q, results=results, snippet=svc.snippet)


@router.post("/knowledge")
def repo_add(s: DB, name: Annotated[str, Form()], description: Annotated[str, Form()] = ""):
    repo = svc.get_or_create_repo(s, name)
    if description:
        repo.description = description
        s.commit()
    return go(f"/knowledge/{repo.id}")


@router.get("/knowledge/{rid}")
def repo_view(request: Request, s: DB, rid: int):
    repo = get_or_404(s, KnowledgeRepo, rid)
    return render(request, "repo.html", repo=repo, snippet=svc.snippet, active="knowledge")


@router.post("/knowledge/{rid}")
def repo_update(s: DB, rid: int, name: Annotated[str, Form()], description: Annotated[str, Form()] = ""):
    repo = get_or_404(s, KnowledgeRepo, rid)
    repo.name, repo.description = name.strip() or repo.name, description
    s.commit()
    return go(f"/knowledge/{rid}")


@router.post("/knowledge/{rid}/delete")
def repo_delete(s: DB, rid: int):
    s.delete(get_or_404(s, KnowledgeRepo, rid))
    s.commit()
    return go("/knowledge")


@router.post("/knowledge/{rid}/articles")
def article_add(
    s: DB, rid: int,
    title: Annotated[str, Form()],
    content: Annotated[str, Form()] = "",
    tags: Annotated[str, Form()] = "",
    source_url: Annotated[str, Form()] = "",
):
    repo = get_or_404(s, KnowledgeRepo, rid)
    a = svc.add_article(s, repo, title, content, tags, source_url)
    return go(f"/articles/{a.id}")


@router.get("/articles/{aid}")
def article_view(request: Request, s: DB, aid: int, edit: bool = False):
    a = get_or_404(s, Article, aid)
    return render(request, "article.html", a=a, edit=edit, repos=svc.list_repos(s), active="knowledge")


@router.post("/articles/{aid}")
def article_update(
    s: DB, aid: int,
    title: Annotated[str, Form()],
    repo_id: Annotated[int, Form()],
    content: Annotated[str, Form()] = "",
    tags: Annotated[str, Form()] = "",
    source_url: Annotated[str, Form()] = "",
):
    a = get_or_404(s, Article, aid)
    a.title, a.content, a.tags, a.source_url = title.strip(), content, tags.strip(), source_url.strip()
    a.repo_id = get_or_404(s, KnowledgeRepo, repo_id).id
    a.updated_at = svc.now()
    s.commit()
    return go(f"/articles/{aid}")


@router.post("/articles/{aid}/delete")
def article_delete(s: DB, aid: int):
    a = get_or_404(s, Article, aid)
    rid = a.repo_id
    s.delete(a)
    s.commit()
    return go(f"/knowledge/{rid}")


# ---------------------------------------------------------------- photos

PAGE_SIZE = 48


@router.get("/photos")
def photos(request: Request, s: DB, page: int = 1):
    total = svc.photo_count(s)
    page = max(page, 1)
    items = list(s.scalars(select(Photo).order_by(Photo.uploaded_at.desc()).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)))
    pages = max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)
    return render(request, "photos.html", photos=items, page=page, pages=pages, total=total)


@router.post("/photos")
async def photos_upload(files: Annotated[list[UploadFile], File()], caption: Annotated[str, Form()] = ""):
    for f in files:
        data = await f.read()
        if not data:
            continue

        def _save(data=data):
            with SessionLocal() as s:
                svc.save_photo(s, data, caption=caption, source="web")

        await asyncio.to_thread(_save)
    return go("/photos")


@router.post("/photos/delete")
def photos_delete(s: DB, ids: Annotated[list[int] | None, Form()] = None, page: Annotated[int, Form()] = 1):
    """Deletes several photos at once (the Select mode on the Photos page)."""
    for pid in set(ids or []):
        photo = s.get(Photo, pid)
        if photo:
            svc.delete_photo(s, photo)
    pages = max((svc.photo_count(s) + PAGE_SIZE - 1) // PAGE_SIZE, 1)
    return go(f"/photos?page={min(max(page, 1), pages)}")


@router.post("/photos/{pid}")
def photo_caption(s: DB, pid: int, caption: Annotated[str, Form()] = ""):
    p = get_or_404(s, Photo, pid)
    p.caption = caption.strip()
    s.commit()
    return go(f"/photos#p{pid}")


@router.post("/photos/{pid}/delete")
def photo_delete(s: DB, pid: int, page: Annotated[int, Form()] = 1):
    svc.delete_photo(s, get_or_404(s, Photo, pid))
    pages = max((svc.photo_count(s) + PAGE_SIZE - 1) // PAGE_SIZE, 1)
    return go(f"/photos?page={min(max(page, 1), pages)}")


@router.get("/media/photo/{pid}")
def media_photo(s: DB, pid: int, download: bool = False):
    p = get_or_404(s, Photo, pid)
    path = settings.photo_dir / p.filename
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, filename=Path(p.filename).name if download else None,
                        headers={"Cache-Control": "private, max-age=86400"})


@router.get("/media/thumb/{pid}")
def media_thumb(s: DB, pid: int):
    p = get_or_404(s, Photo, pid)
    path = settings.thumb_dir / p.thumb_filename if p.thumb_filename else settings.photo_dir / p.filename
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, headers={"Cache-Control": "private, max-age=604800"})


# ---------------------------------------------------------------- settings

@router.get("/settings")
def settings_page(request: Request, s: DB):
    chats = list(s.scalars(select(TelegramChat).order_by(TelegramChat.approved, TelegramChat.created_at.desc())))
    state = request.app.state
    stats = {
        "measurements": s.scalar(select(func.count(Measurement.id))),
        "events": s.scalar(select(func.count(Event.id))),
        "videos": s.scalar(select(func.count(Video.id))),
        "articles": s.scalar(select(func.count(Article.id))),
        "photos": svc.photo_count(s),
        "care events": s.scalar(select(func.count(CareEvent.id))),
        "documents": s.scalar(select(func.count(Document.id))),
    }
    return render(
        request, "settings.html", profile=svc.get_profile(s), chats=chats,
        env_ids=settings.allowed_chat_ids, bot_enabled=settings.telegram_enabled,
        bot_username=getattr(state, "bot_username", ""), bot_error=getattr(state, "bot_error", ""),
        stats=stats, digest_hour=settings.daily_digest_hour, tz=str(settings.tz),
        feed_reminder=care.feed_reminder_minutes(s), family_weekday=settings.family_digest_weekday,
        family_hour=settings.family_digest_hour, week_photos=extras.photo_count_week(s),
        family_count=len(svc.family_chat_ids(s)),
        language=i18n.site_language, gcal=_gcal_info(s),
    )


def _gcal_info(s) -> dict:
    from . import gcal

    urls = gcal.get_urls(s)
    st = gcal.get_status(s)
    imported = s.scalar(select(func.count(Event.id)).where(Event.source == gcal.SOURCE))
    return {"masked": [gcal.mask(u) for u in urls], "remind": gcal.get_remind(s), "status": st,
            "minutes": gcal.SYNC_MINUTES, "imported": imported, "no_reminder": gcal.NO_REMINDER}


@router.post("/settings/profile")
def settings_profile(
    s: DB,
    name: Annotated[str, Form()] = "Baby",
    birth_date: Annotated[str, Form()] = "",
    sex: Annotated[str, Form()] = "",
):
    p = svc.get_profile(s)
    p.name = name.strip() or "Baby"
    p.birth_date = datetime.strptime(birth_date, "%Y-%m-%d").date() if birth_date else None
    p.sex = sex
    s.commit()
    vx.recalculate(s, p.birth_date)  # keep planned vaccination dates in sync
    return go("/settings")


@router.post("/settings/calendar")
def settings_calendar(s: DB, urls: Annotated[str, Form()] = "", remind: Annotated[int, Form()] = -1):
    from . import gcal

    old = gcal.get_urls(s)
    new = [u.strip() for u in urls.splitlines() if u.strip() and "…" not in u]  # "…" = a masked link left as is
    kept = [u for u in old if gcal.mask(u) in urls]
    try:
        gcal.set_urls(s, kept + [u for u in new if u not in kept])
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    for u in old:
        if u not in gcal.get_urls(s):
            gcal.remove_feed_events(s, u)
    svc.kv_set(s, gcal.KV_REMIND, str(remind if remind in svc.REMIND_OPTIONS or remind == gcal.NO_REMINDER else -1))
    if gcal.get_urls(s):
        gcal.sync_all()
    return go("/settings#calendar")


@router.post("/settings/calendar/sync")
async def settings_calendar_sync():
    from . import gcal

    await asyncio.to_thread(gcal.sync_all)
    return go("/settings#calendar")


@router.post("/settings/language")
def settings_language(s: DB, language: Annotated[str, Form()] = "en"):
    if language not in i18n.LANGUAGES:
        raise HTTPException(400, i18n.t("Unknown language"))
    svc.kv_set(s, "language", language)
    i18n.set_site_language(language)
    return go("/settings#language")


@router.post("/settings/chats/{chat_id}/{action}")
def settings_chat(s: DB, chat_id: int, action: str):
    c = get_or_404(s, TelegramChat, chat_id)
    if action == "approve":
        c.approved = True
    elif action == "revoke":
        c.approved = False
    elif action == "delete":
        s.delete(c)
    s.commit()
    return go("/settings")
