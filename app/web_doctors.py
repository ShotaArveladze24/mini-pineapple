"""Web routes: list of doctors with contacts, visit log and next visits (linked to the Calendar)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request

from . import doctors as dr
from . import services as svc
from .i18n import t
from .models import Doctor, Event
from .web import DB, get_or_404, go, render

router = APIRouter(prefix="/doctors")


def _fields(name, specialty, phone, email, website, address, notes) -> dict:
    return dict(name=name, specialty=specialty, phone=phone, email=email, website=website, address=address, notes=notes)


def _save(s, doctor, fields) -> Doctor:
    try:
        return dr.save_doctor(s, doctor, **fields)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.get("")
def doctors_page(request: Request, s: DB, q: str = ""):
    now = svc.now()
    items = [(d, dr.next_visits(d, now), dr.past_visits(d, now)) for d in dr.list_doctors(s, q)]
    return render(request, "doctors.html", active="doctors", items=items, q=q, tel=dr.tel_link, now=now)


@router.post("")
def doctors_add(
    s: DB,
    name: Annotated[str, Form()],
    specialty: Annotated[str, Form()] = "",
    phone: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    website: Annotated[str, Form()] = "",
    address: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
):
    d = _save(s, None, _fields(name, specialty, phone, email, website, address, notes))
    return go(f"/doctors/{d.id}")


@router.get("/{did}")
def doctor_page(request: Request, s: DB, did: int):
    d = get_or_404(s, Doctor, did)
    now = svc.now()
    return render(request, "doctor.html", active="doctor", d=d, upcoming=dr.next_visits(d, now),
                  past=dr.past_visits(d, now), linkable=dr.linkable_events(s), tel=dr.tel_link, now=now,
                  default_when=now.replace(minute=0, second=0, microsecond=0).isoformat(timespec="minutes"))


@router.post("/{did}")
def doctor_update(
    s: DB,
    did: int,
    name: Annotated[str, Form()],
    specialty: Annotated[str, Form()] = "",
    phone: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    website: Annotated[str, Form()] = "",
    address: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
):
    _save(s, get_or_404(s, Doctor, did), _fields(name, specialty, phone, email, website, address, notes))
    return go(f"/doctors/{did}")


@router.post("/{did}/delete")
def doctor_delete(s: DB, did: int):
    dr.delete_doctor(s, get_or_404(s, Doctor, did))
    return go("/doctors")


@router.post("/{did}/visits")
def visit_add(
    s: DB,
    did: int,
    when: Annotated[str, Form()],
    title: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
    outcome: Annotated[str, Form()] = "",
    remind: Annotated[int, Form()] = 1440,
):
    d = get_or_404(s, Doctor, did)
    try:
        at = datetime.fromisoformat(when)
    except ValueError:
        raise HTTPException(400, t("Invalid date/time"))
    ev = dr.add_visit(s, d, at, title=title, notes=notes, outcome=outcome,
                      remind=remind if remind in svc.REMIND_OPTIONS else 1440)
    return go(f"/doctors/{did}#v{ev.id}")


@router.post("/{did}/link")
def visit_link(s: DB, did: int, event_id: Annotated[int, Form()]):
    d = get_or_404(s, Doctor, did)
    dr.link(s, d, get_or_404(s, Event, event_id))
    return go(f"/doctors/{did}#v{event_id}")


@router.post("/visits/{eid}/outcome")
def visit_outcome(s: DB, eid: int, outcome: Annotated[str, Form()] = ""):
    ev = get_or_404(s, Event, eid)
    ev.outcome = outcome.strip()
    s.commit()
    return go(f"/doctors/{ev.doctor_id}#v{ev.id}" if ev.doctor_id else "/events")


@router.post("/visits/{eid}/unlink")
def visit_unlink(s: DB, eid: int):
    ev = get_or_404(s, Event, eid)
    did, ev.doctor_id = ev.doctor_id, None
    s.commit()
    return go(f"/doctors/{did}" if did else "/events")
