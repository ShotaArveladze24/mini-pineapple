"""Pineapple DocScan: photos of documents → compact, searchable PDFs, kept on this Pi.

    python app.py <app folder> [port]      (the folder holds .env and data/; default port 8010)

Behind Pineapple Hub: when <app folder>/.env has HUB_SECRET (the hub writes it), only requests carrying it in
X-Hub-Secret are answered, and documents belong to the hub person (X-Hub-User). Without it, everything belongs to
one local user (for testing on a PC).
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import re
import sys
import threading
import traceback
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

import edit
import scan
from store import Store, clean_tags, filename_for

HERE = Path(__file__).resolve().parent
MAX_FILES = 30
MAX_FILE_BYTES = 30 * 1024 * 1024
MAX_PDF_BYTES = 60 * 1024 * 1024
LOG_BYTES = 512 * 1024  # data/errors.log is kept small: the previous half is in errors.log.1
WORK = threading.Semaphore(1)  # one document at a time: the Pi has other apps to run


def read_secret(app_dir: Path) -> str:
    try:
        for line in (app_dir / ".env").read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() == "HUB_SECRET":
                return value.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _number(value, low, high):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return round(value, 6) if low <= value <= high else None


def create_app(app_dir: Path) -> FastAPI:
    app_dir = Path(app_dir)
    store = Store(app_dir / "data")
    secret_cache = {"mtime": None, "value": ""}
    app = FastAPI(title="Pineapple DocScan", docs_url=None, redoc_url=None, openapi_url=None)

    def secret() -> str:
        try:
            mtime = (app_dir / ".env").stat().st_mtime
        except OSError:
            mtime = None
        if mtime != secret_cache["mtime"]:
            secret_cache.update(mtime=mtime, value=read_secret(app_dir))
        return secret_cache["value"]

    @app.middleware("http")
    async def hub_gate(request: Request, call_next):
        expected = secret()
        if expected:
            if not hmac.compare_digest(request.headers.get("x-hub-secret", "").encode(), expected.encode()):
                return Response("Open this app from Pineapple Hub.", 403, {"X-Hub-Required": "1"})
            user = request.headers.get("x-hub-user", "")
            if not re.fullmatch(r"\d{1,20}", user):
                return Response("Missing hub user.", 403)
            request.state.owner = f"tg-{user}"
        else:
            request.state.owner = "local"
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def owner(request: Request) -> str:
        return request.state.owner

    def log_error(request: Request, text: str) -> None:
        """Problems go to data/errors.log (the service's own output is not always readable on the Pi)."""
        path = app_dir / "data" / "errors.log"
        try:
            if path.exists() and path.stat().st_size > LOG_BYTES:
                os.replace(path, path.with_suffix(".log.1"))
            who = getattr(request.state, "owner", "?")
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"{datetime.now().isoformat(timespec='seconds')} {who} {request.method} {request.url.path} "
                        f"{text.strip()[:4000]}\n")
        except OSError:
            pass

    def doc_or_404(request: Request, doc_id: int) -> dict:
        doc = store.get(owner(request), doc_id)
        if not doc:
            raise HTTPException(404, "not found")
        return doc

    def version() -> str:
        """Changes whenever the page's files change, so phones never keep running an old script."""
        digest = hashlib.sha256()
        for name in ("index.html", "app.js", "style.css"):
            digest.update((HERE / "static" / name).read_bytes())
        return digest.hexdigest()[:12]

    @app.get("/")
    def index():
        v = version()
        page = (HERE / "static" / "index.html").read_text(encoding="utf-8")
        page = page.replace('/static/app.js"', f'/static/app.js?v={v}"').replace('/static/style.css"',
                                                                                f'/static/style.css?v={v}"')
        return Response(page, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})

    @app.get("/api/info")
    def info(request: Request):
        return {"opencv": scan.has_opencv(), "qualities": list(scan.QUALITY), "modes": list(scan.MODES),
                "max_files": MAX_FILES, "version": version()}

    def received(request: Request, files, expected: str) -> list:
        """The uploaded files, checked against what the page says it sent (their sizes, as JSON)."""
        try:
            sizes = [int(n) for n in json.loads(expected or "[]")]
        except (ValueError, TypeError):
            sizes = []
        files = [f for f in (files or []) if not isinstance(f, str)]
        if not files:
            detail = (f"0 files arrived ({request.headers.get('content-length', '?')} bytes sent"
                      + (f", {len(sizes)} expected" if sizes else "") + ")")
            raise HTTPException(400, {"error": "no_files_received", "detail": detail})
        got = [f.size for f in files]
        for i, size in enumerate(got):
            if not size:
                raise HTTPException(400, {"error": f"file_empty:{i + 1}", "detail": f"sizes arrived {got}, sent {sizes}"})
        if sizes and (len(sizes) != len(got) or any(a != b for a, b in zip(sizes, got))):
            raise HTTPException(400, {"error": "bad_request", "detail": f"sizes arrived {got}, sent {sizes}"})
        return files

    def read_pages(files, rotations, corners, mode, quality, crop, want_info=False):
        """The uploaded photos as finished pages (call inside WORK). Returns (pages, info of the first photo)."""
        if not files or len(files) > MAX_FILES:
            raise HTTPException(400, "too_many_files" if files else "no_files")
        if mode not in scan.MODES or quality not in scan.QUALITY:
            raise HTTPException(400, "bad_options")
        try:
            turns = [int(r) for r in json.loads(rotations or "[]")]
        except (ValueError, TypeError):
            turns = []
        try:
            hand = json.loads(corners or "[]")
            hand = hand if isinstance(hand, list) else []
        except ValueError:
            hand = []
        pages, info = [], {}
        for i, upload in enumerate(files):
            data = upload.file.read(MAX_FILE_BYTES + 1)
            if len(data) > MAX_FILE_BYTES:
                raise HTTPException(413, "file_too_large")
            if i == 0 and want_info:
                try:
                    info = scan.photo_info(scan.open_photo(data))
                except scan.ScanError:
                    info = {}
            try:
                pages.append(scan.process(data, mode, quality, crop, turns[i] if i < len(turns) else 0,
                                          hand[i] if i < len(hand) else None))
            except scan.ScanError as e:
                raise HTTPException(400, f"bad_image:{i + 1}") from e
        return pages, info

    @app.post("/api/detect")
    def detect(request: Request, file: UploadFile = File(...)):  # noqa: B008
        data = file.file.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(413, "file_too_large")
        try:
            with WORK:
                return scan.detect(data)
        except scan.ScanError as e:
            raise HTTPException(400, "bad_image:1") from e

    @app.post("/api/documents")
    def create(request: Request, files: list[UploadFile] | None = File(None), rotations: str = Form("[]"),  # noqa: B008
               corners: str = Form("[]"), mode: str = Form("gray"), quality: str = Form("medium"),
               crop: bool = Form(True), title: str = Form(""), tags: str = Form(""), notes: str = Form(""),
               place: str = Form(""), lat: str = Form(""), lon: str = Form(""), expected: str = Form("")):
        files = received(request, files, expected)
        title, notes, place = title.strip()[:120], notes.strip()[:2000], place.strip()[:120]
        tag_list = clean_tags(tags)
        lat_v, lon_v = _number(lat, -90, 90), _number(lon, -180, 180)
        if lat_v is None or lon_v is None:
            lat_v = lon_v = None
        with WORK:
            pages, info = read_pages(files, rotations, corners, mode, quality, crop, want_info=True)
            taken_at = info.get("taken_at")
            if lat_v is None and "lat" in info:
                lat_v, lon_v = info["lat"], info["lon"]
            when = datetime.now()
            position = place or (f"{lat_v}, {lon_v}" if lat_v is not None else "")
            pdf = scan.make_pdf(pages, quality, title, tag_list, notes, position, when)
            doc = store.add(owner(request), pdf, scan.thumbnail(pages[0]), when=when, title=title, tags=tag_list,
                            notes=notes, place=place, lat=lat_v, lon=lon_v, pages=len(pages), mode=mode,
                            quality=quality, taken_at=taken_at)
        doc["cropped"] = sum(p.cropped for p in pages)
        return doc

    @app.get("/api/documents")
    def documents(request: Request, q: str = "", tag: str = ""):
        return store.list(owner(request), q.strip()[:100], tag.strip()[:40])

    @app.get("/api/tags")
    def tags(request: Request):
        return store.tags(owner(request))

    def _download_name(doc):
        return f"attachment; filename=\"{doc['filename']}\"; filename*=UTF-8''{quote(doc['filename'])}"

    @app.get("/api/documents/{doc_id}/pdf")
    def pdf(request: Request, doc_id: int, download: int = 0):
        doc = doc_or_404(request, doc_id)
        path = store.path(owner(request), doc)
        if not path.exists():
            raise HTTPException(404, "file missing")
        disposition = _download_name(doc) if download else f"inline; filename=\"{doc['filename']}\""
        return FileResponse(path, media_type="application/pdf", headers={"Content-Disposition": disposition})

    @app.get("/api/documents/{doc_id}/thumb")
    def thumb(request: Request, doc_id: int):
        doc_or_404(request, doc_id)
        path = store.thumb_path(doc_id)
        if not path.exists():
            raise HTTPException(404, "no thumbnail")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.patch("/api/documents/{doc_id}")
    async def update(request: Request, doc_id: int):
        if not request.headers.get("content-type", "").startswith("application/json"):
            raise HTTPException(415, "json_required")
        body = await request.json()
        doc = doc_or_404(request, doc_id)
        title = str(body.get("title", doc["title"])).strip()[:120]
        notes = str(body.get("notes", doc["notes"])).strip()[:2000]
        place = str(body.get("place", doc["place"])).strip()[:120]
        tag_list = clean_tags(body.get("tags", doc["tags"]))
        lat, lon = _number(body.get("lat", doc["lat"]), -90, 90), _number(body.get("lon", doc["lon"]), -180, 180)
        if lat is None or lon is None:
            lat = lon = None
        who = owner(request)
        old_path = store.path(who, doc)
        filename = doc["filename"]
        if title != doc["title"]:  # the title is part of the file name: keep the original timestamp
            when = datetime.fromisoformat(doc["created"])
            filename = store.free_name(who, filename_for(when, title))
        position = place or (f"{lat}, {lon}" if lat is not None else "")
        size = _rewrite_metadata(old_path, store.owner_dir(who) / filename, title, tag_list, notes, position)
        updated = store.update(who, doc_id, title=title, tags=tag_list, notes=notes, place=place, lat=lat, lon=lon,
                               filename=filename)
        if size:
            store.set_size(doc_id, size)
            updated["size"] = size
        return updated

    @app.delete("/api/documents/{doc_id}")
    def delete(request: Request, doc_id: int):
        if not store.delete(owner(request), doc_id):
            raise HTTPException(404, "not found")
        return {"ok": True}

    @app.get("/api/zip")
    def zip_download(request: Request, ids: str = ""):
        who = owner(request)
        wanted = [int(i) for i in re.findall(r"\d+", ids)][:500]
        docs = [d for d in (store.get(who, i) for i in wanted) if d]
        if not docs:
            raise HTTPException(404, "nothing to download")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as z:  # PDFs are compressed already
            for doc in docs:
                path = store.path(who, doc)
                if path.exists():
                    z.write(path, doc["filename"])
        buffer.seek(0)
        name = datetime.now().strftime("documents_%Y-%m-%d_%H-%M-%S.zip")
        return StreamingResponse(buffer, media_type="application/zip",
                                 headers={"Content-Disposition": f'attachment; filename="{name}"'})

    def doc_meta(doc: dict) -> dict:
        position = doc["place"] or (f"{doc['lat']}, {doc['lon']}" if doc["lat"] is not None else "")
        return edit.metadata(doc["title"], doc["tags"], doc["notes"], position, doc["created"][:16].replace("T", " "))

    def replace_file(who: str, doc: dict, pdf: bytes) -> dict:
        path = store.path(who, doc)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(pdf)
        os.replace(tmp, path)
        store.thumb_path(doc["id"]).write_bytes(edit.thumbnail(pdf))
        return store.set_file(who, doc["id"], pages=edit.page_count(pdf), size=len(pdf))

    async def json_body(request: Request) -> dict:
        if not request.headers.get("content-type", "").startswith("application/json"):
            raise HTTPException(415, "json_required")
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(400, "bad_request")
        return body

    @app.get("/api/documents/{doc_id}/pages/{n}/thumb")
    def page_thumb(request: Request, doc_id: int, n: int, size: int = 360):
        doc = doc_or_404(request, doc_id)
        try:
            data = edit.thumbnail(store.path(owner(request), doc), n, min(max(size, 100), 1200))
        except (edit.EditError, OSError) as e:
            raise HTTPException(404, "no such page") from e
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=60"})

    @app.post("/api/documents/{doc_id}/pages")
    async def rearrange(request: Request, doc_id: int):
        """Rotate, reorder and delete pages: {"pages": [{"n": 0, "rotate": 90}, ...]} (n counts from 0)."""
        body = await json_body(request)
        doc = doc_or_404(request, doc_id)
        who = owner(request)
        order = body.get("pages")
        if not isinstance(order, list) or not all(isinstance(p, dict) for p in order):
            raise HTTPException(400, "bad_request")
        with WORK:
            try:
                pdf = edit.rearrange(store.path(who, doc), order, doc_meta(doc))
            except edit.EditError as e:
                raise HTTPException(400, "bad_pages") from e
            return replace_file(who, doc, pdf)

    @app.post("/api/documents/{doc_id}/append")
    def append(request: Request, doc_id: int, files: list[UploadFile] | None = File(None), rotations: str = Form("[]"),  # noqa: B008
               corners: str = Form("[]"), mode: str = Form(""), quality: str = Form(""), crop: bool = Form(True)):
        """Adds new photos as pages at the end."""
        files = received(request, files, "")
        doc = doc_or_404(request, doc_id)
        who = owner(request)
        mode = mode or (doc["mode"] if doc["mode"] in scan.MODES else "color")
        quality = quality or (doc["quality"] if doc["quality"] in scan.QUALITY else "medium")
        with WORK:
            pages, _ = read_pages(files, rotations, corners, mode, quality, crop)
            extra = scan.make_pdf(pages, quality)
            pdf = edit.combine([store.path(who, doc), extra], doc_meta(doc))
            return replace_file(who, doc, pdf)

    @app.post("/api/documents/{doc_id}/compress")
    async def compress(request: Request, doc_id: int):
        """Makes the document lighter: {"quality": "small"|"medium"|"high", "mode": "keep"|"gray"|"bw"}."""
        body = await json_body(request)
        doc = doc_or_404(request, doc_id)
        who = owner(request)
        quality, mode = str(body.get("quality", "small")), str(body.get("mode", "keep"))
        if mode == "keep" and quality == doc["quality"]:  # nothing to gain, and every pass costs a little sharpness
            return doc | {"before": doc["size"], "unchanged": True}
        with WORK:
            try:
                pdf = edit.recompress(store.path(who, doc), quality, mode, doc_meta(doc))
            except edit.EditError as e:
                raise HTTPException(400, "bad_options") from e
            if mode == "keep" and len(pdf) >= doc["size"]:  # already as light as that: keep the original
                return doc | {"before": doc["size"], "unchanged": True}
            replace_file(who, doc, pdf)
            return store.set_look(who, doc_id, quality=quality, mode=doc["mode"] if mode == "keep" else mode) | {
                "before": doc["size"], "unchanged": False}

    @app.post("/api/merge")
    async def merge(request: Request):
        """One new document with all the pages of the chosen ones, in the given order: {"ids": [...], "title": ""}.
        The originals stay (delete them yourself if you no longer want them)."""
        body = await json_body(request)
        who = owner(request)
        ids = body.get("ids") if isinstance(body.get("ids"), list) else []
        docs = [store.get(who, int(i)) for i in ids[:100] if str(i).isdigit()]
        docs = [d for d in docs if d]
        if len(docs) < 2:
            raise HTTPException(400, "merge_needs_two")
        title = str(body.get("title") or docs[0]["title"]).strip()[:120]
        tags = clean_tags([t for d in docs for t in d["tags"]])
        notes = "\n".join(d["notes"] for d in docs if d["notes"])[:2000]
        first = docs[0]
        with WORK:
            when = datetime.now()
            meta = edit.metadata(title, tags, notes, first["place"], when.strftime("%Y-%m-%d %H:%M"))
            pdf = edit.combine([store.path(who, d) for d in docs], meta)
            return store.add(who, pdf, edit.thumbnail(pdf), when=when, title=title, tags=tags, notes=notes,
                             place=first["place"], lat=first["lat"], lon=first["lon"], pages=edit.page_count(pdf),
                             mode=first["mode"], quality=first["quality"], taken_at=None)

    @app.post("/api/import")
    def import_pdfs(request: Request, files: list[UploadFile] | None = File(None), quality: str = Form("medium"),  # noqa: B008
                    mode: str = Form("keep"), title: str = Form(""), tags: str = Form(""), notes: str = Form(""),
                    place: str = Form(""), expected: str = Form("")):
        """Existing PDFs → one document, in the given order, made lighter: quality "keep" (only join them),
        "small", "medium" or "high"; mode "keep" or "gray"."""
        if quality not in ("keep", *edit.SHRINK) or mode not in edit.LOOKS:
            raise HTTPException(400, "bad_options")
        files = received(request, files, expected)
        if len(files) > MAX_FILES:
            raise HTTPException(400, "too_many_files" if files else "no_files")
        title, notes, place = title.strip()[:120], notes.strip()[:2000], place.strip()[:120]
        tag_list = clean_tags(tags)
        pdfs = []
        for i, upload in enumerate(files):
            data = upload.file.read(MAX_PDF_BYTES + 1)
            if len(data) > MAX_PDF_BYTES:
                raise HTTPException(413, "pdf_too_large")
            try:
                edit.reader(data)
            except edit.EditError as e:
                raise HTTPException(400, f"{e}:{i + 1}") from e
            pdfs.append(data)
        with WORK:
            when = datetime.now()
            meta = edit.metadata(title, tag_list, notes, place, when.strftime("%Y-%m-%d %H:%M"))
            try:
                pdf = edit.shrink(edit.combine(pdfs, meta), quality, mode, meta)
            except edit.EditError as e:
                raise HTTPException(400, "bad_pdf:1") from e
            doc = store.add(owner(request), pdf, edit.thumbnail(pdf), when=when, title=title, tags=tag_list,
                            notes=notes, place=place, lat=None, lon=None, pages=edit.page_count(pdf),
                            mode="gray" if mode == "gray" else "color",
                            quality="original" if quality == "keep" else quality, taken_at=None)
        return doc | {"before": sum(len(p) for p in pdfs), "files": len(pdfs)}

    @app.post("/api/log")
    async def client_log(request: Request):
        """The page reports what went wrong on the phone (an upload that never arrived, an odd answer)."""
        body = await request.body()
        log_error(request, "browser: " + body[:2000].decode("utf-8", "replace").replace("\n", " "))
        return {"ok": True}

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        body = exc.detail if isinstance(exc.detail, dict) else {"error": exc.detail}
        if exc.status_code >= 400 and exc.status_code != 404:
            log_error(request, f"{exc.status_code} {body} ua={request.headers.get('user-agent', '')[:150]}")
        return JSONResponse(body, exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def bad_request(request: Request, exc: RequestValidationError):
        problems = "; ".join(f"{'.'.join(str(x) for x in e.get('loc', ()))}: {e.get('msg', '')}" for e in exc.errors())
        log_error(request, f"422 {problems} ({request.headers.get('content-length', '?')} bytes, "
                           f"ua={request.headers.get('user-agent', '')[:150]})")
        return JSONResponse({"error": "bad_request", "detail": problems[:300]}, 422)

    @app.exception_handler(Exception)
    async def crash(request: Request, exc: Exception):
        log_error(request, "".join(traceback.format_exception(exc)).replace("\n", " | "))
        return JSONResponse({"error": "server", "detail": f"{type(exc).__name__}: {str(exc)[:200]}"}, 500)

    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    return app


def _rewrite_metadata(old_path: Path, new_path: Path, title, tags, notes, position) -> int | None:
    """Writes the new title/tags/notes/position into the PDF (and renames it). Returns the new size."""
    from pypdf import PdfReader, PdfWriter

    if not old_path.exists():
        return None
    writer = PdfWriter(clone_from=PdfReader(old_path))
    writer.add_metadata(edit.metadata(title, tags, notes, position, old_path.stem[:19].replace("_", " ")))
    tmp = new_path.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        writer.write(f)
    os.replace(tmp, new_path)
    if new_path != old_path:
        old_path.unlink(missing_ok=True)
    return new_path.stat().st_size


if __name__ == "__main__":
    import uvicorn

    folder = Path(sys.argv[1] if len(sys.argv) > 1 else HERE).resolve()
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8010
    uvicorn.run(create_app(folder), host="127.0.0.1", port=port, log_level="warning", proxy_headers=False)
