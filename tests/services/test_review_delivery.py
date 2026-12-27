"""Pending review pages and alerts use the full result set."""

import json
from datetime import datetime, timezone


def test_review_pages_and_alerts(db, monkeypatch):
    from src.models import App, Connection, NotifyChannel, Series, Target
    from src.routers.boards import list_board_apps, pending_reviews
    from src.services import automation

    app = App(key="review-pages", name="Review Test")
    conn = Connection(key="review-pages", provider="apple", name="ASC")
    channel = NotifyChannel(name="Mock webhook", type="webhook")
    db.add_all([app, conn, channel])
    db.flush()
    db.add(Target(app_id=app.id, connection_id=conn.id, external_id="123"))
    now = datetime.now(timezone.utc).isoformat()
    reviews = {str(i): {"created": now, "rating": 1, "body": "Example review"}
               for i in range(25)}
    reviews["3-stars"] = {"created": now, "rating": 3}
    reviews["replied"] = {"created": now, "rating": 3, "responded": True}
    db.add(Series(app_id=app.id, key="apple:review-pages:123:reviews",
                  payload=json.dumps({"reviews": reviews})))
    previous_policy = automation.read(db, "automation", {})
    previous_state = automation.read(db, "alert_status", {})
    automation.write(db, "automation", {"channel_id": channel.id})
    db.commit()
    try:
        app_row = next(a for a in list_board_apps(db) if a["key"] == app.key)
        assert app_row["pending"] == 26
        page_one = pending_reviews(app.key, offset=0, limit=20, db=db)
        page_two = pending_reviews(app.key, offset=20, limit=20, db=db)
        assert page_one["total"] == page_two["total"] == 26
        assert len({r["id"] for r in page_one["items"] + page_two["items"]}) == 26
        messages = []
        monkeypatch.setattr(automation.get_settings(), "report_lang", "en")
        monkeypatch.setattr(automation.notify, "send", lambda _, __, title, body, link: messages.append(body))
        automation.monitor()
        automation.monitor()
        assert len(messages) == 1
        assert "Review Test · App Store · 25 new low-rated reviews" in messages[0].splitlines()
    finally:
        db.expire_all()
        automation.write(db, "automation", previous_policy)
        automation.write(db, "alert_status", previous_state)
        for record in (app, conn, channel):
            db.delete(record)
        db.commit()
