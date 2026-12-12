"""Changes to saved PDFs: rotate, reorder, delete and add pages, merge documents, make them lighter.

DocScan PDFs hold one JPEG per page. Rotating, reordering, deleting, adding and merging only rearrange the pages
(pypdf), so the pictures are never re-compressed and lose nothing; only "make lighter" re-encodes them.
"""

from __future__ import annotations

import io
from pathlib import Path

import scan
from PIL import Image
from pypdf import PdfReader, PdfWriter


class EditError(ValueError):
    pass


def metadata(title: str, tags: list[str], notes: str, position: str, fallback_title: str = "") -> dict:
    return {
        "/Title": title or fallback_title,
        "/Subject": notes,
        "/Keywords": ", ".join(tags + ([position] if position else [])),
        "/Author": "Pineapple DocScan",
        "/Creator": "Pineapple DocScan",
        "/Producer": "Pineapple DocScan",
    }


def _bytes(writer: PdfWriter, meta: dict) -> bytes:
    writer.add_metadata(meta)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _rotation(page) -> int:
    return int(page.get("/Rotate", 0) or 0) % 360


def page_count(pdf: Path | bytes) -> int:
    return len(PdfReader(io.BytesIO(pdf) if isinstance(pdf, bytes) else pdf).pages)


def page_image(pdf: Path | bytes, n: int) -> Image.Image:
    """The picture of page n (counted from 0), the way the page shows it."""
    reader = PdfReader(io.BytesIO(pdf) if isinstance(pdf, bytes) else pdf)
    if not 0 <= n < len(reader.pages):
        raise EditError("no such page")
    page = reader.pages[n]
    images = page.images
    if not images:
        raise EditError("page without a picture")
    image = images[0].image
    image.load()
    rotation = _rotation(page)
    return image.rotate(-rotation, expand=True) if rotation else image


def thumbnail(pdf: Path | bytes, n: int = 0, size: int = 360) -> bytes:
    return scan.thumbnail(scan.Page(page_image(pdf, n), False), size)


def rearrange(pdf: Path, order: list[dict], meta: dict) -> bytes:
    """order: the pages to keep, in their new order, as {"n": page number from 0, "rotate": extra degrees}."""
    reader = PdfReader(pdf)
    if not order:
        raise EditError("a document needs at least one page")
    writer = PdfWriter()
    for item in order[:500]:
        n, turn = int(item.get("n", -1)), int(item.get("rotate", 0)) % 360
        if not 0 <= n < len(reader.pages) or turn % 90:
            raise EditError("bad page list")
        page = writer.add_page(reader.pages[n])
        if turn:
            page.rotate(turn)
    return _bytes(writer, meta)


def combine(pdfs: list[Path | bytes], meta: dict) -> bytes:
    """All the pages of the given PDFs, one after the other."""
    writer = PdfWriter()
    for pdf in pdfs:
        for page in PdfReader(io.BytesIO(pdf) if isinstance(pdf, bytes) else pdf).pages:
            writer.add_page(page)
    if not writer.pages:
        raise EditError("nothing to combine")
    return _bytes(writer, meta)


def recompress(pdf: Path, quality: str, mode: str, meta: dict) -> bytes:
    """Re-encodes every page at the given quality; mode "keep", "gray" or "bw" (a colour page can't come back)."""
    if quality not in scan.QUALITY or mode not in ("keep", "gray", "bw"):
        raise EditError("bad options")
    pages = []
    for n in range(page_count(pdf)):
        image = page_image(pdf, n)
        if mode != "keep":
            image = scan.apply_mode(image, mode)
        elif image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        pages.append(scan.Page(scan.fit(image, scan.QUALITY[quality][0]), False))
    out = scan.make_pdf(pages, quality)
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(out)))
    return _bytes(writer, meta)
