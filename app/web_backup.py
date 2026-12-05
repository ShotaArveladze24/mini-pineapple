"""Web routes: local backups (list, back up now, download, upload, restore, delete)."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from . import backup
from .i18n import t
from .web import go, render

router = APIRouter(prefix="/backups")


@router.get("")
def backups_page(request: Request):
    return render(request, "backups.html", active="backups", items=backup.list_backups(), st=backup.status())


@router.post("/run")
async def backups_run(kind: Annotated[str, Form()] = "data"):
    try:
        await asyncio.to_thread(backup.make_media_backup if kind == "media" else backup.make_data_backup)
    except OSError as exc:
        raise HTTPException(400, str(exc))
    return go("/backups")


@router.post("/restore")
async def backups_restore(name: Annotated[str, Form()]):
    try:
        await asyncio.to_thread(backup.restore, name)
    except FileNotFoundError:
        raise HTTPException(404)
    except (ValueError, OSError) as exc:
        raise HTTPException(400, str(exc))
    return go("/backups#result")


@router.post("/upload")
async def backups_upload(file: Annotated[UploadFile, File()]):
    try:
        name = await asyncio.to_thread(backup.save_upload, file.file, file.filename or "")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return go(f"/backups#{name}")


@router.get("/file/{name}")
def backups_download(name: str):
    try:
        path = backup.backup_path(name)
    except FileNotFoundError:
        raise HTTPException(404)
    return FileResponse(path, filename=name, media_type="application/octet-stream")


@router.post("/delete")
def backups_delete(name: Annotated[str, Form()]):
    try:
        backup.backup_path(name).unlink()
    except FileNotFoundError:
        raise HTTPException(404, t("Not found"))
    return go("/backups")
