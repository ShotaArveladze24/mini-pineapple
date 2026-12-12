import io
import sys
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import scan
from store import clean_tags, filename_for

from app import create_app


def photo(rotated=True, size=(2000, 1500)) -> bytes:
    """A dark desk with a white sheet (A4 proportions, slightly rotated) with some 'text' lines."""
    img = Image.new("RGB", size, (60, 50, 45))
    sheet = Image.new("RGB", (700, 990), "white")
    d = ImageDraw.Draw(sheet)
    for y in range(80, 900, 40):
        d.rectangle((60, y, 640, y + 12), fill=(30, 30, 30))
    sheet = sheet.rotate(8 if rotated else 0, expand=True, fillcolor=(60, 50, 45))
    img.paste(sheet, ((size[0] - sheet.width) // 2, (size[1] - sheet.height) // 2))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=92)
    return out.getvalue()


def test_finds_and_straightens_the_sheet():
    if not scan.has_opencv():
        pytest.skip("opencv not installed")
    page = scan.process(photo(), "gray", "medium", crop=True)
    assert page.cropped
    w, h = page.image.size
    assert 1.3 < h / w < 1.5  # A4-like, not the 4:3 photo
    assert max(page.image.size) <= scan.QUALITY["medium"][0]


def test_without_crop_keeps_the_whole_photo():
    page = scan.process(photo(), "color", "small", crop=False)
    assert not page.cropped
    assert max(page.image.size) == scan.QUALITY["small"][0]
    assert abs(page.image.width / page.image.height - 4 / 3) < 0.01


def test_modes_and_rotation():
    assert scan.process(photo(), "bw", "small", crop=False).image.mode == "L"
    rotated = scan.process(photo(), "gray", "small", crop=False, rotate=90).image
    assert rotated.height > rotated.width


def test_pdf_is_small_and_has_metadata():
    pages = [scan.process(photo(), "gray", "medium", crop=False) for _ in range(2)]
    pdf = scan.make_pdf(pages, "medium", "Bolletta", ["casa"], "nota", "Milano")
    assert pdf.startswith(b"%PDF") and len(pdf) < 600_000
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(pdf))
    assert len(reader.pages) == 2
    assert reader.metadata.title == "Bolletta"
    assert "casa" in reader.metadata["/Keywords"] and "Milano" in reader.metadata["/Keywords"]
    box = reader.pages[0].mediabox
    assert abs(max(float(box.width), float(box.height)) / 72 - 11.69) < 0.05  # A4 long side


def test_bad_image():
    with pytest.raises(scan.ScanError):
        scan.process(b"not an image")


def test_helpers():
    assert clean_tags(" Casa, #bollette,casa, ") == ["casa", "bollette"]
    from datetime import datetime
    assert filename_for(datetime(2026, 12, 12, 9, 5, 3), "Bolletta Luce é") == "2026-12-12_09-05-03_bolletta-luce-e.pdf"
    assert filename_for(datetime(2026, 12, 12, 9, 5, 3), "") == "2026-12-12_09-05-03.pdf"


@pytest.fixture
def client(tmp_path):
    from fastapi.testclient import TestClient
    return TestClient(create_app(tmp_path)), tmp_path


def upload(c, **fields):
    files = [("files", ("a.jpg", photo(), "image/jpeg")), ("files", ("b.jpg", photo(False), "image/jpeg"))]
    data = {"mode": "gray", "quality": "small", "crop": "true", "rotations": "[0, 90]", **fields}
    return c.post("/api/documents", files=files, data=data)


def test_api_flow(client):
    c, folder = client
    assert c.get("/").status_code == 200
    r = upload(c, title="Bolletta luce", tags="casa, bollette", notes="dicembre", lat="45.46", lon="9.19")
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["pages"] == 2 and doc["tags"] == ["casa", "bollette"] and doc["lat"] == 45.46
    assert doc["filename"].endswith("_bolletta-luce.pdf")
    assert (folder / "data" / "files" / "local" / doc["filename"]).exists()
    upload(c, tags="lavoro")
    assert len(c.get("/api/documents").json()) == 2
    assert [d["id"] for d in c.get("/api/documents", params={"tag": "casa"}).json()] == [doc["id"]]
    assert [d["id"] for d in c.get("/api/documents", params={"q": "dicembre"}).json()] == [doc["id"]]
    assert {t["tag"] for t in c.get("/api/tags").json()} == {"casa", "bollette", "lavoro"}
    r = c.get(f"/api/documents/{doc['id']}/pdf", params={"download": 1})
    assert r.status_code == 200 and r.content.startswith(b"%PDF") and "attachment" in r.headers["content-disposition"]
    assert c.get(f"/api/documents/{doc['id']}/thumb").status_code == 200
    r = c.patch(f"/api/documents/{doc['id']}", json={"title": "Luce", "tags": "casa", "place": "Milano"})
    upd = r.json()
    assert upd["filename"] == doc["filename"].replace("bolletta-luce", "luce") and upd["place"] == "Milano"
    assert not (folder / "data" / "files" / "local" / doc["filename"]).exists()
    from pypdf import PdfReader
    meta = PdfReader(folder / "data" / "files" / "local" / upd["filename"]).metadata
    assert meta.title == "Luce" and "Milano" in meta["/Keywords"]
    ids = ",".join(str(d["id"]) for d in c.get("/api/documents").json())
    z = zipfile.ZipFile(io.BytesIO(c.get("/api/zip", params={"ids": ids}).content))
    assert len(z.namelist()) == 2
    assert c.delete(f"/api/documents/{doc['id']}").json() == {"ok": True}
    assert len(c.get("/api/documents").json()) == 1


def test_bad_upload(client):
    c, _ = client
    r = c.post("/api/documents", files=[("files", ("x.jpg", b"nope", "image/jpeg"))], data={})
    assert r.status_code == 400 and r.json()["error"] == "bad_image:1"


def test_hub_gate_and_owners(client):
    c, folder = client
    (folder / ".env").write_text("HUB_SECRET=s3cret\n")
    assert c.get("/api/documents").status_code == 403
    alice = {"X-Hub-Secret": "s3cret", "X-Hub-User": "1"}
    bob = {"X-Hub-Secret": "s3cret", "X-Hub-User": "2"}
    assert c.get("/api/documents", headers={"X-Hub-Secret": "wrong", "X-Hub-User": "1"}).status_code == 403
    files = [("files", ("a.jpg", photo(), "image/jpeg"))]
    doc = c.post("/api/documents", files=files, data={"quality": "small"}, headers=alice).json()
    assert len(c.get("/api/documents", headers=alice).json()) == 1
    assert c.get("/api/documents", headers=bob).json() == []
    assert c.get(f"/api/documents/{doc['id']}/pdf", headers=bob).status_code == 404
    assert c.delete(f"/api/documents/{doc['id']}", headers=bob).status_code == 404


def test_detect_and_manual_corners(client):
    c, _ = client
    if not scan.has_opencv():
        pytest.skip("opencv not installed")
    found = c.post("/api/detect", files={"file": ("a.jpg", photo(), "image/jpeg")}).json()
    assert found["width"] == 2000 and len(found["corners"]) == 4
    # a hand-picked square in the middle (given in a wrong order on purpose) gives a square page
    page = scan.process(photo(), "gray", "small", corners=[[0.6, 0.6], [0.4, 0.4], [0.6, 0.4], [0.4, 0.6]])
    assert page.cropped and abs(page.image.width / page.image.height - 4 / 3) < 0.02  # 400x300 px of the photo
    with pytest.raises(scan.ScanError):
        scan.process(photo(), corners=[[0, 0], [1, 1]])


def test_edit_pages(client):
    c, folder = client
    from pypdf import PdfReader
    doc = upload(c, title="Contratto", tags="lavoro", quality="high").json()  # 2 pages
    files = [("files", ("c.jpg", photo(), "image/jpeg"))]
    doc = c.post(f"/api/documents/{doc['id']}/append", files=files, data={"crop": "false"}).json()
    assert doc["pages"] == 3
    path = folder / "data" / "files" / "local" / doc["filename"]
    sizes = [p.mediabox for p in PdfReader(path).pages]
    # last page first, rotated; first page dropped
    r = c.post(f"/api/documents/{doc['id']}/pages", json={"pages": [{"n": 2, "rotate": 90}, {"n": 1, "rotate": 0}]})
    assert r.status_code == 200 and r.json()["pages"] == 2
    reader = PdfReader(path)
    assert reader.pages[0].get("/Rotate") == 90 and reader.pages[0].mediabox == sizes[2]
    assert reader.metadata.title == "Contratto" and "lavoro" in reader.metadata["/Keywords"]
    assert c.get(f"/api/documents/{doc['id']}/pages/0/thumb").status_code == 200
    assert c.get(f"/api/documents/{doc['id']}/pages/5/thumb").status_code == 404
    assert c.post(f"/api/documents/{doc['id']}/pages", json={"pages": []}).status_code == 400
    assert c.post(f"/api/documents/{doc['id']}/pages", json={"pages": [{"n": 9}]}).status_code == 400
    # lighter: smaller file, still 2 pages, rotation baked into the picture
    r = c.post(f"/api/documents/{doc['id']}/compress", json={"quality": "small", "mode": "keep"}).json()
    assert r["size"] < r["before"] and r["pages"] == 2 and r["quality"] == "small" and not r["unchanged"]
    again = c.post(f"/api/documents/{doc['id']}/compress", json={"quality": "small", "mode": "keep"}).json()
    assert again["unchanged"] and again["size"] == r["size"]  # never made heavier
    assert c.post(f"/api/documents/{doc['id']}/compress", json={"quality": "small", "mode": "bw"}).json()["mode"] == "bw"
    first = PdfReader(path).pages[0]
    assert not first.get("/Rotate") and float(first.mediabox.height) > float(first.mediabox.width)  # landscape photo turned
    assert PdfReader(path).metadata.title == "Contratto"


def test_merge(client):
    c, _ = client
    a = upload(c, title="Parte uno", tags="casa").json()
    b = c.post("/api/documents", files=[("files", ("a.jpg", photo(), "image/jpeg"))],
               data={"quality": "small", "tags": "mutuo"}).json()
    assert c.post("/api/merge", json={"ids": [a["id"]]}).status_code == 400
    m = c.post("/api/merge", json={"ids": [b["id"], a["id"]], "title": "Tutto"}).json()
    assert m["pages"] == 3 and m["title"] == "Tutto" and set(m["tags"]) == {"casa", "mutuo"}
    assert len(c.get("/api/documents").json()) == 3  # originals kept
