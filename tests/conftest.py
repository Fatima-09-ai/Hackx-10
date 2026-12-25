import io
import sys
from pathlib import Path

import pytest
from PIL import Image
from werkzeug.security import generate_password_hash

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aquaguard import create_app  # noqa: E402
from aquaguard.db import get_db, now  # noqa: E402

PASSWORD = "correct-horse-battery"
LAHORE = {"latitude": "31.520000", "longitude": "74.350000"}


@pytest.fixture
def app(tmp_path):
    app = create_app(tmp_path)
    app.config.update(TESTING=True, AGENT_SYNC=True, AI_ENGINE="local")
    for username, role, org, verified in [
        ("rev", "reviewer", None, False),
        ("adm", "admin", None, False),
        ("ngo1", "ngo", "Test NGO One", True),
        ("ngo2", "ngo", "Test NGO Two", True),
        ("ngo3", "ngo", "Unverified NGO", False),
    ]:
        with app.app_context():
            db = get_db()
            db.execute("INSERT INTO users(username, pw, role, org, created) VALUES(?,?,?,?,?)",
                       (username, generate_password_hash(PASSWORD), role, org, now()))
            if verified:
                db.execute("UPDATE users SET reg_no='R-1', authority='Test authority', "
                           "payment_info='Test account', verified_at=?, verified_by='adm' "
                           "WHERE username=?", (now(), username))
            db.commit()
    return app


@pytest.fixture
def client(app):
    return app.test_client()


def csrf(client):
    client.get("/track")
    with client.session_transaction() as s:
        return s["csrf"]


def login(client, username):
    resp = client.post("/login", data={"username": username, "password": PASSWORD,
                                       "csrf": csrf(client)})
    assert resp.status_code == 302, resp.data[:500]
    return client


def photo_bytes(colour=(90, 110, 130), exif=None):
    buf = io.BytesIO()
    img = Image.new("RGB", (80, 60), colour)
    if exif is not None:
        img.save(buf, "JPEG", exif=exif)
    else:
        img.save(buf, "JPEG")
    return buf.getvalue()


def submit_leak(client, lat="31.520000", lng="74.350000", spread="2", blocked=False, colour=(90, 110, 130)):
    data = {"csrf": csrf(client), "kind": "leak", "latitude": lat, "longitude": lng,
            "place": "Test street", "spread": spread,
            "photo": (io.BytesIO(photo_bytes(colour)), "leak.jpg")}
    if blocked:
        data["blocked"] = "1"
    return client.post("/report", data=data, content_type="multipart/form-data")


def submit_quality(client, **readings):
    data = {"csrf": csrf(client), "kind": "quality", "latitude": "24.740000",
            "longitude": "69.799000", "place": "Test pump", "source_type": "hand_pump",
            "field_test": "none"}
    data.update({k: str(v) for k, v in readings.items()})
    return client.post("/report", data=data, content_type="multipart/form-data")


def code_from(resp):
    assert resp.status_code == 302, resp.data[:800]
    return resp.headers["Location"].rsplit("/", 1)[-1]


def report_row(app, code):
    with app.app_context():
        return dict(get_db().execute("SELECT * FROM reports WHERE code=?", (code,)).fetchone())
