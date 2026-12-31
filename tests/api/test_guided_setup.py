"""Guided setup can resume after a retry without duplicating bindings."""

from dataclasses import replace

from fastapi.testclient import TestClient


def test_guided_setup_reuses_app_and_target(db, monkeypatch):
    from appdials_providers import PROVIDERS
    from appdials_providers.types import TestResult
    from src.main import app
    from src.models import App, Connection

    def check_repo(ctx):
        assert ctx.external_id == "Example/Notes"
        return TestResult(True, "Repository access verified.", detail={"name": "Notes"})

    monkeypatch.setitem(PROVIDERS, "github", replace(PROVIDERS["github"], test=check_repo))
    client = TestClient(app)
    data = {"app_key": "guided-notes", "app_name": "Guided Notes",
            "external_id": "https://github.com/Example/Notes.git"}
    try:
        assert client.post("/api/apps/setup", json={"connection_id": 1, **data}).status_code == 401
        assert client.post("/api/auth/login", json={"password": "test-password-123"}).status_code == 200
        response = client.post("/api/connections",
                               json={"provider": "github", "name": "Guided", "key": "guided-test"})
        assert response.status_code == 200
        conn_id = response.json()["id"]
        checked = client.post(f"/api/connections/{conn_id}/test-target", json={"external_id": data["external_id"]})
        assert checked.json()["detail"]["external_id"] == "Example/Notes"

        data["connection_id"] = conn_id
        response = client.post("/api/apps/setup", json=data)
        assert response.status_code == 200
        binding = response.json()
        target_id = binding["target"]["id"]
        retry = client.post("/api/apps/setup", json={**data, "external_id": "example/notes"})
        assert retry.status_code == 200
        assert retry.json() == binding
        collectors = client.get("/api/collectors", params={"target_id": target_id}).json()
        assert {row["collector_key"] for row in collectors} == {"github.repos", "github.extended"}
        assert all(row["last_run_id"] is None for row in collectors)
        assert client.get("/api/boards/community", params={"app": "guided-notes"}).status_code == 200
    finally:
        for row in db.query(App).filter_by(key="guided-notes").all():
            db.delete(row)
        for row in db.query(Connection).filter_by(key="guided-test").all():
            db.delete(row)
        db.commit()


def test_only_one_active_store_target_with_history_preserved(db):
    from src.main import app
    from src.models import App, Connection, Series

    client = TestClient(app)
    assert client.post("/api/auth/login", json={"password": "test-password-123"}).status_code == 200
    conn = Connection(provider="apple", name="Guided Store", key="guided-store")
    row = App(key="guided-store-notes", name="Guided Store Notes")
    db.add_all([conn, row])
    db.commit()
    history = Series(key="apple:guided-store:10001:analytics_series", payload="{}")
    db.add(history)
    db.commit()
    try:
        settings = {"app_id": row.id, "connection_id": conn.id}
        first = client.post("/api/apps/setup", json={**settings, "external_id": "10001"})
        assert first.status_code == 200
        target_id = first.json()["target"]["id"]
        assert first.json()["target"]["config"] == {"create_analytics_requests": False}
        conflict = client.post("/api/apps/setup", json={**settings, "external_id": "10002"})
        assert conflict.status_code == 409
        assert client.patch(f"/api/apps/targets/{target_id}", json={"enabled": False}).status_code == 200
        second = client.post("/api/apps/setup", json={**settings, "external_id": "10002"})
        assert second.status_code == 200
        assert client.patch(f"/api/apps/targets/{target_id}", json={"enabled": True}).status_code == 409
        assert db.query(Series).filter_by(key=history.key).one().payload == "{}"
    finally:
        db.delete(history)
        db.delete(row)
        db.delete(conn)
        db.commit()
