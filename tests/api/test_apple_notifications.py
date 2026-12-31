from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient

from src.models import App, Connection, PlatformEvent, Target
from src.routers import apple_notifications


def test_notifications_are_verified_scoped_and_deduplicated(db, monkeypatch):
    from src.main import app as api

    app = App(key=f"apple-events-{uuid4().hex[:6]}", name="Apple events test")
    conn = Connection(provider="apple", key=app.key, name="Test")
    target = Target(app=app, connection=conn, external_id="1234")
    db.add(target)
    db.commit()
    event_id = str(uuid4())

    class Verifier:
        def verify_and_decode_notification(self, signed):
            if signed != "signed-fixture":
                raise ValueError("Invalid test signature")
            return SimpleNamespace(
                rawNotificationType="DID_RENEW", rawSubtype=None,
                notificationUUID=event_id, signedDate=int(datetime.now(timezone.utc).timestamp() * 1000),
                data=None,
            )

    def verified_target(_db, received, environment):
        assert received.id == target.id and environment == "production"
        return Verifier(), "com.example.fake"

    path = f"/api/events/app-store-server/{target.id}/production"
    client = TestClient(api)
    try:
        assert client.post(path, json={"signedPayload": "not-configured"}).status_code == 404
        monkeypatch.setattr(apple_notifications, "_verifier", verified_target)
        assert client.post(path, json={"signedPayload": "forged"}).status_code == 400
        assert client.post(path, json={"signedPayload": "signed-fixture"}).json() == {"accepted": True}
        assert client.post(path, json={"signedPayload": "signed-fixture"}).json() == {"accepted": False}
        record = db.query(PlatformEvent).filter_by(source="app_store_server", target_id=target.id).one()
        assert record.kind == "DID_RENEW" and "signed-fixture" not in record.payload
        assert client.post("/api/data/app-store-server/replay", json={}).status_code == 401
    finally:
        db.delete(app)
        db.delete(conn)
        db.commit()
