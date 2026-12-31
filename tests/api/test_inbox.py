"""Local review triage is scoped more narrowly than a reusable store review id."""

import json
from datetime import date

import pytest
from fastapi.testclient import TestClient

from src.models import App, Connection, ReviewTriage, Series, Target


@pytest.fixture
def inbox(db, monkeypatch):
    from src.main import app as api
    from src.routers import inbox as routes

    monkeypatch.setattr(routes, "utc_today", lambda: date(2026, 12, 27))
    ios = Connection(provider="apple", key="inbox", name="Test")
    play = Connection(provider="play", key="inbox", name="Test")
    first = App(key="inbox-first", name="First")
    second = App(key="inbox-second", name="Second")
    db.add_all([ios, play, first, second])
    db.flush()
    for connection, app, external_id in [(ios, first, "101"), (ios, second, "102"), (play, first, "app.test")]:
        db.add(Target(connection_id=connection.id, app_id=app.id, external_id=external_id))
        review = ({"rating": 2, "created": "2026-12-25", "body": "Sync stuck", "app_version": "1.2"}
                  if connection == ios else
                  {"rating": 4, "submitted": "2026-12-10", "text": "Thanks", "reviewer_language": "en",
                   "version_code": "9", "app_version": "1.2", "responded": True, "reply_text": "Welcome"})
        db.add(Series(key=f"{connection.provider}:inbox:{external_id}:reviews",
                      payload=json.dumps({"reviews": {"duplicate": review}}), app_id=app.id))
    db.commit()
    client = TestClient(api)
    assert client.get("/api/inbox").status_code == 401
    assert client.put("/api/inbox", json={}).status_code == 401
    assert client.post("/api/auth/login", json={"password": "test-password-123"}).is_success
    try:
        yield client
    finally:
        db.rollback()
        for row in (first, second, ios, play):
            db.delete(row)
        db.commit()


def test_inbox_keeps_replies_and_workflow_separate(db, inbox, monkeypatch):
    from src.routers import inbox as routes
    from src.services.dashboard.rebuild import rebuild_app

    url = "/api/inbox?app=inbox-first"
    data = inbox.get(url + "&limit=1").json()
    assert data["counts"]["open"] == 2 and len(data["items"]) == 1
    assert inbox.get(url + "&limit=1&offset=1").json()["items"][0]["source"] == "play"
    assert inbox.get(url + "&language=en&reply=yes&version=9").json()["items"][0]["reply"] == "Welcome"
    recent = inbox.get(url + "&rating=low&days=7&reply=no&q=SYNC").json()
    assert recent["counts"]["all"] == 1
    change = {**recent["items"][0], "state": "later", "snoozed_until": "2026-12-28",
              "tags": ["sync", "sync", "bug"], "fixed_in": "1.3"}
    assert inbox.put("/api/inbox", json=change).json()["revision"] == 1
    assert inbox.put("/api/inbox", json=change).json()["revision"] == 1
    assert inbox.put("/api/inbox", json={**change, "state": "done"}).status_code == 409
    rebuild_app(db, db.query(App).filter_by(key="inbox-first").one())
    assert inbox.get(url + "&state=later&tag=sync").json()["items"][0]["tags"] == ["sync", "bug"]
    assert inbox.get(url).json()["items"][0]["source"] == "play"
    assert inbox.get("/api/inbox?app=inbox-second").json()["items"][0]["revision"] == 0
    monkeypatch.setattr(routes, "utc_today", lambda: date(2026, 12, 28))
    reopened = inbox.get(url + "&q=1.3").json()["items"][0]
    assert reopened["state"] == "open" and reopened["snoozed_until"] is None
    assert inbox.put("/api/inbox", json={**reopened, "state": "done"}).is_success
    assert inbox.get(url + "&state=done").json()["items"][0]["responded"] is False


def test_inbox_rejects_a_rebound_or_missing_target(db, inbox):
    review = inbox.get("/api/inbox?app=inbox-first&source=ios").json()["items"][0]
    assert inbox.put("/api/inbox", json={**review, "id": "other"}).status_code == 404
    assert inbox.put("/api/inbox", json={**review, "state": "later"}).status_code == 400
    assert inbox.put("/api/inbox", json={**review, "tags": ["x" * 33]}).status_code == 422
    account = db.query(Connection).filter_by(provider="apple", key="inbox").one()
    db.query(Target).filter_by(connection_id=account.id, external_id="101").update({"external_id": "103"})
    db.add(Series(key="apple:inbox:103:reviews", payload=json.dumps({"reviews": {"duplicate": {"rating": 3}}}),
                  app_id=db.query(App).filter_by(key="inbox-first").one().id))
    db.commit()
    assert inbox.put("/api/inbox", json={**review, "state": "done"}).status_code == 404
    assert not db.query(ReviewTriage).filter_by(review_id="duplicate").count()


def test_play_reply_uses_verified_api_id_without_changing_local_review_key(db, inbox, monkeypatch):
    from src.routers import inbox as routes

    store = db.query(Series).filter_by(key="play:inbox:app.test:reviews").one()
    payload = json.loads(store.payload)
    payload["reviews"]["duplicate"]["api_id"] = "official-play-review"
    store.payload = json.dumps(payload)
    db.commit()
    replies = []

    def reply(ctx, package, review_id, body):
        replies.append((package, review_id, body))
        return {"reply_text": body, "last_edited": "2026-12-28T10:00:00+00:00"}

    monkeypatch.setattr(routes.play_actions, "reply_review", reply)
    data = inbox.get("/api/inbox?app=inbox-first&source=play").json()["items"][0]
    response = inbox.post("/api/inbox/reply", json={**data, "body": "Thanks for the feedback."})
    assert response.is_success
    assert replies == [("app.test", "official-play-review", "Thanks for the feedback.")]
    updated = inbox.get("/api/inbox?app=inbox-first&source=play").json()["items"][0]
    assert updated["id"] == "duplicate"
    assert updated["reply"] == "Thanks for the feedback."
