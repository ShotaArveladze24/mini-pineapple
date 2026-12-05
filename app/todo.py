"""To-do list: tasks with date, deadline, priority, labels, folders (projects), saved searches."""

from __future__ import annotations

import mimetypes
import re
import uuid
from datetime import date, datetime, time, timedelta

from sqlalchemy import delete, event as sa_event, inspect, select
from sqlalchemy.orm import Session

from . import services as svc
from .config import settings
from .i18n import N_, t
from .db import new_uid
from .models import Event, TodoAttachment, TodoFilter, TodoLabel, TodoProject, TodoTask, TodoTaskLabel

PRIORITIES = {1: N_("Priority 1"), 2: N_("Priority 2"), 3: N_("Priority 3"), 4: N_("Priority 4")}
PRIORITY_COLORS = {1: "#d1453b", 2: "#eb8909", 3: "#246fe0", 4: ""}
WHEN = {"": N_("Any date"), "overdue": N_("Overdue"), "today": N_("Today"), "week": N_("Next 7 days"),
        "nodate": N_("No date"), "deadline": N_("With a deadline")}
STATUS = {"open": N_("To do"), "done": N_("Completed"), "all": N_("All")}
NEXT_COUNT = 10

# ---------------------------------------------------------------- dates typed in the quick-add box: {tomorrow}, {20/12}
_TODAY = {"today", "oggi", "hoy"}
_TOMORROW = {"tomorrow", "domani", "mañana", "manana"}
_WEEKDAYS = [
    ("monday", "mon", "lunedì", "lunedi", "lun", "lunes"),
    ("tuesday", "tue", "martedì", "martedi", "mar", "martes"),
    ("wednesday", "wed", "mercoledì", "mercoledi", "mer", "miércoles", "miercoles", "mié", "mie"),
    ("thursday", "thu", "giovedì", "giovedi", "gio", "jueves", "jue"),
    ("friday", "fri", "venerdì", "venerdi", "ven", "viernes", "vie"),
    ("saturday", "sat", "sabato", "sab", "sábado", "sabado", "sáb"),
    ("sunday", "sun", "domenica", "dom", "domingo"),
]


def parse_date(text: str, base: date | None = None) -> date | None:
    """today / tomorrow / weekday (en, it, es), 2026-12-20, 20/12, 20/12/2026, 20.12. None if not a date."""
    base = base or svc.today()
    v = text.strip().lower()
    if not v:
        return None
    if v in _TODAY:
        return base
    if v in _TOMORROW:
        return base + timedelta(days=1)
    for wd, names in enumerate(_WEEKDAYS):
        if v in names:
            return base + timedelta(days=(wd - base.weekday() - 1) % 7 + 1)
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", v)
    try:
        if m:
            return date(int(m[1]), int(m[2]), int(m[3]))
        m = re.fullmatch(r"(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?", v)
        if m:
            year = int(m[3]) if m[3] else base.year
            year += 2000 if year < 100 else 0
            d = date(year, int(m[2]), int(m[1]))
            if not m[3] and d < base:
                d = d.replace(year=d.year + 1)  # "20/01" typed in December means next January
            return d
    except ValueError:
        return None
    return None


# ---------------------------------------------------------------- quick add: "Buy diapers @shop #Home p1 {friday}"

def parse_quick(s: Session, text: str) -> dict:
    """Pull @labels, #folder, p1-p4 / !!1-!!4 and {deadline} out of a typed task name."""
    out: dict = {"labels": [], "project_id": None, "priority": None, "deadline": None}
    rest = text

    def deadline(m):
        d = parse_date(m[1])
        if d is None:
            return m[0]
        out["deadline"] = d
        return " "

    rest = re.sub(r"\{([^{}]*)\}", deadline, rest)

    def prio(m):
        out["priority"] = int(m[1])
        return " "

    rest = re.sub(r"(?:(?<=\s)|^)(?:!!|[pP])([1-4])(?=\s|$)", prio, rest)

    def label(m):
        out["labels"].append(m[1])
        return " "

    rest = re.sub(r"(?:(?<=\s)|^)@([\w\-]+)", label, rest)
    # #Folder: the longest folder name the text starts with (names may contain spaces)
    names = sorted(((p.name, p.id) for p in s.scalars(select(TodoProject))), key=lambda x: -len(x[0]))
    for m in list(re.finditer(r"(?:(?<=\s)|^)#", rest)):
        after = rest[m.end():]
        for name, pid in names:
            if after.lower().startswith(name.lower()) and (len(after) == len(name) or not after[len(name)].isalnum()):
                out["project_id"] = pid
                rest = rest[:m.start()] + " " + after[len(name):]
                break
        if out["project_id"]:
            break
    out["title"] = re.sub(r"\s+", " ", rest).strip()
    return out


# ---------------------------------------------------------------- tasks

def effective(task: TodoTask) -> date | None:
    """The day that counts for Today / Next: the date, or the deadline if earlier (or the only one set)."""
    days = [d for d in (task.due_date, task.deadline) if d]
    return min(days) if days else None


def sort_key(task: TodoTask):
    return (effective(task) or date.max, task.priority, task.due_time or "99:99", task.id)


def get_label(s: Session, name: str, create: bool = True) -> TodoLabel | None:
    name = name.strip().lstrip("@").strip()[:60]
    if not name:
        return None
    for lab in s.scalars(select(TodoLabel)):
        if lab.name.lower() == name.lower():
            return lab
    if not create:
        return None
    lab = TodoLabel(name=name)
    s.add(lab)
    s.flush()
    return lab


def set_labels(s: Session, task: TodoTask, names: list[str]) -> None:
    wanted = {}
    for n in names:
        lab = get_label(s, n)
        if lab:
            wanted[lab.id] = lab
    s.execute(delete(TodoTaskLabel).where(TodoTaskLabel.task_id == task.id, TodoTaskLabel.label_id.not_in(wanted)))
    have = set(s.scalars(select(TodoTaskLabel.label_id).where(TodoTaskLabel.task_id == task.id)))
    for lid in wanted:
        if lid not in have:
            s.add(TodoTaskLabel(task_id=task.id, label_id=lid))
    s.flush()
    s.expire(task, ["labels"])


def _clean(title: str) -> str:
    title = re.sub(r"\s+", " ", title or "").strip()[:500]
    if not title:
        raise ValueError(t("Write the task name"))
    return title


def create_task(s: Session, title: str, *, description: str = "", project_id: int | None = None,
                due_date: date | None = None, due_time: str = "", deadline: date | None = None, priority: int = 4,
                reminder_at: datetime | None = None, labels: list[str] | None = None, location: str = "",
                parse: bool = True) -> TodoTask:
    labels = list(labels or [])
    if parse:
        q = parse_quick(s, title)
        title = q["title"]
        labels += q["labels"]
        project_id = q["project_id"] or project_id
        priority = q["priority"] or priority
        deadline = q["deadline"] or deadline
    if project_id and not s.get(TodoProject, project_id):
        project_id = None
    task = TodoTask(
        title=_clean(title), description=(description or "").strip(), project_id=project_id, due_date=due_date,
        due_time=_time(due_time), deadline=deadline, priority=priority if priority in PRIORITIES else 4,
        reminder_at=reminder_at, reminded=False, location=(location or "").strip()[:200],
    )
    s.add(task)
    s.flush()
    set_labels(s, task, labels)
    s.commit()
    return task


def update_task(s: Session, task: TodoTask, *, title: str, description: str, project_id: int | None,
                due_date: date | None, due_time: str, deadline: date | None, priority: int,
                reminder_at: datetime | None, labels: list[str], location: str) -> None:
    task.title = _clean(title)
    task.description = (description or "").strip()
    task.project_id = project_id if project_id and s.get(TodoProject, project_id) else None
    task.due_date, task.due_time, task.deadline = due_date, _time(due_time), deadline
    task.priority = priority if priority in PRIORITIES else 4
    if reminder_at != task.reminder_at:
        task.reminded = False
    task.reminder_at = reminder_at
    task.location = (location or "").strip()[:200]
    set_labels(s, task, labels)
    s.commit()


def _time(value: str) -> str:
    m = re.fullmatch(r"\s*(\d{1,2})[:.](\d{2})\s*", value or "")
    return f"{int(m[1]):02d}:{m[2]}" if m and int(m[1]) < 24 and int(m[2]) < 60 else ""


def toggle_done(s: Session, task: TodoTask) -> None:
    task.done = not task.done
    task.done_at = svc.now() if task.done else None
    s.commit()


def delete_task(s: Session, task: TodoTask) -> None:
    for a in task.attachments:
        _remove_file(a.filename)
    s.delete(task)
    s.commit()


def save_attachment(s: Session, task: TodoTask, data: bytes, original_name: str, mime: str = "") -> TodoAttachment:
    from .extras import safe_name

    original_name = safe_name(original_name or "file")
    sub = svc.now().strftime("%Y/%m")
    rel = f"{sub}/{uuid.uuid4().hex[:10]}_{original_name}"
    (settings.todo_dir / sub).mkdir(parents=True, exist_ok=True)
    (settings.todo_dir / rel).write_bytes(data)
    att = TodoAttachment(task_id=task.id, filename=rel, original_name=original_name, size=len(data),
                         mime=mime or mimetypes.guess_type(original_name)[0] or "application/octet-stream")
    s.add(att)
    s.commit()
    return att


def delete_attachment(s: Session, att: TodoAttachment) -> None:
    _remove_file(att.filename)
    s.delete(att)
    s.commit()


def _remove_file(rel: str) -> None:
    path = settings.todo_dir / rel
    if path.is_file() and settings.todo_dir.resolve() in path.resolve().parents:
        path.unlink()


# ---------------------------------------------------------------- lists

def _open(s: Session):
    return list(s.scalars(select(TodoTask).where(TodoTask.done.is_(False))))


def inbox(s: Session) -> list[TodoTask]:
    return sorted((x for x in _open(s) if x.project_id is None), key=sort_key)


def today_lists(s: Session) -> tuple[list[TodoTask], list[TodoTask]]:
    """(overdue, today) among the tasks still to do."""
    now_d = svc.today()
    tasks = _open(s)
    overdue = sorted((x for x in tasks if effective(x) and effective(x) < now_d), key=sort_key)
    today = sorted((x for x in tasks if effective(x) == now_d),
                   key=lambda x: (x.priority, x.due_time or "99:99", x.id))
    return overdue, today


def next_tasks(s: Session, n: int = NEXT_COUNT) -> list[TodoTask]:
    """The first n tasks with a date after today: closest first, then by priority."""
    now_d = svc.today()
    return sorted((x for x in _open(s) if effective(x) and effective(x) > now_d), key=sort_key)[:n]


def completed(s: Session, project_id: int | None = None, inbox_only: bool = False, limit: int = 20) -> list[TodoTask]:
    q = select(TodoTask).where(TodoTask.done.is_(True))
    if project_id:
        q = q.where(TodoTask.project_id == project_id)
    elif inbox_only:
        q = q.where(TodoTask.project_id.is_(None))
    return list(s.scalars(q.order_by(TodoTask.done_at.desc()).limit(limit)))


def counts(s: Session) -> dict:
    overdue, today = today_lists(s)
    return {"inbox": len(inbox(s)), "today": len(overdue) + len(today), "overdue": len(overdue)}


# ---------------------------------------------------------------- search & saved searches

def search(s: Session, q: str = "", labels: list[str] | None = None, project_id: int | None = None,
           priority: int = 0, when: str = "", status: str = "open") -> list[TodoTask]:
    """Words in q must all appear (title, description, place); @label #folder p1 can also be typed in q.
    Every chosen label must be on the task (AND). A folder includes its sub-folders."""
    labels = [x.lower() for x in (labels or []) if x.strip()]
    words = []
    for tok in (q or "").split():
        if tok.startswith("@") and len(tok) > 1:
            labels.append(tok[1:].lower())
        elif re.fullmatch(r"(?:!!|[pP])[1-4]", tok):
            priority = int(tok[-1])
        else:
            words.append(tok.casefold())
    if "#" in (q or ""):
        parsed = parse_quick(s, q)
        if parsed["project_id"]:
            project_id = parsed["project_id"]
            words = [w for w in parsed["title"].casefold().split() if not w.startswith("@") and not re.fullmatch(r"(?:!!|p)[1-4]", w)]
    stmt = select(TodoTask)
    if status == "open":
        stmt = stmt.where(TodoTask.done.is_(False))
    elif status == "done":
        stmt = stmt.where(TodoTask.done.is_(True))
    if project_id:
        stmt = stmt.where(TodoTask.project_id.in_(descendants(s, project_id) | {project_id}))
    if priority in PRIORITIES:
        stmt = stmt.where(TodoTask.priority == priority)
    now_d = svc.today()
    out = []
    for task in s.scalars(stmt):
        names = {lab.name.lower() for lab in task.labels}
        if any(lab not in names for lab in labels):
            continue
        text = f"{task.title} {task.description} {task.location}".casefold()
        if any(w not in text for w in words):
            continue
        e = effective(task)
        if when == "overdue" and not (e and e < now_d and not task.done):
            continue
        if when == "today" and e != now_d:
            continue
        if when == "week" and not (e and now_d <= e < now_d + timedelta(days=7)):
            continue
        if when == "nodate" and e is not None:
            continue
        if when == "deadline" and task.deadline is None:
            continue
        out.append(task)
    return sorted(out, key=sort_key)


def filter_labels(f: TodoFilter) -> list[str]:
    return [x.strip() for x in f.labels.split(",") if x.strip()]


def filter_project(s: Session, f: TodoFilter) -> TodoProject | None:
    return s.scalar(select(TodoProject).where(TodoProject.uid == f.project_uid)) if f.project_uid else None


def run_filter(s: Session, f: TodoFilter) -> list[TodoTask]:
    p = filter_project(s, f)
    return search(s, f.query, filter_labels(f), p.id if p else None, f.priority, f.when, f.status)


def filters(s: Session) -> list[TodoFilter]:
    return list(s.scalars(select(TodoFilter).order_by(TodoFilter.position, TodoFilter.name)))


def save_filter(s: Session, name: str, query: str, labels: list[str], project_id: int | None, priority: int,
                when: str, status: str) -> TodoFilter:
    names = [lab.name for lab in (get_label(s, n, create=False) for n in labels) if lab]
    p = s.get(TodoProject, project_id) if project_id else None
    name = (name or "").strip()[:100] or query.strip()[:100] or ", ".join("@" + n for n in names) or t("Saved search")
    f = TodoFilter(name=name, query=(query or "").strip()[:200], labels=",".join(names), project_uid=p.uid if p else "",
                   priority=priority if priority in PRIORITIES else 0, when=when if when in WHEN else "",
                   status=status if status in STATUS else "open")
    s.add(f)
    s.commit()
    return f


# ---------------------------------------------------------------- labels

def labels_with_counts(s: Session) -> list[tuple[TodoLabel, int]]:
    out = []
    for lab in s.scalars(select(TodoLabel).order_by(TodoLabel.name)):
        n = len([1 for tl in s.scalars(select(TodoTaskLabel).where(TodoTaskLabel.label_id == lab.id))
                 if (task := s.get(TodoTask, tl.task_id)) and not task.done])
        out.append((lab, n))
    return out


def rename_label(s: Session, lab: TodoLabel, new: str) -> None:
    new = new.strip().lstrip("@").strip()[:60]
    if not new or not re.fullmatch(r"[\w\-]+", new):
        raise ValueError(t("A label is one word (letters, digits, - or _)"))
    other = get_label(s, new, create=False)
    if other and other.id != lab.id:
        raise ValueError(t("This label already exists"))
    old = lab.name
    lab.name = new
    for f in filters(s):  # saved searches refer to labels by name
        f.labels = ",".join(new if x.lower() == old.lower() else x for x in filter_labels(f))
    s.commit()


def delete_label(s: Session, lab: TodoLabel) -> None:
    for f in filters(s):
        f.labels = ",".join(x for x in filter_labels(f) if x.lower() != lab.name.lower())
    s.execute(delete(TodoTaskLabel).where(TodoTaskLabel.label_id == lab.id))
    s.delete(lab)
    s.commit()


def check_label_name(name: str) -> str:
    name = name.strip().lstrip("@").strip()[:60]
    if not name or not re.fullmatch(r"[\w\-]+", name):
        raise ValueError(t("A label is one word (letters, digits, - or _)"))
    return name


# ---------------------------------------------------------------- folders (projects)

def all_projects(s: Session) -> list[TodoProject]:
    return list(s.scalars(select(TodoProject).order_by(TodoProject.position, TodoProject.name)))


def tree(s: Session) -> list[tuple[TodoProject, int]]:
    """Folders in display order with their depth (0 = top level)."""
    projects = all_projects(s)
    children: dict = {}
    for p in projects:
        children.setdefault(p.parent_id, []).append(p)
    out: list = []

    def walk(parent, depth):
        for p in children.get(parent, []):
            out.append((p, depth))
            walk(p.id, depth + 1)

    walk(None, 0)
    seen = {p.id for p, _ in out}
    out += [(p, 0) for p in projects if p.id not in seen]  # safety: a folder whose parent is missing
    return out


def children(s: Session, pid: int | None) -> list[TodoProject]:
    return [p for p in all_projects(s) if p.parent_id == pid]


def descendants(s: Session, pid: int) -> set[int]:
    projects = all_projects(s)
    out, todo = set(), [pid]
    while todo:
        cur = todo.pop()
        for p in projects:
            if p.parent_id == cur and p.id not in out:
                out.add(p.id)
                todo.append(p.id)
    return out


def breadcrumbs(s: Session, p: TodoProject) -> list[TodoProject]:
    out, seen = [], set()
    while p and p.id not in seen:
        seen.add(p.id)
        out.insert(0, p)
        p = s.get(TodoProject, p.parent_id) if p.parent_id else None
    return out


def open_counts(s: Session) -> dict[int | None, int]:
    out: dict = {}
    for x in _open(s):
        out[x.project_id] = out.get(x.project_id, 0) + 1
    return out


def save_project(s: Session, p: TodoProject | None, name: str, parent_id: int | None, color: str = "") -> TodoProject:
    name = (name or "").strip()[:100]
    if not name:
        raise ValueError(t("Write the folder name"))
    if parent_id and not s.get(TodoProject, parent_id):
        parent_id = None
    if p is None:
        p = TodoProject(name=name)
        s.add(p)
    elif parent_id and (parent_id == p.id or parent_id in descendants(s, p.id)):
        raise ValueError(t("A folder cannot go inside itself"))
    p.name, p.parent_id, p.color = name, parent_id, (color or "")[:20]
    s.commit()
    return p


def delete_project(s: Session, p: TodoProject) -> None:
    ids = descendants(s, p.id) | {p.id}
    for task in s.scalars(select(TodoTask).where(TodoTask.project_id.in_(ids))):
        for a in task.attachments:
            _remove_file(a.filename)
        s.delete(task)
    s.flush()
    for f in filters(s):
        if f.project_uid and f.project_uid in {x.uid for x in s.scalars(select(TodoProject).where(TodoProject.id.in_(ids)))}:
            f.project_uid = ""
    for pid in sorted(ids, key=lambda i: -len(breadcrumbs(s, s.get(TodoProject, i)))):  # deepest first
        s.delete(s.get(TodoProject, pid))
        s.flush()
    s.commit()


# ---------------------------------------------------------------- Telegram reminders

def due_reminders(s: Session) -> list[tuple[int, str]]:
    current = svc.now()
    out = []
    for task in s.scalars(select(TodoTask).where(TodoTask.done.is_(False), TodoTask.reminded.is_(False),
                                                 TodoTask.reminder_at.is_not(None), TodoTask.reminder_at <= current)):
        if task.reminder_at < current - timedelta(days=1):
            task.reminded = True  # too old to be useful
            continue
        msg = f"🔔 To-do: {task.title}"
        if task.priority < 4:
            msg += f"  (P{task.priority})"
        if task.due_date:
            msg += f"\n📅 {task.due_date:%a %d/%m/%Y}" + (f" {task.due_time}" if task.due_time else "")
        if task.deadline:
            msg += f"\n⏳ Deadline {task.deadline:%a %d/%m/%Y}"
        if task.location:
            msg += f"\n📍 {task.location}"
        if task.description:
            msg += f"\n📝 {task.description[:500]}"
        out.append((task.id, msg))
    s.commit()
    return out


# ---------------------------------------------------------------- calendar sync
# Every task with a deadline has one calendar entry (Event.source = "todo", external_id = task uid).
# The task is the master copy: title, deadline, place, notes and reminder are copied to the calendar.
# "Done" works both ways (calendar, /done on Telegram, to-do list). Deleting the calendar entry removes the deadline.
# The Telegram reminder is sent once, by the task (with a ✅ Done button); the calendar entry shows the same time.

CAL_SOURCE = "todo"
DEADLINE_TIME = time(9, 0)
NO_REMINDER = -10_000_000  # remind_minutes_before of a calendar entry whose task has no reminder


def calendar_event(s: Session, task: TodoTask) -> Event | None:
    return s.scalar(select(Event).where(Event.source == CAL_SOURCE, Event.external_id == task.uid).limit(1))


def task_for_event(s: Session, ev: Event) -> TodoTask | None:
    if ev.source != CAL_SOURCE:
        return None
    return s.scalar(select(TodoTask).where(TodoTask.uid == ev.external_id))


def _mirror(s: Session, task: TodoTask, ev: Event | None) -> None:
    if task.deadline is None:
        if ev is not None:
            s.delete(ev)
        return
    if ev is None:
        ev = Event(source=CAL_SOURCE, external_id=task.uid, kind="deadline", category="other", title="",
                   starts_at=datetime.combine(task.deadline, DEADLINE_TIME))
        s.add(ev)
    ev.title = task.title[:200]
    ev.kind = "deadline"
    ev.starts_at = datetime.combine(task.deadline, DEADLINE_TIME)
    ev.location = task.location or ""
    ev.notes = task.description or ""
    ev.done = bool(task.done)
    ev.all_day = False
    ev.remind_minutes_before = (NO_REMINDER if task.reminder_at is None
                                else int((ev.starts_at - task.reminder_at).total_seconds() // 60))
    ev.reminded = True  # never sent by the calendar: the task sends it


@sa_event.listens_for(Session, "before_flush")
def _sync_calendar(s: Session, _ctx, _instances) -> None:
    tasks = [o for o in s.new if isinstance(o, TodoTask)]
    tasks += [o for o in s.dirty if isinstance(o, TodoTask) and s.is_modified(o, include_collections=False)]
    gone_tasks = [o for o in s.deleted if isinstance(o, TodoTask)]
    events = [o for o in s.dirty if isinstance(o, Event) and o.source == CAL_SOURCE]
    gone_events = [o for o in s.deleted if isinstance(o, Event) and o.source == CAL_SOURCE]
    if not (tasks or gone_tasks or events or gone_events):
        return
    with s.no_autoflush:
        handled = set()
        for task in tasks:
            if not task.uid:
                task.uid = new_uid()
            handled.add(task.uid)
            _mirror(s, task, calendar_event(s, task) if task not in s.new else None)
        for task in gone_tasks:
            handled.add(task.uid)
            ev = calendar_event(s, task)
            if ev is not None and ev not in s.deleted:
                s.delete(ev)
        for ev in events:  # marked done / reopened in the calendar or on Telegram
            if ev.external_id in handled or not inspect(ev).attrs.done.history.has_changes():
                continue
            task = task_for_event(s, ev)
            if task is not None and bool(task.done) != bool(ev.done):
                task.done, task.done_at = bool(ev.done), (svc.now() if ev.done else None)
        for ev in gone_events:  # calendar entry deleted: the task keeps going, without a deadline
            if ev.external_id in handled:
                continue
            task = task_for_event(s, ev)
            if task is not None and task not in s.deleted:
                task.deadline = None


def sync_calendar(s: Session) -> int:
    """Repair the calendar entries of all tasks (after a restore, and at start-up). Returns changes made."""
    by_uid: dict[str, list[Event]] = {}
    for ev in s.scalars(select(Event).where(Event.source == CAL_SOURCE)):
        by_uid.setdefault(ev.external_id, []).append(ev)
    for task in s.scalars(select(TodoTask).where(TodoTask.deadline.is_not(None))):
        evs = by_uid.pop(task.uid, [])
        for extra in evs[1:]:
            s.delete(extra)
        _mirror(s, task, evs[0] if evs else None)
    for evs in by_uid.values():
        for ev in evs:
            s.delete(ev)
    changes = len(s.new) + len(s.deleted) + sum(1 for o in s.dirty if s.is_modified(o))
    s.commit()
    return changes
