import io
import sys
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import scan
from app import create_app
from store import clean_tags, filename_for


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


def text_pdf(words="Hello", pages=1, password="") -> bytes:
    """A PDF with real text (no pictures), like one made by a word processor or a bank."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    for n in range(pages):
        page = writer.add_blank_page(595, 842)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
        stream = DecodedStreamObject()
        lines = "".join(f"BT /F1 14 Tf 60 {780 - 20 * i} Td ({words} {n + 1}.{i}) Tj ET\n" for i in range(30))
        stream.set_data(lines.encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    if password:
        writer.encrypt(password)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def big_photo_pdf() -> bytes:
    """A PDF holding a large, barely compressed photo (like one exported from a phone app)."""
    img = Image.frombytes("RGB", (2400, 3400), bytes(range(256)) * (2400 * 3400 * 3 // 256))
    out = io.BytesIO()
    img.save(out, "PDF", resolution=300, quality=95)
    return out.getvalue()


def test_import_merges_and_compresses_pdfs(client):
    c, folder = client
    scanned = upload(c).json()
    scan_pdf = c.get(f"/api/documents/{scanned['id']}/pdf").content
    files = [("files", ("statement.pdf", text_pdf(pages=2), "application/pdf")),
             ("files", ("photo.pdf", big_photo_pdf(), "application/pdf")),
             ("files", ("scan.pdf", scan_pdf, "application/pdf"))]
    r = c.post("/api/import", files=files, data={"quality": "small", "mode": "keep", "title": "Banca", "tags": "casa"})
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["pages"] == 5 and doc["files"] == 3 and doc["tags"] == ["casa"]
    assert doc["size"] < doc["before"] / 2, (doc["size"], doc["before"])
    from pypdf import PdfReader
    reader = PdfReader(folder / "data" / "files" / "local" / doc["filename"])
    assert "Hello 1.0" in reader.pages[0].extract_text()  # the text stays text
    assert reader.metadata.title == "Banca"
    for n in range(5):
        assert c.get(f"/api/documents/{doc['id']}/pages/{n}/thumb").status_code == 200
    # only joining them keeps every page as it was
    r = c.post("/api/import", files=files[:1], data={"quality": "keep", "mode": "keep"})
    assert r.status_code == 200 and r.json()["pages"] == 2 and r.json()["quality"] == "original"
    imported = r.json()
    # the page editor works on imported documents too
    assert c.post(f"/api/documents/{imported['id']}/compress", json={"quality": "small", "mode": "gray"}).status_code == 200
    r = c.post(f"/api/documents/{imported['id']}/append", files=[("files", ("a.jpg", photo(), "image/jpeg"))])
    assert r.status_code == 200 and r.json()["pages"] == 3
    assert c.post(f"/api/documents/{imported['id']}/pages", json={"pages": [{"n": 2, "rotate": 90}, {"n": 0}]}).json()["pages"] == 2


def test_import_rejects_locked_and_broken_files(client):
    c, _ = client
    r = c.post("/api/import", files=[("files", ("a.pdf", text_pdf(), "application/pdf")),
                                     ("files", ("b.pdf", text_pdf(password="secret"), "application/pdf"))])
    assert r.status_code == 400 and r.json()["error"] == "encrypted:2"
    r = c.post("/api/import", files=[("files", ("a.pdf", b"not a pdf", "application/pdf"))])
    assert r.status_code == 400 and r.json()["error"] == "bad_pdf:1"
    r = c.post("/api/import", files=[("files", ("a.pdf", text_pdf(), "application/pdf"))], data={"quality": "huge"})
    assert r.status_code == 400 and r.json()["error"] == "bad_options"


def test_problems_are_logged(client):
    c, folder = client
    assert c.post("/api/log", json={"where": "create pdf", "status": 0}).json() == {"ok": True}
    r = c.post("/api/documents", data={"mode": "gray", "expected": "[1234, 5678]"})  # the photos got lost on the way
    assert r.status_code == 400 and r.json()["error"] == "no_files_received" and "2 expected" in r.json()["detail"]
    r = c.post("/api/documents", files=[("files", ("a.jpg", photo(), "image/jpeg"))], data={"expected": "[5]"})
    assert r.status_code == 400 and r.json()["error"] == "bad_request" and "sent [5]" in r.json()["detail"]
    r = c.post("/api/documents", files=[("files", ("a.jpg", b"", "image/jpeg"))])
    assert r.status_code == 400 and r.json()["error"] == "file_empty:1"
    r = c.post("/api/documents", files=[("files", ("a.jpg", photo(), "image/jpeg"))], data={"crop": "maybe"})
    assert r.status_code == 422 and r.json()["error"] == "bad_request" and "crop" in r.json()["detail"]
    log = (folder / "data" / "errors.log").read_text(encoding="utf-8")
    assert "browser:" in log and "create pdf" in log and "no_files_received" in log and "422" in log


def test_page_names_its_version(client):
    c, _ = client
    v = c.get("/api/info").json()["version"]
    page = c.get("/").text
    assert f"/static/app.js?v={v}" in page and f"/static/style.css?v={v}" in page
