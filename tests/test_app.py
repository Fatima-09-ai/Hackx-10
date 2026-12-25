"""Workflow, permissions, privacy, duplicates, integrity and security."""
import io
import re

from PIL import Image

from aquaguard import vision
from aquaguard.db import get_db
from aquaguard.security import broken_at
from conftest import (code_from, csrf, login, photo_bytes, report_row, submit_leak,
                      submit_quality)


def post(client, url, **data):
    data["csrf"] = csrf(client)
    files = {k: v for k, v in data.items() if isinstance(v, tuple)}
    return client.post(url, data=data, content_type="multipart/form-data" if files else None)


def public_codes(client):
    return {item["code"] for item in client.get("/api/reports").get_json()}


# ------------------------------------------------------------- full loop
def test_full_leak_loop_with_follow_up_reopen(app, client):
    code = code_from(submit_leak(client, blocked=True))
    r = report_row(app, code)
    assert r["status"] == "analyzed" and r["level"] == "medium"   # spread 2 + blocked 2 = 4
    assert code not in public_codes(client)                        # not public before review

    rev = login(app.test_client(), "rev")
    assert post(rev, f"/r/{code}/review", decision="approve", cause="pipe",
                photo_public="1").status_code == 302
    assert report_row(app, code)["status"] == "reviewed"
    assert code in public_codes(client)

    ngo = login(app.test_client(), "ngo1")
    assert post(ngo, f"/r/{code}/claim", estimate="50000", plan="Replace pipe").status_code == 302
    page = client.get(f"/r/{code}").get_data(as_text=True)
    assert "Test account" in page                                  # payment channel shown

    assert post(client, f"/r/{code}/pledge", amount="1500").status_code == 302
    with app.app_context():
        assert get_db().execute("SELECT SUM(amount) FROM pledges").fetchone()[0] == 1500

    assert post(ngo, f"/r/{code}/fix", spent="45000",
                proof=(io.BytesIO(photo_bytes((10, 200, 10))), "after.jpg")).status_code == 302
    assert report_row(app, code)["status"] == "fixed"

    assert post(rev, f"/r/{code}/recheck", decision="pass", note="Visited, dry").status_code == 302
    r = report_row(app, code)
    assert r["status"] == "confirmed" and r["confirmed_at"]

    # Follow-up is closed until the delay passes.
    assert post(client, f"/r/{code}/followup", verdict="returned").status_code == 302
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM followups").fetchone()[0] == 0
        get_db().execute("UPDATE meta SET value='0' WHERE key='followup_days'")
        get_db().commit()

    voter = app.test_client()
    post(voter, f"/r/{code}/followup", verdict="returned")
    post(voter, f"/r/{code}/followup", verdict="returned")        # second vote ignored
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM followups").fetchone()[0] == 1
    for _ in range(2):
        post(app.test_client(), f"/r/{code}/followup", verdict="returned")
    r = report_row(app, code)
    assert r["status"] == "assigned" and r["reopened"] == 1        # back to the same NGO


def test_failed_check_goes_back_to_ngo(app, client):
    code = code_from(submit_leak(client))
    rev, ngo = login(app.test_client(), "rev"), login(app.test_client(), "ngo1")
    post(rev, f"/r/{code}/review", decision="approve", cause="rain")
    post(ngo, f"/r/{code}/claim", estimate="1000", plan="Drain")
    post(ngo, f"/r/{code}/fix", spent="900", proof=(io.BytesIO(photo_bytes()), "a.jpg"))
    post(rev, f"/r/{code}/recheck", decision="fail", note="Still wet")
    r = report_row(app, code)
    assert r["status"] == "assigned" and r["recheck_note"] == "Still wet"


def test_quality_report_is_screened_and_fix_needs_retest(app, client):
    code = code_from(submit_quality(client, ph=7.1, tds=2600))
    r = report_row(app, code)
    assert r["kind"] == "quality" and r["level"] == "high"
    page = client.get(f"/r/{code}").get_data(as_text=True)
    assert "2600 mg/L" in page and "laboratory test within 7 days" in page

    rev, ngo = login(app.test_client(), "rev"), login(app.test_client(), "ngo1")
    post(rev, f"/r/{code}/review", decision="approve")
    post(ngo, f"/r/{code}/claim", estimate="9000", plan="Filter")
    post(ngo, f"/r/{code}/fix", spent="8000", proof=(io.BytesIO(photo_bytes()), "a.jpg"))
    assert report_row(app, code)["status"] == "assigned"           # refused: no retest
    post(ngo, f"/r/{code}/fix", spent="8000", retest_tds="700", retest_field_test="none",
         proof=(io.BytesIO(photo_bytes()), "a.jpg"))
    r = report_row(app, code)
    assert r["status"] == "fixed" and '"level": "unflagged"' in r["retest"]


def test_quality_report_needs_a_reading(client):
    assert submit_quality(client).status_code == 400


def test_location_must_be_inside_pakistan(client):
    assert submit_leak(client, lat="51.5", lng="-0.12").status_code == 400


def test_leak_needs_photo(client):
    data = {"csrf": csrf(client), "kind": "leak", "latitude": "31.52", "longitude": "74.35",
            "place": "x", "spread": "1"}
    assert client.post("/report", data=data).status_code == 400


def test_non_image_upload_is_refused(client):
    data = {"csrf": csrf(client), "kind": "leak", "latitude": "31.52", "longitude": "74.35",
            "place": "x", "spread": "1", "photo": (io.BytesIO(b"<script>bad</script>"), "x.jpg")}
    assert client.post("/report", data=data, content_type="multipart/form-data").status_code == 400


# ---------------------------------------------------------- permissions
def test_role_boundaries(app, client):
    code = code_from(submit_leak(client))
    assert post(client, f"/r/{code}/review", decision="approve", cause="pipe").status_code == 302
    assert report_row(app, code)["status"] == "analyzed"           # public was sent to sign-in

    ngo = login(app.test_client(), "ngo1")
    assert post(ngo, f"/r/{code}/review", decision="approve", cause="pipe").status_code == 403

    rev = login(app.test_client(), "rev")
    post(rev, f"/r/{code}/review", decision="approve", cause="pipe")
    assert post(rev, f"/r/{code}/claim", estimate="1", plan="x").status_code == 403

    unverified = login(app.test_client(), "ngo3")
    assert post(unverified, f"/r/{code}/claim", estimate="1", plan="x").status_code == 403

    post(ngo, f"/r/{code}/claim", estimate="100", plan="Fix")
    other = login(app.test_client(), "ngo2")
    assert post(other, f"/r/{code}/fix", spent="1",
                proof=(io.BytesIO(photo_bytes()), "a.jpg")).status_code == 403
    post(ngo, f"/r/{code}/fix", spent="1", proof=(io.BytesIO(photo_bytes()), "a.jpg"))
    assert post(ngo, f"/r/{code}/recheck", decision="pass", note="mine").status_code == 403
    assert report_row(app, code)["status"] == "fixed"


def test_admin_pages_need_admin(app, client):
    assert client.get("/admin").status_code == 302
    assert login(app.test_client(), "rev").get("/admin").status_code == 403
    assert login(app.test_client(), "adm").get("/admin").status_code == 200


def test_two_people_cannot_move_the_same_step(app, client):
    code = code_from(submit_leak(client))
    rev = login(app.test_client(), "rev")
    post(rev, f"/r/{code}/review", decision="approve", cause="pipe")
    assert post(rev, f"/r/{code}/review", decision="reject").status_code == 409


# -------------------------------------------------------------- privacy
def test_public_coordinates_are_rounded(app, client):
    code = code_from(submit_leak(client, lat="31.523456", lng="74.351234"))
    post(login(app.test_client(), "rev"), f"/r/{code}/review", decision="approve", cause="pipe")
    item = next(i for i in client.get("/api/reports").get_json() if i["code"] == code)
    assert (item["lat"], item["lng"]) == (31.523, 74.351)
    staff = login(app.test_client(), "rev")
    item = next(i for i in staff.get("/api/reports").get_json() if i["code"] == code)
    assert (item["lat"], item["lng"]) == (31.523456, 74.351234)


def test_photo_private_until_approved_and_public_copy_served(app, client):
    code = code_from(submit_leak(client))
    assert client.get(f"/photo/{code}/before").status_code == 404
    rev = login(app.test_client(), "rev")
    assert rev.get(f"/photo/{code}/before").status_code == 200
    post(rev, f"/r/{code}/review", decision="approve", cause="pipe")   # not made public
    assert client.get(f"/photo/{code}/before").status_code == 404

    code2 = code_from(submit_leak(client, lat="31.60", lng="74.40"))
    post(rev, f"/r/{code2}/review", decision="approve", cause="pipe", photo_public="1")
    assert client.get(f"/photo/{code2}/before").status_code == 200


def test_upload_drops_gps_metadata(tmp_path):
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (31.0, 31.0, 0.0), 3: "E", 4: (74.0, 21.0, 0.0)}
    exif[0x0132] = "2026:01:01 10:00:00"
    saved = vision.save_upload(photo_bytes(exif=exif.tobytes()), tmp_path, 31.52, 74.35)
    assert any("GPS is" in c for c in saved["clues"])                 # clue read before cleaning
    for name in (saved["name"], saved["pub_name"]):
        with Image.open(tmp_path / name) as img:
            assert not img.getexif().get_ifd(0x8825)
            assert 0x0132 not in img.getexif()


def test_face_regions_are_blurred(monkeypatch):
    import numpy as np

    class FakeDetector:
        def detectMultiScale(self, *args, **kwargs):
            return [(40, 40, 32, 32)]

    monkeypatch.setattr(vision, "_face_detector", FakeDetector())
    rng = np.random.default_rng(0)
    img = Image.fromarray(rng.integers(0, 255, (160, 160, 3), dtype=np.uint8))
    out, faces = vision.blur_faces(img)
    assert faces == 1
    before, after = np.asarray(img, float), np.asarray(out, float)
    assert after[48:64, 48:64].std() < before[48:64, 48:64].std() / 3   # face area smoothed
    assert (after[120:, 120:] == before[120:, 120:]).all()               # rest untouched


def test_face_detector_is_installed():
    assert vision.face_blur_available(), "pip install -r requirements.txt (OpenCV 4.x)"


def test_unreviewed_description_hidden_from_public(app, client):
    data = {"csrf": csrf(client), "kind": "quality", "latitude": "24.74", "longitude": "69.8",
            "place": "Pump", "source_type": "well", "ph": "7", "field_test": "none",
            "description": "Call Ahmed on 0300-0000000"}
    code = code_from(client.post("/report", data=data))
    assert "0300-0000000" not in client.get(f"/r/{code}").get_data(as_text=True)
    assert "0300-0000000" in login(app.test_client(), "rev").get(f"/r/{code}").get_data(as_text=True)


# ----------------------------------------------------------- duplicates
def test_nearby_report_flagged_and_merged(app, client):
    first = code_from(submit_leak(client, lat="31.520000", lng="74.350000"))
    second = code_from(submit_leak(client, lat="31.520200", lng="74.350200", colour=(200, 30, 30)))
    r2 = report_row(app, second)
    assert r2["dup_of"] == report_row(app, first)["id"]
    assert '"r.nearby"' in r2["reasons"]                             # nearby leak adds to score

    rev = login(app.test_client(), "rev")
    assert first in rev.get(f"/r/{second}").get_data(as_text=True)  # shown as candidate
    post(rev, f"/r/{second}/merge", target=first)
    assert report_row(app, second)["status"] == "merged"
    assert report_row(app, first)["reporters"] == 2
    assert "2 people reported" in client.get(f"/r/{first}").get_data(as_text=True)


def test_same_photo_is_flagged(app, client):
    first = code_from(submit_leak(client, lat="31.50", lng="74.30"))
    second = code_from(submit_leak(client, lat="31.60", lng="74.40"))
    assert f"same photo as report {first}" in report_row(app, second)["clues"]


# ------------------------------------------------------------ integrity
def test_audit_chain_detects_edits(app, client):
    code_from(submit_leak(client))
    login(app.test_client(), "rev")
    with app.test_request_context():
        db = get_db()
        rows = db.execute("SELECT * FROM audit ORDER BY id").fetchall()
        assert len(rows) >= 2 and broken_at(rows) is None
        db.execute("UPDATE audit SET detail='forged' WHERE id=?", (rows[0]["id"],))
        rows = db.execute("SELECT * FROM audit ORDER BY id").fetchall()
        assert broken_at(rows) == rows[0]["id"]


# ------------------------------------------------------------- security
def test_post_without_csrf_is_refused(client):
    resp = client.post("/report", data={"kind": "leak"})
    assert resp.status_code == 400


def test_sign_in_is_limited(app):
    c = app.test_client()
    for _ in range(5):
        c.post("/login", data={"username": "rev", "password": "wrong", "csrf": csrf(c)})
    resp = c.post("/login", data={"username": "rev", "password": "wrong", "csrf": csrf(c)})
    assert resp.status_code == 429


def test_security_headers(client):
    resp = client.get("/")
    assert "default-src 'self'" in resp.headers["Content-Security-Policy"]
    assert resp.headers["X-Content-Type-Options"] == "nosniff"


# ------------------------------------------------------------ languages
def test_pages_render_in_every_language_without_the_word_safe(app, client):
    code = code_from(submit_quality(client, ph=7.0, tds=400))
    for lang in ("en", "ur", "sd"):
        client.get(f"/lang/{lang}")
        for url in ("/", "/report", "/track", f"/r/{code}"):
            resp = client.get(url)
            assert resp.status_code == 200, (lang, url)
            html = resp.get_data(as_text=True)
            assert f'lang="{lang}"' in html
            assert not re.search(r"\bsafe\b", html, re.I), (lang, url)
            assert "محفوظ" not in html, (lang, url)
    assert 'dir="rtl"' in client.get("/").get_data(as_text=True)


def test_admin_can_verify_ngo_and_create_account(app):
    adm = login(app.test_client(), "adm")
    with app.app_context():
        uid = get_db().execute("SELECT id FROM users WHERE username='ngo3'").fetchone()["id"]
    post(adm, f"/admin/ngo/{uid}", action="verify", reg_no="X-9", authority="Board",
         payment_info="Official page")
    post(adm, "/admin/users", username="rev2", password="long-enough-pw", role="reviewer")
    with app.app_context():
        db = get_db()
        assert db.execute("SELECT verified_at FROM users WHERE id=?", (uid,)).fetchone()[0]
        assert db.execute("SELECT 1 FROM users WHERE username='rev2'").fetchone()


def test_hosting_settings_behind_two_proxies(tmp_path, monkeypatch):
    from aquaguard import create_app
    monkeypatch.setenv("AQUAGUARD_PROXY_HOPS", "2")
    monkeypatch.setenv("AQUAGUARD_SECURE_COOKIES", "1")
    monkeypatch.setenv("AQUAGUARD_FRESH_SESSIONS", "1")
    app = create_app(tmp_path / "a")
    assert app.config["SESSION_COOKIE_SECURE"]
    # A restart gets a new cookie name, so cookies from before the data reset are ignored.
    assert app.config["SESSION_COOKIE_NAME"] != create_app(tmp_path / "b").config["SESSION_COOKIE_NAME"]

    client = app.test_client()
    proxied = {"X-Forwarded-For": "203.0.113.5, 198.51.100.7", "X-Forwarded-Proto": "https",
               "X-Forwarded-Host": "aquaguard.example"}
    # Links and redirects use the public host the visitor typed, not the backend's.
    resp = client.get("/lang/ur", headers={**proxied, "Referer": "https://aquaguard.example/explore"})
    assert resp.headers["Location"] == "https://aquaguard.example/explore"
    # Rate limits count the visitor's address, not the proxy's.
    client.get("/track", headers=proxied)
    with client.session_transaction() as s:
        token = s["csrf"]
    client.post("/login", data={"username": "nobody", "password": "x", "csrf": token}, headers=proxied)
    assert app.extensions["aquaguard_limiter"].count(("login-ip", "203.0.113.5"), 300) == 1


def test_hosting_settings_are_off_by_default(app):
    assert not app.config.get("SESSION_COOKIE_SECURE")
    assert app.config["SESSION_COOKIE_NAME"] == "session"


def test_public_host_and_inline_agent_settings(tmp_path, monkeypatch):
    from aquaguard import create_app
    monkeypatch.setenv("AQUAGUARD_PUBLIC_HOST", "aquaguard.example")
    monkeypatch.setenv("AQUAGUARD_AGENT_SYNC", "1")
    app = create_app(tmp_path)
    assert app.config["AGENT_SYNC"]
    # A frontend forwards here under the backend's own host name; links still use the public one.
    resp = app.test_client().get("/lang/ur", base_url="https://backend.example",
                                 headers={"Referer": "https://aquaguard.example/explore"})
    assert resp.headers["Location"] == "https://aquaguard.example/explore"


def test_sign_in_cookie_only_opens_its_own_account(app):
    client = login(app.test_client(), "rev")
    assert client.get("/work").status_code == 200
    with app.app_context():
        other = get_db().execute("SELECT id FROM users WHERE username='adm'").fetchone()["id"]
    # Same signed cookie, but the id now points at someone else (as after a data reset).
    with client.session_transaction() as s:
        s["uid"] = other
    assert client.get("/admin").status_code == 302      # signed out, sent to sign in
    with client.session_transaction() as s:
        assert "uid" not in s


def test_upload_limit_setting_reaches_server_and_page(tmp_path, monkeypatch):
    from aquaguard import create_app
    monkeypatch.setenv("AQUAGUARD_MAX_UPLOAD_MB", "4.5")
    app = create_app(tmp_path)
    assert app.config["MAX_CONTENT_LENGTH"] == int(4.5 * 1024 * 1024)
    client = app.test_client()
    # The page tells app.js the limit, so browsers shrink only photos that would not fit.
    assert f'data-upload-limit="{int(4.5 * 1024 * 1024)}"' in client.get("/track").get_data(as_text=True)
    resp = client.post("/api/suggest", data={"csrf": "x", "photo": (io.BytesIO(b"0" * 5_000_000), "big.jpg")},
                       content_type="multipart/form-data")
    assert resp.status_code == 413 and b"4.5 MB" in resp.data


def test_journal_mode_setting_for_network_disks(tmp_path, monkeypatch):
    import sqlite3
    from aquaguard import create_app
    monkeypatch.setenv("AQUAGUARD_SQLITE_JOURNAL", "DELETE")
    create_app(tmp_path)
    con = sqlite3.connect(tmp_path / "aquaguard.db")
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    con.close()
