"""Public projections must fail closed when the app or its selected data changes."""

import json
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from src.models import App, BoardPayload, Connection, Setting, Target

URL = "/api/profiles?app=profile-private-key"


@pytest.fixture
def profile(db, monkeypatch):
    from datetime import date

    from src.main import app as api
    from src.services import public_profiles

    monkeypatch.setattr(public_profiles, "utc_today", lambda: date(2026, 2, 5))

    app = App(key="profile-private-key", name="Orbit")
    connection = Connection(key="profile-test", provider="apple", name="private-account")
    db.add_all([app, connection])
    db.flush()
    target = Target(app_id=app.id, connection_id=connection.id, external_id="private-store-id")
    db.add(target)
    payloads = {
        "meta": {"summary": {"stars": 31, "play_rating": 4.55, "reviews": "private"}},
        "overview": {
            "daily_downloads": [{"date": "2026-01-01", "value": 390},
                                {"date": "2026-02-01", "value": 0, "by_country": "private"},
                                {"date": "2026-02-03", "value": 5}],
            "recent_releases": [
                {"date": "2026-02-01", "source": "ios", "version": "1.1", "before": "private"},
                {"date": "2026-02-06", "source": "ios", "version": "private"},
            ],
        },
        "revenue": {"purchases": {"daily": [
            {"date": "2026-01-01", "complete": True, "proceeds_usd": 0},
            {"date": "2026-01-02", "complete": False, "proceeds_usd": 666}]}},
    }
    for board, payload in payloads.items():
        db.add(BoardPayload(app_id=app.id, board_key=board, payload=json.dumps(payload)))
    db.commit()
    admin, guest = TestClient(api), TestClient(api)
    assert admin.post("/api/auth/login", json={"password": "test-password-123"}).is_success
    try:
        yield admin, guest, target
    finally:
        db.rollback()
        key = f"profile:{app.id}"
        setting = db.get(Setting, key)
        if setting:
            publication = json.loads(setting.value)["publication"]
            if publication:
                db.query(Setting).filter_by(key="profile-url:" + publication["slug"]).delete()
            db.delete(setting)
        db.delete(app)
        db.delete(connection)
        db.commit()


def test_live_profile_and_revocation(profile, db):
    admin, guest, target = profile
    for method in ("GET", "PUT", "DELETE"):
        assert guest.request(method, URL).status_code == 401
    initial = admin.get(URL).json()
    assert initial["publication"] is None
    draft = {"revision": initial["revision"], "metrics": ["downloads", "stars"], "description": "Hello"}
    for extra in ({"metrics": []}, {"metrics": ["reviews"]}, {"website": "javascript:alert(1)"},
                  {"website": "https://admin:password@example.com"}, {"slug": "private"}):
        assert admin.put(URL, json={**draft, **extra}).status_code == 422
    first = admin.put(URL, json=draft).json()
    path = "/api/public/" + first["publication"]["slug"]
    page = guest.get(path)
    assert page.headers["cache-control"] == "no-store"
    assert "private" not in page.text
    assert page.json() == {"name": "Orbit", "description": "Hello", "website": None,
                           "metrics": {key: initial["preview"]["metrics"][key] for key in draft["metrics"]}}
    downloads = page.json()["metrics"]["downloads"]
    assert downloads["days"] == 2 and downloads["value"] == 5 and downloads["values"][-3:] == [0, None, 5]
    badge = path + "/badges/stars.svg"
    assert guest.get(path + "/badges/proceeds.svg").status_code == 404
    response = guest.get(badge)
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert response.headers["cache-control"] == "no-store"
    assert "31" in ElementTree.fromstring(response.text).attrib["aria-label"]
    meta = db.query(BoardPayload).filter_by(app_id=target.app_id, board_key="meta").one()
    meta.payload = json.dumps({"summary": {"stars": 32}})
    db.commit()
    assert guest.get(path).json()["metrics"]["stars"]["value"] == 32
    assert "32" in ElementTree.fromstring(guest.get(badge).text).attrib["aria-label"]
    assert admin.put(URL, json=draft).status_code == 409
    second = admin.put(URL, json={**draft, "revision": first["revision"], "metrics": ["proceeds", "installs"],
                                  "releases": True}).json()
    published = guest.get(path).json()
    assert published["metrics"]["proceeds"]["value"] == 0
    assert published["metrics"]["installs"]["value"] is None
    assert published["releases"] == [{"date": "2026-02-01", "source": "ios", "version": "1.1"}]
    assert guest.get(badge).status_code == 404
    assert admin.delete(URL + "&revision=" + first["revision"]).status_code == 409
    private = admin.delete(URL + "&revision=" + second["revision"]).json()
    assert private["publication"] is None
    assert guest.get(path).status_code == guest.get(path + "/badges/proceeds.svg").status_code == 404
    third = admin.put(URL, json={**draft, "revision": private["revision"]}).json()
    assert third["publication"]["slug"] != first["publication"]["slug"]
    assert guest.get(path).status_code == 404


def test_profile_binding_change_invalidates_link(profile, db):
    admin, guest, target = profile
    revision = admin.get(URL).json()["revision"]
    draft = {"revision": revision, "metrics": ["stars"]}
    first = admin.put(URL, json=draft).json()
    path = "/api/public/" + first["publication"]["slug"]
    target.app.enabled = False
    db.commit()
    assert guest.get(path).status_code == 404
    target.app.enabled = True
    target.external_id = "another-app"
    db.commit()
    assert guest.get(path).status_code == guest.get(path + "/badges/stars.svg").status_code == 404
    assert admin.get(URL).json()["publication"] is None
    assert admin.put(URL, json={**draft, "revision": first["revision"]}).status_code == 409
