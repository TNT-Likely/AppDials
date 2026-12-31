"""Signed application events require matching scope and durable replay checks."""

from __future__ import annotations

import hmac
import json
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from src.models import App, CollectorConfig, Connection, PlatformEvent, Setting, Target
from src.security import encrypt_credentials
from src.services import runner


@pytest.fixture
def event_setup(db, monkeypatch):
    from src.main import app as api

    suffix = uuid4().hex[:10]
    github = Connection(provider="github", key=f"events-{suffix}", name="GitHub",
                        credentials_enc=encrypt_credentials({"GITHUB_WEBHOOK_SECRET": "test-repo-secret"}))
    apple = Connection(provider="apple", key=f"events-{suffix}", name="Apple",
                       credentials_enc=encrypt_credentials({"ASC_WEBHOOK_SECRET": "test-apple-master"}))
    app_a = App(key=f"events-a-{suffix}", name="Events A")
    app_b = App(key=f"events-b-{suffix}", name="Events B")
    db.add_all([github, apple, app_a, app_b])
    db.flush()
    release_repo = Target(app_id=app_a.id, connection_id=github.id, external_id="Example/Release-App")
    apple_a = Target(app_id=app_a.id, connection_id=apple.id, external_id="123456789")
    apple_b = Target(app_id=app_b.id, connection_id=apple.id, external_id="234567890")
    db.add_all([release_repo, apple_a, apple_b])
    db.flush()
    configs = [
        CollectorConfig(collector_key="github.repos", connection_id=github.id),
        CollectorConfig(collector_key="github.extended", connection_id=github.id),
        CollectorConfig(collector_key="apple.versions", target_id=apple_a.id),
        CollectorConfig(collector_key="apple.extended", target_id=apple_a.id),
        CollectorConfig(collector_key="apple.extended", target_id=apple_b.id),
    ]
    db.add_all(configs)
    db.commit()

    calls = []

    def reserve(session, ids):
        calls.append(ids)
        session.commit()
        return []

    monkeypatch.setattr(runner, "prepare_refresh", reserve)
    monkeypatch.delenv("GITHUB_WEBHOOK_SECRET", raising=False)
    monkeypatch.delenv("ASC_WEBHOOK_SECRET", raising=False)
    client = TestClient(api)
    try:
        yield client, github, release_repo, apple_a, apple_b, configs, calls
    finally:
        client.close()
        db.rollback()
        db.delete(app_a)
        db.delete(app_b)
        db.delete(github)
        db.delete(apple)
        marker = db.get(Setting, "sample_instance")
        if marker is not None:
            db.delete(marker)
        db.commit()


def _body(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, indent=2).encode()


def _sign(secret: str, body: bytes, prefix: str) -> str:
    return f"{prefix}={hmac.digest(secret.encode(), body, 'sha256').hex()}"


def _github_headers(body: bytes, delivery: str) -> dict:
    return {
        "x-hub-signature-256": _sign("test-repo-secret", body, "sha256"),
        "x-github-delivery": delivery, "x-github-event": "release",
        "content-type": "application/json",
    }


def _github_body(repo: str = "example/release-app") -> bytes:
    return _body({
        "action": "published", "repository": {"full_name": repo},
        "sender": {"login": "private-sender"},
        "release": {"id": 531, "created_at": "2026-12-30T12:00:00Z",
                    "body": "internal release notes", "author": {"email": "private@example.test"}},
    })


def test_github_webhook_matches_bound_repo_and_deduplicates_signed_delivery(db, event_setup):
    client, github, target, _, _, configs, calls = event_setup
    path = f"/api/events/github/{github.id}"
    body = _github_body()
    headers = _github_headers(body, str(uuid4()))
    assert client.post(path, content=body + b"\n", headers=headers).status_code == 401
    wrong_repo = _github_body("example/unbound")
    assert client.post(path, content=wrong_repo, headers=_github_headers(wrong_repo, str(uuid4()))).status_code == 404

    response = client.post(path, content=body, headers=headers)
    assert response.status_code == 202
    assert response.json() == {"accepted": True, "duplicate": False}
    assert client.post(path, content=body, headers=headers).json()["duplicate"] is True

    # GitHub signs the body independently of the delivery header.
    changed_header = {**headers, "x-github-delivery": str(uuid4())}
    assert client.post(path, content=body, headers=changed_header).json()["duplicate"] is True
    event, = db.query(PlatformEvent).filter_by(target_id=target.id).all()
    assert event.source == "github"
    assert event.kind == "release"
    assert json.loads(event.payload)["reference"] == "531"
    for forbidden in ("private-sender", "private@example.test", "internal release notes"):
        assert forbidden not in event.payload
    assert calls == [[configs[0].id, configs[1].id]]


def test_apple_webhook_phrases_bind_secret_to_app_and_keep_only_summary(db, event_setup):
    client, _, _, first, second, configs, calls = event_setup
    configuration = f"/api/events/apple/{first.id}/configuration"
    assert client.get(configuration).status_code == 401
    assert client.post("/api/auth/login", json={"password": "test-password-123"}).status_code == 200
    response = client.get(configuration)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    path, phrase = response.json()["path"], response.json()["secret"]
    second_setup = client.get(f"/api/events/apple/{second.id}/configuration").json()
    assert len(phrase) == 64 and phrase != second_setup["secret"]
    assert "test-apple-master" not in response.text

    body = _body({"data": {
        "type": "appStoreVersionAppVersionStateUpdated", "id": str(uuid4()), "version": 1,
        "attributes": {"newValue": "IN_REVIEW", "timestamp": "2026-12-30T16:34:00Z",
                       "testUserEmail": "private@example.test"},
        "relationships": {"instance": {"data": {"type": "appStoreVersions", "id": str(uuid4())}}},
    }})
    headers = {"x-apple-signature": _sign(phrase, body, "hmacsha256")}
    assert client.post(second_setup["path"], content=body, headers=headers).status_code == 401
    assert client.post(path, content=body, headers={
        "x-apple-signature": _sign("test-apple-master", body, "hmacsha256"),
    }).status_code == 401

    assert client.post(path, content=body, headers=headers).json()["duplicate"] is False
    assert client.post(path, content=body, headers=headers).json()["duplicate"] is True
    event, = db.query(PlatformEvent).filter_by(target_id=first.id).all()
    assert event.source == "app_store_connect"
    assert json.loads(event.payload)["state"] == "IN_REVIEW"
    assert "private@example.test" not in event.payload
    assert db.query(PlatformEvent).filter_by(target_id=second.id).count() == 0
    assert calls == [[configs[2].id, configs[3].id]]


def test_webhooks_reject_disabled_targets_and_sample_mode(db, event_setup):
    client, github, target, _, _, _, calls = event_setup
    target.enabled = False
    db.commit()
    path = f"/api/events/github/{github.id}"
    body = _github_body()
    headers = _github_headers(body, str(uuid4()))
    assert client.post(path, content=body, headers=headers).status_code == 404

    target.enabled = True
    db.add(Setting(key="sample_instance", value="true"))
    db.commit()
    assert client.post(path, content=body, headers=headers).status_code == 403
    assert db.query(PlatformEvent).filter_by(target_id=target.id).count() == 0
    assert not calls


def test_github_package_settings_validate_scope_and_keep_other_configuration(db, event_setup):
    client, _, target, apple, _, _, _ = event_setup
    target.config = '{"main": true}'
    db.commit()
    assert client.post("/api/auth/login", json={"password": "test-password-123"}).status_code == 200
    path = f"/api/apps/targets/{target.id}"
    config = {"github_packages": [{"name": "  testing/app  "}, {"name": "testing/app"}]}
    response = client.patch(path, json=config)
    assert response.status_code == 200, response.text
    row = next(item for item in response.json()["targets"] if item["id"] == target.id)
    assert row["config"] == {
        "main": True, "packages": [{"name": "testing/app", "type": "container", "owner_type": "org"}],
    }
    assert client.patch(path, json={"github_packages": [{"name": "../secret"}]}).status_code == 422
    assert client.patch(f"/api/apps/targets/{apple.id}", json=config).status_code == 400
    assert client.patch(path, json={"github_packages": []}).status_code == 200
    db.refresh(target)
    assert json.loads(target.config) == {"main": True}
