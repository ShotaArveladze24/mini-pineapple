"""Changes to saved PDFs: rotate, reorder, delete and add pages, merge documents, make them lighter, import PDFs.

DocScan PDFs hold one JPEG per page. Rotating, reordering, deleting, adding and merging only rearrange the pages
(pypdf), so the pictures are never re-compressed and lose nothing; only "make lighter" re-encodes them.
Imported PDFs can hold anything (text, drawings, pictures): Ghostscript makes them lighter and keeps the text as
text; pdftoppm draws their thumbnails. Without those programs, pypdf re-encodes their pictures and the thumbnails
are a plain sheet.
"""

from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter

import scan

GS = shutil.which("gs") or shutil.which("gswin64c")
PDFTOPPM = shutil.which("pdftoppm")
# Picture resolution of imported PDFs after "make lighter" (dots per inch), and Ghostscript's JPEG factor
SHRINK = {"small": (100, 1.0), "medium": (150, 0.6), "high": (200, 0.3)}
LOOKS = ("keep", "gray")  # what an imported PDF may become (black & white only suits photos of documents)


class EditError(ValueError):
    pass


def reader(pdf: Path | bytes) -> PdfReader:
    """A PdfReader; PDFs locked with an empty password (common for bank statements) are opened."""
    try:
        r = PdfReader(io.BytesIO(pdf) if isinstance(pdf, bytes) else pdf)
        if r.is_encrypted and not r.decrypt(""):
            raise EditError("encrypted")
        if not r.pages:
            raise EditError("bad_pdf")
        return r
    except EditError:
        raise
    except Exception as e:
        raise EditError("bad_pdf") from e


def _is_picture_page(page) -> bool:
    """True for a DocScan page: one picture and nothing else."""
    try:
        contents = page.get_contents()
        return len(page.images) == 1 and contents is not None and len(contents.get_data()) < 400
    except Exception:  # noqa: BLE001
        return False


def is_scan(pdf: Path | bytes) -> bool:
    return all(_is_picture_page(p) for p in reader(pdf).pages)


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
    return len(reader(pdf).pages)


def page_image(pdf: Path | bytes, n: int) -> Image.Image:
    """The picture of page n (counted from 0), the way the page shows it."""
    pages = reader(pdf).pages
    if not 0 <= n < len(pages):
        raise EditError("no such page")
    page = pages[n]
    images = page.images
    if not images:
        raise EditError("page without a picture")
    image = images[0].image
    image.load()
    rotation = _rotation(page)
    return image.rotate(-rotation, expand=True) if rotation else image


def _render(pdf: Path | bytes, n: int, size: int) -> Image.Image | None:
    """Page n drawn by pdftoppm (any PDF: text, drawings, pictures), or None without it."""
    if not PDFTOPPM:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "in.pdf"
        src.write_bytes(pdf if isinstance(pdf, bytes) else Path(pdf).read_bytes())
        try:
            subprocess.run([PDFTOPPM, "-q", "-jpeg", "-f", str(n + 1), "-l", str(n + 1), "-scale-to", str(size),
                            "-singlefile", str(src), str(Path(tmp) / "out")], check=True, timeout=60,
                           capture_output=True)
            image = Image.open(Path(tmp) / "out.jpg")
            image.load()
            return image
        except (OSError, subprocess.SubprocessError):
            return None


def _blank_sheet(n: int, size: int) -> Image.Image:
    image = Image.new("RGB", (round(size / 1.414), size), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, image.width - 1, image.height - 1], outline=(180, 180, 180), width=2)
    draw.text((image.width // 2, image.height // 2), f"PDF · {n + 1}", fill=(120, 120, 120), anchor="mm")
    return image


def thumbnail(pdf: Path | bytes, n: int = 0, size: int = 360) -> bytes:
    pages = reader(pdf).pages
    if not 0 <= n < len(pages):
        raise EditError("no such page")
    image = page_image(pdf, n) if _is_picture_page(pages[n]) else (_render(pdf, n, size) or _blank_sheet(n, size))
    return scan.thumbnail(scan.Page(image, False), size)


def rearrange(pdf: Path, order: list[dict], meta: dict) -> bytes:
    """order: the pages to keep, in their new order, as {"n": page number from 0, "rotate": extra degrees}."""
    source = reader(pdf).pages
    if not order:
        raise EditError("a document needs at least one page")
    writer = PdfWriter()
    for item in order[:500]:
        n, turn = int(item.get("n", -1)), int(item.get("rotate", 0)) % 360
        if not 0 <= n < len(source) or turn % 90:
            raise EditError("bad page list")
        page = writer.add_page(source[n])
        if turn:
            page.rotate(turn)
    return _bytes(writer, meta)


def combine(pdfs: list[Path | bytes], meta: dict) -> bytes:
    """All the pages of the given PDFs, one after the other."""
    writer = PdfWriter()
    for pdf in pdfs:
        for page in reader(pdf).pages:
            writer.add_page(page)
    if not writer.pages:
        raise EditError("nothing to combine")
    return _bytes(writer, meta)


def recompress(pdf: Path, quality: str, mode: str, meta: dict) -> bytes:
    """Re-encodes every page at the given quality; mode "keep", "gray" or "bw" (a colour page can't come back).
    PDFs that are not only photos of pages (imported ones) go through shrink(), which keeps their text."""
    if quality not in scan.QUALITY or mode not in ("keep", "gray", "bw"):
        raise EditError("bad options")
    if not is_scan(pdf):
        return shrink(Path(pdf).read_bytes(), quality, "keep" if mode == "keep" else "gray", meta)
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


def _lossless(pdf: bytes) -> bytes:
    """The same pages, with repeated objects stored once and page contents compressed."""
    writer = PdfWriter(clone_from=reader(pdf))
    for page in writer.pages:
        try:
            page.compress_content_streams()
        except Exception:  # noqa: BLE001, S112 - a page that can't be compressed stays as it is
            continue
    writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _ghostscript(pdf: bytes, quality: str, mode: str) -> bytes | None:
    dpi, qfactor = SHRINK[quality]
    image_dict = f"<< /QFactor {qfactor} /Blend 1 /HSamples [2 1 1 2] /VSamples [2 1 1 2] >>"
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = Path(tmp) / "in.pdf", Path(tmp) / "out.pdf"
        src.write_bytes(pdf)
        cmd = [GS, "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.6",
               "-dPDFSETTINGS=/ebook", "-dDetectDuplicateImages=true", "-dAutoRotatePages=/None",
               "-dDownsampleColorImages=true", "-dDownsampleGrayImages=true", "-dDownsampleMonoImages=true",
               f"-dColorImageResolution={dpi}", f"-dGrayImageResolution={dpi}", f"-dMonoImageResolution={dpi * 2}",
               "-dColorImageDownsampleThreshold=1.2", "-dGrayImageDownsampleThreshold=1.2",
               f"-sOutputFile={dst}"]
        if mode == "gray":
            cmd += ["-sColorConversionStrategy=Gray", "-dProcessColorModel=/DeviceGray"]
        params = (f"<< /AutoFilterColorImages false /ColorImageFilter /DCTEncode /ColorImageDict {image_dict} "
                  f"/AutoFilterGrayImages false /GrayImageFilter /DCTEncode /GrayImageDict {image_dict} >> "
                  "setdistillerparams")
        cmd += ["-c", params, "-f", str(src)]
        try:
            subprocess.run(cmd, check=True, timeout=240, capture_output=True)
            out = dst.read_bytes()
            reader(out)  # a readable result, or none
            return out
        except (OSError, subprocess.SubprocessError, EditError):
            return None


def _pictures(pdf: bytes, quality: str, mode: str) -> bytes:
    """Without Ghostscript: re-encode the larger pictures inside the PDF, keeping everything else."""
    long_side, jpeg_quality = scan.QUALITY[quality]
    writer = PdfWriter(clone_from=reader(pdf))
    for page in writer.pages:
        try:
            images = list(page.images)
        except Exception:  # noqa: BLE001, S112
            continue
        for picture in images:
            try:
                image = picture.image
                if image.mode in ("1", "P", "RGBA", "LA") or max(image.size) < 300:
                    continue  # line art, transparency and small logos: left alone
                image = image.convert("L" if mode == "gray" else ("L" if image.mode == "L" else "RGB"))
                picture.replace(scan.fit(image, long_side), quality=jpeg_quality)
            except Exception:  # noqa: BLE001, S112 - a picture that can't be re-encoded stays as it is
                continue
    out = io.BytesIO()
    writer.write(out)
    return _lossless(out.getvalue())


def shrink(pdf: bytes, quality: str, mode: str, meta: dict) -> bytes:
    """Makes any PDF lighter. quality "keep" = only lossless savings; mode "keep" or "gray".
    Never returns something heavier than the lossless version."""
    if quality not in ("keep", *SHRINK) or mode not in LOOKS:
        raise EditError("bad options")
    best = _lossless(pdf)
    if quality != "keep" or mode != "keep":
        q = "medium" if quality == "keep" else quality
        smaller = (_ghostscript(pdf, q, mode) if GS else None) or _pictures(pdf, q, mode)
        if len(smaller) < len(best) or mode == "gray":
            best = smaller
    return _bytes(PdfWriter(clone_from=reader(best)), meta)
