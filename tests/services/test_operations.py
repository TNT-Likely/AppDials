"""跨应用、版本窗口、通知与历史归档的离线回归。"""

import json
import tarfile
from datetime import date

import pytest


def test_default_connection_scoped_to_bindings(db):
    from src.models import App, BoardPayload, Connection, Series, Target
    from src.routers.apps import delete_target
    from src.routers.boards import get_board, list_board_apps
    from src.services.dashboard.rebuild import rebuild_app

    conn = Connection(provider="github", key="default", name="Test repos")
    apps = [App(key=f"multi-{key}", name=f"App {key}") for key in "ABC"]
    db.add_all([conn, *apps])
    db.flush()
    targets = [Target(connection_id=conn.id, app_id=app.id, external_id=repo)
               for app, repo in zip([apps[0], apps[1], apps[1]], ["o/a", "o/b", "o/c"])]
    snapshot = {"o/a": {"stars": 10}, "o/b": {"stars": 60}, "o/c": {"stars": 30}}
    data = Series(key="github:default:repos", payload=json.dumps(
        {"latest": snapshot, "history": {"2026-08-01": snapshot}}))
    db.add_all([*targets, data])
    db.commit()
    try:
        for app in apps:
            rebuild_app(db, app)
        # 模拟旧版缓存，首次读取时应重建。
        db.query(BoardPayload).filter_by(app_id=apps[0].id, board_key="meta").update(
            {"payload": "{}"})
        db.commit()
        assert any(row["name"] == "App A" for row in list_board_apps(db))
        for app, expected in zip(apps, [10, 90, None]):
            result = get_board("community", app.key, db, include_meta=True)
            assert result["app"]["name"] == app.name
            github = result["github"]
            history = github["stars_history"]
            if expected is not None:
                assert history[0]["value"] == expected
                assert sum(r["stars"] for r in github["latest"].values()) == expected
            else:
                assert not history and not github["latest"]
        delete_target(targets[-1].id, db)
        b = get_board("community", apps[1].key, db, include_meta=True)
        assert set(b["github"]["latest"]) == {"o/b"}
    finally:
        db.expire_all()
        db.delete(data)
        for app in apps:
            db.delete(app)
        db.commit()
        db.delete(conn)
        db.commit()


def test_release_windows_and_low_reviews():
    from src.services.dashboard.insights import days_since, retrospect, review_items

    days = days_since(date(2026, 8, 1), 14)
    daily = [{"date": d, "value": 5, "updates": 3} for d in days]
    analytics = {"discovery_daily": [{"date": d, "impressions": 50} for d in days]}
    releases = [{"version": "1.1", "date": days[7]}, {"version": "1.2", "date": days[9]}]
    play = {"version_devices": {days[7]: {"58": 1}, days[-1]: {"58": 60, "55": 40}},
            "crash_days_by_dimension": {days[6]: {"device": {"old": 2}},
                                        days[7]: {"device": {"new": 1}}}}
    reviews = review_items({}, {"reviews": {
        "a": {"submitted": days[9], "version_code": "58", "rating": 2, "text": "同步问题"},
        "b": {"submitted": days[9], "version_code": "55", "rating": 1}}})
    results = {r["version"]: r for r in retrospect(releases, daily, analytics, play, reviews)}
    assert results["1.1"]["overlaps"] == ["1.2"]
    assert results["1.1"]["after"]["conversion"] == 10
    assert results["1.2"]["after"]["count"] is None
    assert results["58"]["after"]["share"] == 60
    assert results["58"]["breakdown"]["device"] == [("new", 1)]
    assert [r["id"] for r in results["58"]["reviews"]] == ["a"]
    independent = retrospect(releases[:1], daily, analytics, {}, [])
    assert independent[0]["overlaps"] == []


@pytest.fixture
def isolated_settings(db):
    from src.models import Setting
    yield
    db.query(Setting).filter(Setting.key.in_(
        ["automation", "alert_status", "backup_history", "backup_inventory"])).delete()
    db.commit()


def test_backup_failure_preserves_verified_copy(db, tmp_path, monkeypatch, isolated_settings):
    from src.services import automation
    from src.services.archive import verify_archive

    destination = tmp_path / "destination"
    destination.mkdir()
    policy = automation.Policy(enabled=True, destination=str(destination), retain=1)
    automation.write(db, "automation", policy.model_dump())
    db.commit()
    first = automation.backup()
    assert first["ok"]
    initial = destination / first["name"]
    assert verify_archive(initial)["db"]
    with tarfile.open(initial) as tar:
        assert ".master_key" not in tar.getnames()

    def fail(*args):
        raise RuntimeError("网盘不可用")

    with monkeypatch.context() as ctx:
        ctx.setattr(automation, "_upload", fail)
        assert not automation.backup()["ok"]
        assert initial.exists()
    last = automation.backup()
    assert last["ok"] and not initial.exists()
    assert (destination / last["name"]).exists()
    assert [item["ok"] for item in automation.read(db, "backup_history", [])] == [True, False, True]


@pytest.mark.parametrize(("lang", "title", "alert", "resolved"), [
    ("en", "AppDials · Alerts", "Reader · github.repos failed repeatedly", "Resolved"),
    ("zh", "AppDials · 运营提醒", "Reader · github.repos 连续失败", "恢复"),
])
def test_alert_delivery_retries_and_recovers(db, monkeypatch, isolated_settings,
                                            lang, title, alert, resolved):
    from src.models import NotifyChannel
    from src.services import automation

    channel = NotifyChannel(name="本地测试", type="webhook")
    db.add(channel)
    db.flush()
    automation.write(db, "automation", {"channel_id": channel.id})
    db.commit()
    incidents = {"collector:4": "Reader · github.repos 连续失败"}
    messages = []
    monkeypatch.setattr(automation.get_settings(), "report_lang", lang)
    monkeypatch.setattr(automation, "_incidents", lambda db, today: dict(incidents))

    def deliver(kind, config, title, body, link):
        messages.append((title, body))
        if len(messages) == 1:
            raise OSError("timeout")

    monkeypatch.setattr(automation.notify, "send", deliver)
    automation.monitor()
    automation.monitor()
    automation.monitor()
    incidents.clear()
    automation.monitor()
    assert messages == [(title, alert), (title, alert), (title, f"{resolved} · {alert}")]
    db.delete(channel)
    db.commit()


def test_period_buckets_require_adjacent_full_intervals():
    from src.services.dashboard.build import bucket_series
    from src.services.dashboard.insights import days_since

    dates = days_since(date(2026, 1, 1), 59)
    sessions = [{"date": day, "sessions": 10} for day in dates]
    months = bucket_series(sessions, "sessions", "month")
    assert months[-1]["delta_pct"] == -9.7
    assert bucket_series(sessions[:-1], "sessions", "month")[-1]["delta_pct"] is None
    weeks = bucket_series(sessions, "sessions")
    assert weeks[1]["delta_pct"] is None
    assert weeks[2]["delta_pct"] == 0


def test_rejected_archive_leaves_database_readable(tmp_path, db):
    from src.models import App
    from src.services.archive import import_archive

    before = db.query(App).count()
    invalid = tmp_path / "broken.tar.gz"
    invalid.write_bytes(b"invalid")
    with pytest.raises(RuntimeError, match="校验失败"):
        import_archive(invalid, force=True)
    db.expire_all()
    assert db.query(App).count() == before


def test_download_totals_and_moving_average_use_calendar_days():
    from src.services.dashboard.build import _kpis, _moving_average

    daily = [
        {"date": day.isoformat(), "value": 10, "updates": 3}
        for day in [date(2026, 11, 30), *(date(2026, 12, n) for n in range(1, 31) if n != 28)]
    ]
    tiles = {item["label"]: item for item in _kpis("", {}, daily, {}, {}, {}, {}, {}, [])}
    assert tiles["近 30 天下载"]["value"] == 290
    assert tiles["近 30 天下载"]["delta"] is None
    assert "29/30" in tiles["近 30 天下载"]["note"]
    assert tiles["近 30 天更新次数"]["value"] == 87
    assert _moving_average(daily)[-1]["value"] is None


def test_finalized_empty_purchase_reports_show_zero():
    from src.services.dashboard.build import _kpis, _purchases

    analytics = {"purchases_complete_days": ["2026-12-01", "2026-12-02"], "purchases_daily": []}
    tiles = {item["label"]: item for item in _kpis("", {}, [], {}, {}, {}, {}, analytics, [])}
    income = tiles["近 90 天收入"]
    assert income["value"] == 0
    assert "2/90" in income["note"]
    assert _purchases(analytics)["last_date"] == "2026-12-02"
