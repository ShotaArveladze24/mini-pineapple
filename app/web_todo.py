"""Web routes: to-do list (Inbox, Today, Next, Search, Favorites, Projects)."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from . import todo
from .config import settings
from .i18n import t
from .models import Event, TodoAttachment, TodoFilter, TodoLabel, TodoProject, TodoTask
from .web import DB, get_or_404, go, render

router = APIRouter(prefix="/todo")
MAX_FILE = 25 * 1024 * 1024


def _back(value: str, default: str = "/todo/inbox") -> str:
    return value if value.startswith("/todo") and "//" not in value and "\\" not in value else default


def _d(value: str) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return todo.parse_date(value)


def _dt(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def _int(value: str | None) -> int | None:
    return int(value) if value and str(value).isdigit() else None


def _names(labels: list[str], new_labels: str) -> list[str]:
    out = [x for x in labels if x.strip()]
    for word in re.split(r"[\s,]+", new_labels or ""):
        if word.strip().lstrip("@"):
            out.append(todo.check_label_name(word))
    return out


def qa(s, **defaults) -> dict:
    """What the quick-add box needs: labels, folders, and the page's defaults (folder, date)."""
    return {
        "labels": [lab.name for lab in s.query(TodoLabel).order_by(TodoLabel.name)],
        "projects": todo.tree(s),
        "projects_js": [[p.id, " / ".join(c.name for c in todo.breadcrumbs(s, p))] for p, _ in todo.tree(s)],
        "defaults": defaults,
    }


def page(request, s, active: str, **ctx):
    ctx.setdefault("qa", qa(s))
    ctx.setdefault("back", request.url.path + (f"?{request.url.query}" if request.url.query else ""))
    return render(request, ctx.pop("template", "todo_list.html"), active=active, counts=todo.counts(s),
                  PRIORITIES=todo.PRIORITIES, PCOLORS=todo.PRIORITY_COLORS, effective=todo.effective,
                  today=todo.svc.today(), **ctx)


# ---------------------------------------------------------------- lists

@router.get("")
def todo_home():
    return go("/todo/inbox")


@router.get("/inbox")
def inbox(request: Request, s: DB):
    return page(request, s, "todo_inbox", title=t("Inbox"), icon="📥",
                groups=[("", todo.inbox(s))], done=todo.completed(s, inbox_only=True),
                intro=t("New tasks land here unless you choose a folder."))


@router.get("/today")
def today(request: Request, s: DB):
    overdue, today_ = todo.today_lists(s)
    groups = ([(t("Overdue"), overdue)] if overdue else []) + [(t("Today"), today_)]
    return page(request, s, "todo_today", title=t("Today"), icon="📅", groups=groups, show_project=True,
                qa=qa(s, due_date=todo.svc.today().isoformat()))


@router.get("/next")
def next_(request: Request, s: DB):
    return page(request, s, "todo_next", title=t("todo|Next"), icon="🔜", groups=[("", todo.next_tasks(s))], show_project=True,
                intro=t("The next {n} tasks with a date after today: the closest first, then by priority.", n=todo.NEXT_COUNT),
                empty=t("Nothing planned after today."))


# ---------------------------------------------------------------- tasks

@router.post("/tasks")
async def task_add(
    s: DB,
    title: Annotated[str, Form()] = "",
    lines: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    due_date: Annotated[str, Form()] = "",
    due_time: Annotated[str, Form()] = "",
    deadline: Annotated[str, Form()] = "",
    priority: Annotated[int, Form()] = 4,
    reminder_at: Annotated[str, Form()] = "",
    labels: Annotated[list[str], Form()] = [],
    new_labels: Annotated[str, Form()] = "",
    location: Annotated[str, Form()] = "",
    project_id: Annotated[str, Form()] = "",
    back: Annotated[str, Form()] = "",
    files: Annotated[list[UploadFile], File()] = [],
):
    try:
        names = _names(labels, new_labels)
        common = dict(project_id=_int(project_id), due_date=_d(due_date), due_time=due_time, deadline=_d(deadline),
                      priority=priority, reminder_at=_dt(reminder_at), labels=names, location=location)
        created = []
        if title.strip():
            created.append(todo.create_task(s, title, description=description, **common))
        for line in lines.splitlines():  # "Extract tasks": one task per line of a pasted list
            line = re.sub(r"^\s*(?:[-*•–]|\d+[.)]|\[[ xX]?\])\s*", "", line).strip()
            if line:
                created.append(todo.create_task(s, line, **common))
        if not created:
            raise ValueError(t("Write the task name"))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    for f in files:
        if f.filename:
            data = await f.read()
            if len(data) > MAX_FILE:
                raise HTTPException(413, t("Files can be up to {n} MB", n=MAX_FILE // 1024 // 1024))
            todo.save_attachment(s, created[0], data, f.filename, f.content_type or "")
    return go(_back(back))


@router.get("/calendar/{eid}")
def task_from_calendar(s: DB, eid: int):
    """A to-do deadline clicked in the Calendar: open its task."""
    task = todo.task_for_event(s, get_or_404(s, Event, eid))
    if task is None:
        raise HTTPException(404, t("Not found"))
    return go(f"/todo/tasks/{task.id}?back=/todo/today")


@router.get("/tasks/{tid}")
def task_view(request: Request, s: DB, tid: int, back: str = ""):
    task = get_or_404(s, TodoTask, tid)
    active = "todo_projects" if task.project_id else "todo_inbox"
    b = _back(back)
    if b.startswith("/todo/") and b.split("/")[2].split("?")[0] in ("today", "next", "search", "favorites"):
        active = "todo_" + b.split("/")[2].split("?")[0]
    return page(request, s, active, template="todo_task.html", task=task, back=b,
                crumbs=todo.breadcrumbs(s, task.project) if task.project else [])


@router.post("/tasks/{tid}")
def task_update(
    s: DB,
    tid: int,
    title: Annotated[str, Form()],
    description: Annotated[str, Form()] = "",
    due_date: Annotated[str, Form()] = "",
    due_time: Annotated[str, Form()] = "",
    deadline: Annotated[str, Form()] = "",
    priority: Annotated[int, Form()] = 4,
    reminder_at: Annotated[str, Form()] = "",
    labels: Annotated[list[str], Form()] = [],
    new_labels: Annotated[str, Form()] = "",
    location: Annotated[str, Form()] = "",
    project_id: Annotated[str, Form()] = "",
    back: Annotated[str, Form()] = "",
):
    task = get_or_404(s, TodoTask, tid)
    try:
        todo.update_task(s, task, title=title, description=description, project_id=_int(project_id),
                         due_date=_d(due_date), due_time=due_time, deadline=_d(deadline), priority=priority,
                         reminder_at=_dt(reminder_at), labels=_names(labels, new_labels), location=location)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return go(_back(back))


@router.post("/tasks/{tid}/toggle")
def task_toggle(s: DB, tid: int, back: Annotated[str, Form()] = ""):
    todo.toggle_done(s, get_or_404(s, TodoTask, tid))
    return go(_back(back))


@router.post("/tasks/{tid}/delete")
def task_delete(s: DB, tid: int, back: Annotated[str, Form()] = ""):
    todo.delete_task(s, get_or_404(s, TodoTask, tid))
    b = _back(back)
    return go("/todo/inbox" if b.startswith(f"/todo/tasks/{tid}") else b)


@router.post("/tasks/{tid}/files")
async def task_files(s: DB, tid: int, files: Annotated[list[UploadFile], File()] = []):
    task = get_or_404(s, TodoTask, tid)
    for f in files:
        if f.filename:
            data = await f.read()
            if len(data) > MAX_FILE:
                raise HTTPException(413, t("Files can be up to {n} MB", n=MAX_FILE // 1024 // 1024))
            todo.save_attachment(s, task, data, f.filename, f.content_type or "")
    return go(f"/todo/tasks/{tid}#files")


@router.get("/files/{aid}")
def file_get(s: DB, aid: int):
    att = get_or_404(s, TodoAttachment, aid)
    path = (settings.todo_dir / att.filename).resolve()
    if not path.is_file() or settings.todo_dir.resolve() not in path.parents:
        raise HTTPException(404)
    inline = att.mime.startswith("image/") or att.mime == "application/pdf"
    return FileResponse(path, media_type=att.mime, filename=att.original_name,
                        content_disposition_type="inline" if inline else "attachment")


@router.post("/files/{aid}/delete")
def file_delete(s: DB, aid: int):
    att = get_or_404(s, TodoAttachment, aid)
    tid = att.task_id
    todo.delete_attachment(s, att)
    return go(f"/todo/tasks/{tid}#files")


# ---------------------------------------------------------------- search & labels

@router.get("/search")
def search(request: Request, s: DB, q: str = "", label: list[str] = [], project: str = "", priority: int = 0,
           when: str = "", status: str = "open"):
    searched = bool(q or label or project or priority or when or status != "open" or "q" in request.query_params)
    results = todo.search(s, q, label, _int(project), priority, when, status) if searched else []
    return page(request, s, "todo_search", template="todo_search.html", q=q, sel_labels=[x.lower() for x in label],
                sel_project=_int(project), priority=priority, when=when, status=status, searched=searched,
                results=results, label_counts=todo.labels_with_counts(s), WHEN=todo.WHEN, STATUS=todo.STATUS,
                show_project=True)


@router.post("/labels")
def label_add(s: DB, name: Annotated[str, Form()], back: Annotated[str, Form()] = ""):
    try:
        todo.get_label(s, todo.check_label_name(name))
        s.commit()
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return go(_back(back, "/todo/search#labels"))


@router.post("/labels/{lid}")
def label_rename(s: DB, lid: int, name: Annotated[str, Form()]):
    try:
        todo.rename_label(s, get_or_404(s, TodoLabel, lid), name)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return go("/todo/search#labels")


@router.post("/labels/{lid}/delete")
def label_delete(s: DB, lid: int):
    todo.delete_label(s, get_or_404(s, TodoLabel, lid))
    return go("/todo/search#labels")


# ---------------------------------------------------------------- favorites (saved searches)

@router.get("/favorites")
def favorites(request: Request, s: DB):
    items = [(f, len(todo.run_filter(s, f)), todo.filter_project(s, f)) for f in todo.filters(s)]
    return page(request, s, "todo_favorites", template="todo_favorites.html", items=items,
                all_labels=todo.labels_with_counts(s), WHEN=todo.WHEN, STATUS=todo.STATUS)


@router.post("/favorites")
def favorite_add(
    s: DB,
    name: Annotated[str, Form()] = "",
    q: Annotated[str, Form()] = "",
    label: Annotated[list[str], Form()] = [],
    project: Annotated[str, Form()] = "",
    priority: Annotated[int, Form()] = 0,
    when: Annotated[str, Form()] = "",
    status: Annotated[str, Form()] = "open",
):
    if not (q.strip() or label or project or priority or when):
        raise HTTPException(400, t("Choose a keyword or at least one label"))
    f = todo.save_filter(s, name, q, label, _int(project), priority, when, status)
    return go(f"/todo/favorites/{f.id}")


@router.get("/favorites/{fid}")
def favorite_view(request: Request, s: DB, fid: int):
    f = get_or_404(s, TodoFilter, fid)
    return page(request, s, "todo_favorites", template="todo_list.html", title=f.name, icon="⭐", favorite=f,
                fav_project=todo.filter_project(s, f), fav_labels=todo.filter_labels(f),
                groups=[("", todo.run_filter(s, f))], show_project=True, WHEN=todo.WHEN, STATUS=todo.STATUS,
                empty=t("No task matches this search."))


@router.post("/favorites/{fid}")
def favorite_rename(s: DB, fid: int, name: Annotated[str, Form()]):
    f = get_or_404(s, TodoFilter, fid)
    f.name = name.strip()[:100] or f.name
    s.commit()
    return go(f"/todo/favorites/{fid}")


@router.post("/favorites/{fid}/delete")
def favorite_delete(s: DB, fid: int):
    s.delete(get_or_404(s, TodoFilter, fid))
    s.commit()
    return go("/todo/favorites")


# ---------------------------------------------------------------- projects (folders)

@router.get("/projects")
def projects(request: Request, s: DB):
    return page(request, s, "todo_projects", template="todo_projects.html", tree=todo.tree(s),
                open_counts=todo.open_counts(s))


@router.post("/projects")
def project_add(s: DB, name: Annotated[str, Form()], parent_id: Annotated[str, Form()] = ""):
    try:
        p = todo.save_project(s, None, name, _int(parent_id))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return go(f"/todo/projects/{p.id}")


@router.get("/projects/{pid}")
def project_view(request: Request, s: DB, pid: int):
    p = get_or_404(s, TodoProject, pid)
    counts = todo.open_counts(s)
    subs = [(c, counts.get(c.id, 0) + sum(counts.get(d, 0) for d in todo.descendants(s, c.id))) for c in todo.children(s, pid)]
    tasks = sorted((x for x in s.query(TodoTask).filter(TodoTask.project_id == pid, TodoTask.done.is_(False))),
                   key=todo.sort_key)
    blocked = todo.descendants(s, pid) | {pid}
    return page(request, s, "todo_projects", template="todo_project.html", project=p, crumbs=todo.breadcrumbs(s, p),
                subs=subs, tasks=tasks, done=todo.completed(s, project_id=pid), qa=qa(s, project_id=pid),
                move_targets=[(x, d) for x, d in todo.tree(s) if x.id not in blocked],
                total=len(tasks) + sum(n for _, n in subs))


@router.post("/projects/{pid}")
def project_update(s: DB, pid: int, name: Annotated[str, Form()], parent_id: Annotated[str, Form()] = ""):
    try:
        todo.save_project(s, get_or_404(s, TodoProject, pid), name, _int(parent_id))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return go(f"/todo/projects/{pid}")


@router.post("/projects/{pid}/delete")
def project_delete(s: DB, pid: int):
    p = get_or_404(s, TodoProject, pid)
    parent = p.parent_id
    todo.delete_project(s, p)
    return go(f"/todo/projects/{parent}" if parent else "/todo/projects")
