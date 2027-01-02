"""Care page: milk and diapers (proposed quantity and time, confirmation, trends).

    .venv/bin/python tests/test_care.py
"""
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

os.environ.update(DATA_DIR=tempfile.mkdtemp(prefix="mini-care-"), TELEGRAM_ENABLED="false", HUB_SECRET="", APP_PASSWORD="")
os.environ.pop("BACKUP_DIR", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import care, services as svc  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402

init_db()
client = TestClient(app, headers={"accept-language": "en"})


def value(html: str, field: str) -> str:
    return re.search(rf'id="{field}"[^>]*value="([^"]*)"', html).group(1)


def post(**form):
    return client.post("/care/action", data=form)


def test_milk_and_diapers():
    page = client.get("/care").text
    assert value(page, "milk-ml") == "90" and 'id="toast"' not in page  # nothing recorded yet
    for field in ("milk-at", "diaper-at"):
        proposed = datetime.fromisoformat(value(page, field))
        assert timedelta(minutes=9) <= svc.now() - proposed <= timedelta(minutes=12), proposed

    at = (svc.now() - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M")
    r = post(action="bottle_formula", ml="130", at=at)
    assert r.status_code == 200 and "130 ml" in re.search(r'id="toast">(.*?)</div>', r.text).group(1)
    assert value(r.text, "milk-ml") == "130" and value(r.text, "pump-ml") == "90"
    assert 'id="toast"' not in client.get("/care").text

    older = (svc.now() - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    post(action="bottle_breastmilk", ml="70", at=older)  # written down later: the latest bottle still counts
    assert value(client.get("/care").text, "milk-ml") == "130"
    assert "Both" in re.search(r'id="toast">(.*?)</div>', post(action="both", at=at).text).group(1)
    post(action="pump", ml="55")
    assert value(client.get("/care").text, "pump-ml") == "55"

    for n in (7, 14, 30):
        chart = re.search(r"const d = (\{.*?\}), css", client.get(f"/care?days={n}").text).group(1)
        assert chart.count("/") == n and '"bottle_ml"' in chart
    assert client.get("/care?days=999&saved=12345").status_code == 200
    for bad in ("", "abc", "0", "-5", "²"):
        assert post(action="bottle_formula", ml=bad).status_code == 400
    assert post(action="stop_feed").status_code == 200  # nothing running: no message, no error
    r = post(action="breast_left")
    with SessionLocal() as s:
        assert abs((svc.now() - care.running(s, "feed").start_at).total_seconds()) < 60  # timers still start now


if __name__ == "__main__":
    test_milk_and_diapers()
    print("ALL OK")
