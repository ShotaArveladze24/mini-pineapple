"""Turns photos of documents into a compact PDF.

For each photo: turn it upright (EXIF), find the sheet of paper and straighten it (OpenCV, if installed), apply the
chosen look (colour, grey, black & white), resize it to an A4-like page at the chosen quality and JPEG-compress it.
The pages become one PDF, with title, tags, notes and position in its metadata.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import datetime

from PIL import ExifTags, Image, ImageFilter, ImageOps

try:  # iPhone photos
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:  # pragma: no cover
    pass

try:
    import cv2
    import numpy as np
except ImportError:  # pragma: no cover - the app still works, without edge detection
    cv2 = None
    np = None

A4_LONG_INCHES = 11.69

# long side of the page in pixels (A4 at about 100 / 150 / 200 dpi) and JPEG quality
QUALITY = {
    "small": (1170, 50),
    "medium": (1754, 65),
    "high": (2339, 80),
}
MODES = ("color", "gray", "bw")
MAX_PIXELS = 60_000_000

Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class ScanError(ValueError):
    pass


@dataclass
class Page:
    image: Image.Image
    cropped: bool


def has_opencv() -> bool:
    return cv2 is not None


def open_photo(data: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception as e:
        raise ScanError("not an image") from e
    if image.width * image.height > MAX_PIXELS:
        raise ScanError("image too large")
    return image


def _gps_value(values, ref) -> float | None:
    try:
        d, m, s = (float(v) for v in values)
    except (TypeError, ValueError):
        return None
    value = d + m / 60 + s / 3600
    return -value if ref in ("S", "W") else value


def photo_info(image: Image.Image) -> dict:
    """Date and GPS position stored by the camera, when there are any."""
    info: dict = {}
    try:
        exif = image.getexif()
    except Exception:  # noqa: BLE001 - broken EXIF is common and never fatal
        return info
    when = exif.get(0x0132)  # DateTime
    try:
        ifd = exif.get_ifd(ExifTags.IFD.Exif)
        when = ifd.get(0x9003) or when  # DateTimeOriginal
    except Exception:  # noqa: BLE001, S110 - broken EXIF is common and never fatal
        pass
    if isinstance(when, str):
        try:
            info["taken_at"] = datetime.strptime(when.strip(), "%Y:%m:%d %H:%M:%S")
        except ValueError:
            pass
    try:
        gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    except Exception:  # noqa: BLE001 - broken EXIF is common and never fatal
        gps = None
    if gps:
        lat = _gps_value(gps.get(2), gps.get(1))
        lon = _gps_value(gps.get(4), gps.get(3))
        if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180 and (lat or lon):
            info["lat"], info["lon"] = round(lat, 6), round(lon, 6)
    return info


def _order_corners(pts):
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], dtype="float32")


def find_page(image: Image.Image):
    """Corners of the sheet of paper (top-left, top-right, bottom-right, bottom-left) in image pixels, or None."""
    if cv2 is None:
        return None
    rgb = np.asarray(image.convert("RGB"))
    scale = 800 / max(rgb.shape[:2])
    small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else rgb
    scale = min(scale, 1.0)
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    area_total = gray.shape[0] * gray.shape[1]
    for low, high in ((30, 100), (50, 150), (75, 200)):
        edges = cv2.Canny(gray, low, high)
        edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=2)
        contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
            hull = cv2.convexHull(contour)
            approx = cv2.approxPolyDP(hull, 0.02 * cv2.arcLength(hull, True), True)
            area = cv2.contourArea(approx)
            if len(approx) == 4 and 0.2 * area_total < area < 0.995 * area_total:
                return _order_corners(approx.reshape(4, 2).astype("float32") / scale)
    return None


def straighten(image: Image.Image, corners) -> Image.Image:
    tl, tr, br, bl = corners
    width = int(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)))
    height = int(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))
    if width < 100 or height < 100:
        return image
    target = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype="float32")
    matrix = cv2.getPerspectiveTransform(corners, target)
    warped = cv2.warpPerspective(np.asarray(image.convert("RGB")), matrix, (width, height), flags=cv2.INTER_CUBIC)
    return Image.fromarray(warped)


def apply_mode(image: Image.Image, mode: str) -> Image.Image:
    if mode == "color":
        return ImageOps.autocontrast(image.convert("RGB"), cutoff=0.5)
    gray = ImageOps.autocontrast(image.convert("L"), cutoff=1)
    if mode == "gray":
        return gray
    # black & white: even out shadows, then a clean threshold (kept 8-bit so JPEG compresses it well)
    if cv2 is not None:
        arr = np.asarray(gray)
        block = max(15, (min(arr.shape) // 30) | 1)
        bw = cv2.adaptiveThreshold(arr, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, block, 15)
        return Image.fromarray(bw).filter(ImageFilter.MedianFilter(3))
    background = gray.filter(ImageFilter.GaussianBlur(25))
    arr = [min(255, int(p * 235 / max(b, 1))) for p, b in zip(gray.getdata(), background.getdata())]
    flat = Image.new("L", gray.size)
    flat.putdata(arr)
    return flat.point(lambda v: 255 if v > 170 else 0)


def fit(image: Image.Image, long_side: int) -> Image.Image:
    scale = long_side / max(image.size)
    if scale < 1:
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.LANCZOS)
    return image


def detect(data: bytes) -> dict:
    """Where the sheet is in the photo (as the phone shows it): corners as fractions of width and height, or None."""
    image = ImageOps.exif_transpose(open_photo(data))
    probe = fit(image, 1200)
    corners = find_page(probe)
    return {"width": image.width, "height": image.height,
            "corners": None if corners is None else
            [[round(float(x) / probe.width, 4), round(float(y) / probe.height, 4)] for x, y in corners]}


def _manual_corners(corners, image: Image.Image):
    try:
        pts = [(float(x), float(y)) for x, y in corners]
    except (TypeError, ValueError) as e:
        raise ScanError("bad corners") from e
    if len(pts) != 4 or not all(-0.01 <= v <= 1.01 for p in pts for v in p):
        raise ScanError("bad corners")
    return _order_corners(np.array([[min(max(x, 0), 1) * (image.width - 1), min(max(y, 0), 1) * (image.height - 1)]
                                    for x, y in pts], dtype="float32"))


def process(data: bytes, mode: str = "gray", quality: str = "medium", crop: bool = True, rotate: int = 0,
            corners=None) -> Page:
    """corners: four [x, y] fractions chosen by hand (top-left, top-right, bottom-right, bottom-left), else automatic."""
    if mode not in MODES or quality not in QUALITY:
        raise ScanError("bad options")
    image = ImageOps.exif_transpose(open_photo(data))
    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    cropped = False
    if corners is not None and cv2 is not None:
        image = straighten(image, _manual_corners(corners, image))
        cropped = True
    elif crop:
        probe = fit(image, 2400)
        corners = find_page(probe)
        if corners is not None:
            image = straighten(image, corners * (max(image.size) / max(probe.size)))
            cropped = True
    if rotate % 360:
        image = image.rotate(-(rotate % 360), expand=True)
    image = fit(image, QUALITY[quality][0] * 2 if mode == "bw" else QUALITY[quality][0])
    image = apply_mode(image, mode)
    image = fit(image, QUALITY[quality][0])
    return Page(image=image, cropped=cropped)


def make_pdf(pages: list[Page], quality: str = "medium", title: str = "", tags: list[str] | None = None,
             notes: str = "", position: str = "", when: datetime | None = None) -> bytes:
    if not pages:
        raise ScanError("no pages")
    jpeg_quality = QUALITY[quality][1]
    # every page is sized like A4: its long side is 11.69 inches
    resolution = max(max(p.image.size) for p in pages) / A4_LONG_INCHES
    images = [p.image for p in pages]
    keywords = ", ".join((tags or []) + ([position] if position else []))
    out = io.BytesIO()
    when = when or datetime.now()
    images[0].save(
        out, "PDF", save_all=True, append_images=images[1:], resolution=resolution, quality=jpeg_quality,
        optimize=True, title=title or when.strftime("%Y-%m-%d %H:%M"), subject=notes, keywords=keywords,
        author="Pineapple DocScan", creator="Pineapple DocScan", producer="Pineapple DocScan",
    )
    return out.getvalue()


def thumbnail(page: Page, size: int = 360) -> bytes:
    image = page.image.copy()
    image.thumbnail((size, size))
    out = io.BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=70)
    return out.getvalue()
