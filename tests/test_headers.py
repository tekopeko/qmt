"""The security headers (29.11.2026, app._SecurityHeaders / app._secure):
every response the app sends carries X-Content-Type-Options: nosniff,
Referrer-Policy: strict-origin-when-cross-origin and X-Frame-Options: DENY,
in production Strict-Transport-Security too, each only where the response
has not set it itself; a page (text/html) for a request whose session
holds a user says Cache-Control: private, no-cache, so no shared cache or
"cache everything" rule at the proxy keeps one member's page. /slika,
/media and /sw.js keep their own Cache-Control."""

from __future__ import annotations

import os
from datetime import date

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import pytest
from fastapi.testclient import TestClient

from qmt import auth, config, db
from qmt.models import Base
from qmt.web import app as web
from qmt.web.app import app

PAGE = {"Accept": "text/html"}
PLAIN = {"x-content-type-options": "nosniff", "referrer-policy": "strict-origin-when-cross-origin",
         "x-frame-options": "DENY",
         "content-security-policy": "base-uri 'self'; object-src 'none'; frame-ancestors 'none'"}


@pytest.fixture(autouse=True)
def clean_db(tmp_path, monkeypatch):
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    monkeypatch.setattr(config, "MEDIA_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "R2_ACCOUNT_ID", "")
    yield


def member_client() -> TestClient:
    u = db.create_user("ivan@test.local", "Ivan", auth.hash_password("lozinka123"))
    db.mark_email_verified("ivan@test.local")
    db.update_profile(u.id, "Ivan", "Horvat", date(1990, 1, 1), "")
    c = TestClient(app)
    assert c.post("/login", data={"email": "ivan@test.local", "password": "lozinka123"},
                  follow_redirects=False).headers["location"] == "/"
    return c


def plain(r) -> dict:
    return {k: r.headers.get(k) for k in PLAIN}


def test_a_page_a_static_file_a_redirect_and_an_error_page_carry_the_headers():
    """A guest's landing, the logo (a static file), a guest's /karton (a
    redirect to the login) and an unknown address (the Croatian 404 page)
    each carry the three; none says Strict-Transport-Security outside
    production, and none of a guest's says Cache-Control: private."""
    guest = TestClient(app)
    landing = guest.get("/", headers=PAGE)
    logo = guest.get("/static/logo.png")
    away = guest.get("/karton", headers=PAGE, follow_redirects=False)
    missing = guest.get("/nema-takve-stranice", headers=PAGE)
    assert (landing.status_code, logo.status_code, away.status_code, missing.status_code) == (200, 200, 303, 404)
    assert "Stranica ne postoji." in missing.text and missing.headers["content-type"].startswith("text/html")
    for r in (landing, logo, away, missing):
        assert plain(r) == PLAIN, r.url
        assert "strict-transport-security" not in r.headers, r.url
        assert "private" not in r.headers.get("cache-control", ""), r.url


def test_hsts_in_production_alone(monkeypatch):
    """Strict-Transport-Security: max-age=31536000 on every response in
    production (config.IS_PROD, read at each response), never outside it."""
    guest = TestClient(app)
    monkeypatch.setattr(config, "IS_PROD", True)
    for r in (guest.get("/", headers=PAGE), guest.get("/static/logo.png"),
              guest.get("/karton", follow_redirects=False)):
        assert r.headers["strict-transport-security"] == "max-age=31536000" and plain(r) == PLAIN, r.url
    monkeypatch.setattr(config, "IS_PROD", False)
    assert "strict-transport-security" not in guest.get("/").headers


def test_a_members_page_is_private_and_a_guests_is_not():
    """A member's page (his karton, the landing as he has it, an error page
    he meets) says Cache-Control: private, no-cache; the same landing for a
    guest says none of it; what is no page (the logo) says none either,
    whoever asks."""
    c = member_client()
    for path in ("/karton", "/", "/nema-takve-stranice"):
        r = c.get(path, headers=PAGE)
        assert r.headers["content-type"].startswith("text/html") and r.headers["cache-control"] == "private, no-cache", path
        assert plain(r) == PLAIN, path
    assert "cache-control" not in TestClient(app).get("/", headers=PAGE).headers
    assert "private" not in c.get("/static/logo.png").headers.get("cache-control", "")


def test_slika_media_and_the_service_worker_keep_their_own_cache_control():
    """/slika's year-long public cache (an announcement's photo), /media's
    private one (a member's own progress photo) and /sw.js's no-cache stay
    as their routes set them, a member's session or not; the three headers
    beside them."""
    c = member_client()
    ivan = db.get_user_by_email("ivan@test.local").id
    a = db.add_announcement(None)
    db.set_announcement_image(a.id, "aktualno-1-abc.jpg", None)
    config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    (config.MEDIA_DIR / "aktualno-1-abc.jpg").write_bytes(b"\xff\xd8\xff\xe0 jpeg")
    photo = f"napredak-{ivan}-{config.today():%Y%m}-abc.jpg"
    db.set_photo(ivan, config.today().replace(day=1), photo)
    (config.MEDIA_DIR / photo).write_bytes(b"\xff\xd8\xff\xe0 jpeg")
    slika, media, sw = c.get("/slika/aktualno-1-abc.jpg"), c.get(f"/media/{photo}"), c.get("/sw.js")
    assert (slika.status_code, media.status_code, sw.status_code) == (200, 200, 200)
    assert slika.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert media.headers["cache-control"] == "private" and sw.headers["cache-control"] == "no-cache"
    assert plain(slika) == plain(media) == plain(sw) == PLAIN


def test_a_header_the_response_sets_itself_is_kept_and_the_500_page_carries_them(monkeypatch):
    """_secure sets a header only where the response has none of its own;
    the 500 page (Starlette's ServerErrorMiddleware, outside every
    middleware of the app's) carries the headers too, its handler's own
    doing, the bare fallback page included (the database down)."""
    from starlette.datastructures import MutableHeaders

    headers = MutableHeaders({"x-frame-options": "SAMEORIGIN", "content-type": "text/html; charset=utf-8"})
    web._secure({"session": {"user_id": 1}}, headers)
    assert headers["x-frame-options"] == "SAMEORIGIN" and headers["x-content-type-options"] == "nosniff"
    assert headers["cache-control"] == "private, no-cache"
    headers = MutableHeaders({"content-type": "text/html", "cache-control": "no-store"})
    web._secure({"session": {"user_id": 1}}, headers)
    assert headers["cache-control"] == "no-store"

    def down():
        raise RuntimeError("the database is down")

    monkeypatch.setattr(db, "copy_texts", down)
    r = TestClient(app, raise_server_exceptions=False).get("/prehrana", headers=PAGE)
    assert r.status_code == 500 and "Nešto je pošlo po zlu." in r.text and plain(r) == PLAIN


# ---------- the request guard (5.12.2026, the security review) ----------

def test_a_post_from_another_site_is_refused_before_any_route():
    """A form another site posts here (a login into an attacker's account,
    any forgery): by Sec-Fetch-Site "cross-site", or an Origin of another
    host or "null", refused 403 with its own page and the headers, no
    session made; this host's Origin, Sec-Fetch-Site same-origin, or none
    of them (a script, the suite's client) pass. A GET is never asked."""
    from qmt.web.app import _cross_site

    member_client()
    for headers in ({"Origin": "https://zlo.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"},
                    {"Sec-Fetch-Site": "cross-site", "Origin": "http://testserver"},
                    {"Sec-Fetch-Site": "same-site", "Origin": "https://www.qmtraining.eu"}):
        c = TestClient(app)
        r = c.post("/login", data={"email": "ivan@test.local", "password": "lozinka123"}, headers=headers,
                   follow_redirects=False)
        assert r.status_code == 403 and "Nemaš ovlasti za ovu stranicu." in r.text, headers
        assert plain(r) == PLAIN and "session" not in c.cookies, headers
    for headers in ({}, {"Origin": "http://testserver"}, {"Sec-Fetch-Site": "same-origin", "Origin": "http://testserver"},
                    {"Origin": config.PUBLIC_BASE_URL}):
        r = TestClient(app).post("/login", data={"email": "ivan@test.local", "password": "lozinka123"},
                                 headers=headers, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/", headers
    assert TestClient(app).get("/", headers={"Origin": "https://zlo.example", "Sec-Fetch-Site": "cross-site"}).status_code == 200
    assert _cross_site({"origin": "https://qmtraining.eu", "host": "qmtraining.eu"}) is False


def test_a_body_past_its_size_is_refused_and_an_upload_route_takes_more():
    """2 MB for a form (413, the Croatian page, before the route: no login
    is tried); a route that takes a file its own room (UPLOAD_LIMITS), and
    every route that takes a file is one of them, with room over its own
    cap so a file a little too big still gets the route's sentence."""
    import inspect

    from fastapi import UploadFile

    from qmt.web.app import BODY_MAX_BYTES, IMAGE_MB, UPLOAD_LIMITS, _body_limit

    member_client()
    big = "x" * (BODY_MAX_BYTES + 1)
    r = TestClient(app).post("/login", data={"email": "ivan@test.local", "password": big}, headers=PAGE,
                             follow_redirects=False)
    assert r.status_code == 413 and "Datoteka je prevelika" in r.text and plain(r) == PLAIN
    uploads = set()
    for route in app.routes:
        params = inspect.signature(route.endpoint).parameters.values() if hasattr(route, "endpoint") else ()
        if any("UploadFile" in str(p.annotation) or p.annotation is UploadFile for p in params):
            uploads.add(route.path)
    assert len(uploads) == 6
    for path in uploads:
        concrete = path.replace("{key}", "landing.hero").replace("{exercise_id}", "7").replace(
            "{program_id}", "3").replace("{day_id}", "4")
        limit = _body_limit(concrete)
        assert limit > BODY_MAX_BYTES, path
        if "video" not in path:
            assert limit >= IMAGE_MB * 1024 * 1024 * 3 // 2, path
        else:
            assert limit > config.VIDEO_MAX_MB * 1024 * 1024, path
    assert _body_limit("/karton/slika/x") == _body_limit("/login") == BODY_MAX_BYTES
    assert len(UPLOAD_LIMITS) == 2


def test_a_body_that_streams_past_its_size_is_refused_as_it_comes():
    """A body with no length said (chunked) is counted as it arrives: past
    2 MB the route stops reading, 413."""
    member_client()

    def chunks():
        for _ in range(3):
            yield b"email=ivan%40test.local&password=" + b"x" * (1024 * 1024)

    r = TestClient(app).post("/login", content=chunks(), follow_redirects=False,
                             headers={"Content-Type": "application/x-www-form-urlencoded", **PAGE})
    assert r.status_code == 413 and "Datoteka je prevelika" in r.text


def test_no_map_of_the_routes_is_served():
    """No /docs, /redoc nor /openapi.json (the security review: every route,
    the staff's and the owner's too, for anyone)."""
    guest = TestClient(app)
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert guest.get(path).status_code == 404, path
