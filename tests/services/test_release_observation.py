"""Exercise the rollout workflow with provider series in an isolated database."""

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from src.models import App, Connection, NotifyChannel, ReleaseDelivery, ReleaseWatch, Series, Target


@pytest.fixture
def observed_app(db):
    app = App(key="release-observation-test", name="Release Observation Test")
    connection = Connection(provider="apple", key="release-observation-test", name="Apple", credentials_enc="")
    channel = NotifyChannel(name="Test webhook", type="webhook", config_enc="")
    db.add_all([app, connection, channel])
    db.flush()
    db.add(Target(app_id=app.id, connection_id=connection.id, external_id="101"))
    dates = [(date(2026, 7, 1) + timedelta(days=i)).isoformat() for i in range(44)]
    sales = {"days": {day: {"101": {"units": 10 if day < "2026-07-27" else 12,
                                    "updates": 5, "by_country": {"US": 6, "GB": 4}}}
                      for day in dates if day != "2026-07-29"}}
    prefix = "apple:release-observation-test:"
    sale_series = Series(key=prefix + "sales_daily", payload=json.dumps(sales))
    db.add(sale_series)
    for key, value in {
        "versions": {"apps": {"App": [
            {"version": "1.0", "state": "REMOVED_FROM_SALE", "created": "2026-07-15T10:00:00Z"},
            {"version": "1.1", "state": "READY_FOR_SALE", "created": "2026-07-25T10:00:00Z"},
            {"version": "1.1.1", "state": "READY_FOR_DISTRIBUTION", "created": "2026-07-28T10:00:00Z"},
            {"version": "2.0", "state": "PREPARE_FOR_SUBMISSION", "created": "2026-07-29T10:00:00Z"},
            {"version": "2.1", "state": "PROCESSING_FOR_DISTRIBUTION", "created": "2026-07-30T10:00:00Z"},
            {"version": "2.2", "state": "PREORDER_READY_FOR_SALE", "created": "2026-08-01T10:00:00Z"},
            {"version": "oops", "state": "READY_FOR_DISTRIBUTION", "created": "invalid"},
        ]}},
        "reviews": {"reviews": {
            "exact": {"rating": 1, "app_version": "1.1", "created": "2026-07-28T10:00:00Z"},
            "other": {"rating": 1, "app_version": "1.0", "created": "2026-07-28T10:00:00Z"},
            "concurrent": {"rating": 2, "created": "2026-07-27T20:00:00Z"},
        }},
        "analytics_series": {
            "discovery_daily": [{"date": day, "impressions": 120} for day in dates],
            "crashes_daily": [{"date": day, "crashes": 4} for day in dates],
            "crash_days_by_version": {day: {"1.1": 2} for day in dates if day >= "2026-07-27"},
        },
    }.items():
        db.add(Series(key=prefix + "101:" + key, payload=json.dumps(value), app_id=app.id))
    db.commit()
    yield app, sale_series, channel
    db.delete(app)
    db.delete(sale_series)
    db.delete(connection)
    db.delete(channel)
    db.commit()


def test_release_api_and_manual_dates(db, observed_app):
    from fastapi.testclient import TestClient

    from src.main import app as api

    app, _, channel = observed_app
    client = TestClient(api)
    qs = {"app": app.key, "source": "ios", "version": "1.1", "days": 3}
    path = "/api/releases/observation"
    assert client.get(path, params=qs).status_code == 401
    assert client.post("/api/auth/login", json={"password": "test-password-123"}).status_code == 200
    assert client.get(path, params={**qs, "days": 2}).status_code == 422
    for version in ("2.0", "2.1", "2.2", "oops"):
        assert client.get(path, params={**qs, "version": version}).status_code == 404
    assert client.get(path, params={**qs, "version": "1.0"}).status_code == 200
    assert client.get(path, params=qs).json()["date_source"] == "version_created"
    body = {"app": app.key, "source": "ios", "version": "1.1", "date": "2026-07-27",
            "timezone": "Asia/Shanghai", "note": "Phased on Monday",
            "notification": {"channel_id": channel.id, "checkpoints": [3, 7], "send_correction": True}}
    assert client.put(path, json={**body, "timezone": "../UTC"}).status_code == 422
    assert client.put(path, json={**body, "notification": {"channel_id": channel.id}}).status_code == 422
    saved = client.put(path, params={"days": 3}, json=body)
    assert saved.status_code == 200, saved.text
    data = saved.json()
    assert data["date_source"] == "manual" and data["observed_date"] == "2026-07-25"
    assert data["observed_timestamp"] == "2026-07-25T10:00:00Z"
    assert data["date"] == "2026-07-27" and data["note"] == "Phased on Monday"
    assert data["overlaps"] == ["1.1.1"]
    assert data["weekday_mismatch"]
    assert data["previous"]["version"] == "1.0"
    assert data["before"]["count"] == 30 and data["previous"]["after"]["count"] == 30
    assert data["after"]["count"] is None and data["after"]["observed"]["count"] == 24
    assert data["coverage"]["after"]["count"] == 2 and data["after"]["latest"]["count"] == "2026-07-28"
    assert data["after"]["conversion"] is None and data["after"]["version_crashes"] == 6
    assert {r["id"]: r["attribution"] for r in data["reviews"]} == {
        "exact": "version", "concurrent": "concurrent",
    }
    event = client.post("/api/releases/events", json={
        "app": app.key, "source": "ios", "date": "2026-07-28", "kind": "campaign", "title": "Promotion"})
    assert event.status_code == 201
    assert client.get(path, params=qs).json()["events"] == [event.json()]
    payload = client.get("/api/boards/releases", params={"app": app.key}).json()
    assert next(r for r in payload["retrospective"] if r["version"] == "1.1")["date"] == "2026-07-27"
    assert "2.0" not in {r["version"] for r in payload["retrospective"]}
    assert client.delete(f"/api/releases/events/{event.json()['id']}",
                         params={"app": "unknown"}).status_code == 404
    assert client.delete(f"/api/releases/events/{event.json()['id']}", params={"app": app.key}).status_code == 204
    assert client.get(path, params=qs).json()["events"] == []
    assert client.put(path, params={"days": 14}, json={**body, "date": None}).json()["date"] == "2026-07-25"


def test_checkpoints_deduplicate_and_update_after_missing_report(db, observed_app, monkeypatch):
    from src.services import release_checkpoints

    app, sales, channel = observed_app
    watch = ReleaseWatch(app_id=app.id, source="ios", external_id="101", version="1.1",
                         timezone="UTC", rollout_date=date(2026, 7, 27), note="",
                         channel_id=channel.id, enabled_at=datetime(2026, 7, 26), checkpoint_days="[3]",
                         send_correction=True)
    db.add(watch)
    db.commit()
    sent = []
    monkeypatch.setattr(release_checkpoints.notify, "send", lambda *args: sent.append(args))
    monkeypatch.setattr(release_checkpoints, "public_url", lambda _: "https://appdials.example")
    before_due = datetime(2026, 7, 29, 23, 59, tzinfo=timezone.utc)
    due = before_due + timedelta(minutes=1)
    release_checkpoints.dispatch(now=before_due)
    assert not sent
    release_checkpoints.dispatch(now=due)
    release_checkpoints.dispatch(now=due)
    assert len(sent) == 1 and "Pending" in sent[0][3] and "24" in sent[0][3]
    assert sent[0][4].endswith("#/releases?app=release-observation-test&source=ios&version=1.1&window=3")
    payload = json.loads(sales.payload)
    payload["days"]["2026-07-29"] = {"101": {"units": 12, "updates": 5}}
    sales.payload = json.dumps(payload)
    db.commit()
    release_checkpoints.dispatch(now=due + timedelta(days=1))
    release_checkpoints.dispatch(now=due + timedelta(days=1))
    assert len(sent) == 2 and "Data complete" in sent[1][2] and "36" in sent[1][3]
    assert db.query(ReleaseDelivery).filter_by(watch_id=watch.id).count() == 2


def test_apple_crash_parser_and_play_vitals_coverage():
    from appdials_providers.apple.crashes import parse_crashes
    from src.services.dashboard.insights import ReleaseSeries, _period
    from src.services.releases import _vitals_crash_rates

    parsed = parse_crashes([
        {"Date": "2026-07-27", "App Version": "1", "Crashes": "2"},
        {"Date": "2026-07-27", "App Version": "1", "Crashes": "7"},
        {"Date": "2026-07-27", "App Version": "2", "Crashes": "5"},
        {"Date": "2026-07-28", "App Version": "1", "Crashes": ""},
    ])
    assert parsed["crashes_daily"] == [{"date": "2026-07-27", "crashes": 14}]
    assert parsed["crash_days_by_version"] == {"2026-07-27": {"1": 9, "2": 5}}
    rates = _vitals_crash_rates({"crashRateMetricSet": {"rows": [
        {"startTime": {"year": 2026, "month": 7, "day": day}, "aggregationPeriod": "DAILY",
         "metrics": [{"metric": "crashRate", "decimalValue": {"value": rate}},
                     {"metric": "distinctUsers", "decimalValue": {"value": users}}]}
        for day, rate, users in ((27, "0.02", "100"), (28, "0.01", "300"))
    ]}})
    from src.services.dashboard.insights import release_catalog

    play = {
        "installs_daily": [{"date": "2026-07-27", "active_devices": 1500},
                           {"date": "2026-07-28", "active_devices": 2500}],
        "crashes_daily": [{"date": "2026-07-27", "crashes": 3}, {"date": "2026-07-28", "crashes": 5}],
        "version_adoption_daily": [{"date": "2026-07-27", "series": {"90": 250, "?": 100}, "other": 150}],
    }
    catalog, devices = release_catalog([], play)
    assert [release["version"] for release in catalog["play"]] == ["90"]
    data = ReleaseSeries("play", [], {}, play, devices, [], rates)
    assert data.points(date(2026, 7, 27), 1, "90")[0]["share"] == 50
    covered = _period(data.points(date(2026, 7, 27), 2, "90"), detailed=True)
    assert covered["crash_rate"] == 1.25
    assert covered["crashes_per_1000_devices"] == 2
    incomplete = _period(data.points(date(2026, 7, 27), 3, "90"), detailed=True)
    assert incomplete["crash_rate"] is None
    assert incomplete["crashes_per_1000_devices"] is None
    assert incomplete["metric_coverage"]["crashes_per_1000_devices"] == 2
