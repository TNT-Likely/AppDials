"""All apps and the daily brief: one detector for alerts, the page and the push.

The scenario follows the roadmap: an App Store app with a release followed by
low ratings, a Play-only app whose reports are late, a GitHub-only app whose
collector fails, and a second app that shares a version name and review IDs
with the first one.
"""

import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from src.models import App, CollectorConfig, Connection, NotifyChannel, Run, Series, Target

TODAY = date(2026, 12, 27)
NOW = datetime(2026, 12, 27, 6, 0, tzinfo=timezone.utc)   # 14:00 in Asia/Shanghai
ZONE = timezone(timedelta(hours=8))


def day(offset):
    return (TODAY + timedelta(days=offset)).isoformat()


def rows(first, last, **fields):
    """Daily rows from first to last, inclusive; offsets are relative to TODAY."""
    return [{"date": day(offset), **fields} for offset in range(first, last + 1)]


def duet_crashes(offset):
    """2 crashes in the week before 12-16, then 8 in the week ending 12-22."""
    if offset in (-18, -13, -11, -10):
        return 1
    return 2 if offset in (-7, -6, -5) else 0


class FrozenDate(date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 27)


class FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


@pytest.fixture
def portfolio_apps(db):
    from src.bootstrap import reconcile_collectors
    from src.services.dashboard.rebuild import rebuild_app

    # Two store teams: every app of one team receives the same sales report days.
    apple = Connection(provider="apple", key="portfolio", name="App Store Connect", credentials_enc="")
    team = Connection(provider="apple", key="second-team", name="Second Team", credentials_enc="")
    play = Connection(provider="play", key="portfolio", name="Google Play", credentials_enc="")
    github = Connection(provider="github", key="portfolio", name="GitHub", credentials_enc="")
    apps = [App(key=key, name=name) for key, name in
            (("notes", "Notes"), ("tracker", "Tracker"), ("library", "Library"), ("duet", "Duet"))]
    db.add_all([apple, team, play, github, *apps])
    db.flush()
    notes, tracker, library, duet = apps
    db.add_all([
        Target(app_id=notes.id, connection_id=apple.id, external_id="1001"),
        Target(app_id=tracker.id, connection_id=play.id, external_id="com.example.tracker"),
        Target(app_id=library.id, connection_id=github.id, external_id="acme/library", config='{"main": true}'),
        # Duet's sales arrive two days later than Notes': its store team reports late.
        Target(app_id=duet.id, connection_id=team.id, external_id="1004"),
        Target(app_id=duet.id, connection_id=play.id, external_id="com.example.duet"),
    ])
    shared = {day(offset): {"1001": {"units": 10, "updates": 2}} for offset in range(-56, 0)}
    snapshot = {"acme/library": {"stars": 42}}
    db.add_all([
        Series(key="apple:portfolio:sales_daily", payload=json.dumps({"days": shared})),
        Series(key="apple:second-team:sales_daily", payload=json.dumps({"days": {
            day(offset): {"1004": {"units": 20, "updates": 4}} for offset in range(-56, -2)}})),
        Series(key="github:portfolio:repos", payload=json.dumps(
            {"latest": snapshot, "history": {day(0): snapshot}})),
    ])
    states = {
        ("notes", "1001"): {
            "versions": {"apps": {"Notes": [
                {"version": "2.1", "state": "READY_FOR_SALE", "created": "2026-12-24T10:00:00Z"}]}},
            "reviews": {"reviews": {
                "r1": {"rating": 1, "created": "2026-12-25T08:00:00Z", "app_version": "2.1", "title": "Crashes"},
                "r2": {"rating": 2, "created": "2026-12-26T08:00:00Z", "app_version": "2.1"},
                "r3": {"rating": 1, "created": "2026-12-26T09:00:00Z"},
                "old": {"rating": 1, "created": day(-8) + "T08:00:00Z"},
                "high": {"rating": 5, "created": "2026-12-26T10:00:00Z"},
            }},
            "analytics_series": {"sessions_daily": rows(-30, -1, sessions=50, duration=900, max_unique=40)},
        },
        ("duet", "1004"): {
            "versions": {"apps": {"Duet": [
                {"version": "2.1", "state": "READY_FOR_SALE", "created": "2026-12-24T10:00:00Z"}]}},
            "reviews": {"reviews": {
                # Same IDs as Notes, different content: the two apps must not mix.
                "r1": {"rating": 2, "created": "2026-12-26T08:00:00Z"},
                "r2": {"rating": 5, "created": "2026-12-26T09:00:00Z"},
            }},
        },
    }
    for (app_key, external_id), state in states.items():
        app = next(app for app in apps if app.key == app_key)
        for name, value in state.items():
            prefix = "second-team" if app_key == "duet" else "portfolio"
            db.add(Series(key=f"apple:{prefix}:{external_id}:{name}", payload=json.dumps(value), app_id=app.id))
    late = rows(-30, -18, installs=5, uninstalls=1, upgrades=2, active_devices=300)
    db.add_all([
        Series(key="play:portfolio:com.example.tracker:series", app_id=tracker.id, payload=json.dumps({
            "installs_daily": late,
            "store_traffic_daily": [{"date": row["date"], "visitors": 40, "acquisitions": 5} for row in late],
            "crashes_daily": [{"date": row["date"], "crashes": 1, "anrs": 0, "rate_pct": None} for row in late],
        })),
        Series(key="play:portfolio:com.example.duet:series", app_id=duet.id, payload=json.dumps({
            "installs_daily": rows(-30, -17, installs=8, uninstalls=1, upgrades=2, active_devices=400),
            "crashes_daily": [
                {"date": row["date"], "crashes": duet_crashes(offset), "anrs": 0, "rate_pct": None}
                for offset, row in enumerate(rows(-30, -5), start=-30)],
        })),
    ])
    db.commit()
    reconcile_collectors()
    config = db.query(Target).filter_by(app_id=library.id).one().connection_id
    github_config = db.query(CollectorConfig).filter_by(connection_id=config, collector_key="github.repos").one()
    db.add_all([Run(collector_key="github.repos", connection_id=config,
                    trace_id=uuid.uuid4().hex, trigger="manual", status="failed",
                    started_at=NOW - timedelta(minutes=index * 30), error="HTTP 403")
                for index in (2, 1)])
    db.commit()
    for app in apps:
        rebuild_app(db, app, as_of=TODAY)
    db.expire_all()
    yield {app.key: app for app in apps} | {"github_config": github_config.id,
                                           "github_connection": config}
    db.expire_all()
    db.query(Run).filter(Run.collector_key == "github.repos", Run.connection_id == config).delete()
    for key in ("apple:portfolio:sales_daily", "apple:second-team:sales_daily", "github:portfolio:repos"):
        db.query(Series).filter_by(key=key).delete()
    for app in db.query(App).filter(App.key.in_([app.key for app in apps])).all():
        db.delete(app)
    for conn in (apple, team, play, github):
        db.delete(conn)
    db.commit()


def items(payload):
    return [item for group in payload["groups"] for item in group["items"]]


def test_detector_feeds_alerts_page_and_brief_the_same_way(db, portfolio_apps):
    from src.services import automation, signals

    found = signals.collect(db, TODAY)
    incidents = automation._incidents(db, TODAY)
    notes, tracker, library, duet = (portfolio_apps[key] for key in ("notes", "tracker", "library", "duet"))
    # Alert incidents keep one key per review so each resolves on its own.
    assert incidents[f"review:{notes.id}:ios:r1"] == "Notes"
    assert incidents[f"review:{duet.id}:ios:r1"] == "Duet"
    assert {key for key in incidents if key.startswith(f"review:{notes.id}:")} == {
        f"review:{notes.id}:ios:{name}" for name in ("r1", "r2", "r3")}
    assert incidents[f"review:{notes.id}:ios:r2"] == "Notes"
    assert f"review:{duet.id}:ios:r2" not in incidents        # five stars are not low ratings
    assert incidents[f"late:{tracker.id}:installs_daily"] == "Tracker · 装机 / 活跃设备 滞后 18 天（预期 16 天）"
    assert incidents[f"{duet.id}:crashes"] == "Duet · Play 崩溃 2 → 8（7 天对比，截至 2026-12-22）"
    assert incidents[f"collector:{portfolio_apps['github_config']}"] == "GitHub · github.repos 连续失败"
    # Nothing fires for the release itself or for data that is merely old.
    assert not any(key.startswith(f"{notes.id}:") for key in incidents)

    summary = signals.digest(found)
    assert summary["alert_count"] == 4 and summary["notice_count"] == 2
    assert [group["category"] for group in summary["groups"]] == [
        "collection", "crash", "review", "delay"]
    review = next(item for item in items(summary) if item["key"] == f"reviews:{notes.id}:ios")
    assert review["text_zh"] == "Notes · App Store · 近 7 天新增 3 条低分评论，其中 2 条来自 2.1（2026-12-24 发版）"
    assert review["text_en"] == ("Notes · App Store · 3 new low ratings in the last 7 days, "
                                 "2 of them on 2.1 (released 2026-12-24)")
    # One alert leads straight to the reviews of that release.
    assert review["href"] == "/releases?app=notes&source=ios&version=2.1&window=7&evidence=reviews"
    assert review["release"] == {"version": "2.1", "date": "2026-12-24", "matched": 2}
    assert {item["id"] for item in review["items"]} == {"r1", "r2", "r3"}
    twin = next(item for item in items(summary) if item["key"] == f"reviews:{duet.id}:ios")
    assert twin["count"] == 1 and twin["href"] == "/reputation?app=duet"
    # Three late feeds from one report batch become one line; the feeds stay reachable.
    delays = next(item for item in items(summary) if item["key"] == "delays:tracker")
    # The most overdue feed names the expectation: crashes should be five days old at most.
    assert delays["text_zh"] == "Tracker · 3 项数据延迟 · 崩溃 滞后 18 天（预期 5 天）"
    assert delays["text_en"] == "Tracker · 3 delayed reports · Crashes 18 days behind (expected 5)"
    assert delays["href"] == "/health?app=tracker" and len(delays["children"]) == 3
    assert all(child["href"] == "/health?app=tracker" for child in delays["children"])


def test_brief_text_groups_and_caps_lines(db, portfolio_apps):
    from src.services import signals

    found = signals.collect(db, TODAY)
    title, text = signals.render(signals.digest(found, limit=signals.MAX_LINES), "zh", TODAY)
    assert title == "AppDials · 每日简报 · 12月27日"
    assert text.splitlines() == [
        "采集问题 · 1",
        "· GitHub · github.repos 连续失败",
        "崩溃异常 · 1",
        "· Duet · Play 崩溃 2 → 8（7 天对比，截至 2026-12-22）",
        "低分评论 · 2",
        "· Notes · App Store · 近 7 天新增 3 条低分评论，其中 2 条来自 2.1（2026-12-24 发版）",
        "· Duet · App Store · 近 7 天新增 1 条低分评论",
        "数据延迟 · 2",
        "· Tracker · 3 项数据延迟 · 崩溃 滞后 18 天（预期 5 天）",
        "· Duet · 2 项数据延迟 · 装机 / 活跃设备 滞后 17 天（预期 16 天）",
    ]
    title, text = signals.render(signals.digest(found, limit=4), "en", TODAY)
    assert title == "AppDials · Daily brief · Dec 27"
    assert text.startswith("Collection · 1\n· GitHub · github.repos failed repeatedly\n")
    assert text.endswith("And 2 more in AppDials")
    assert "Crashes · 1\n· Duet · Play crashes 2 → 8 (7 days ending 2026-12-22)" in text
    assert signals.render(signals.digest([]), "zh", TODAY)[1] == "今天没有需要处理的提醒。"
    assert signals.render(signals.digest([]), "en", TODAY)[1] == "Nothing needs attention today."


def test_ten_similar_reviews_merge_but_stay_readable():
    from src.models import App
    from src.services import signals

    app = App(key="notes", name="Notes")
    reviews = [{"id": f"r{index}", "date": day(-(index % 7)), "rating": 1, "title": f"Review {index}",
                "text": "Broken", "version": "2.1", "code": None, "device": None} for index in range(10)]
    releases = [{"source": "ios", "version": "2.1", "date": day(-3)}]
    group = signals.review_group(app, "ios", reviews, releases, TODAY, 0)
    assert group["count"] == 10 and [item["id"] for item in group["items"]] == [f"r{i}" for i in range(10)]
    assert group["text_zh"].endswith("近 7 天新增 10 条低分评论，其中 7 条来自 2.1（2026-12-24 发版）")
    assert group["href"].endswith("&window=7&evidence=reviews")
    # Day 14 of a rollout still reaches today; day 15 no longer counts as that release.
    assert signals.review_group(app, "ios", reviews, [{"source": "ios", "version": "2.1", "date": day(-13)}],
                                TODAY, 0)["href"].endswith("window=14&evidence=reviews")
    old = signals.review_group(app, "ios", reviews, [{"source": "ios", "version": "2.1", "date": day(-14)}],
                               TODAY, 0)
    assert old["href"] == "/reputation?app=notes" and old["release"] is None
    assert signals.review_group(app, "ios", [], releases, TODAY, 0) is None


def test_one_account_failure_is_one_line_in_each_wording():
    from src.services import signals

    def failure(collector, kind="failed"):
        return {"key": f"{kind}:1", "category": "collection", "level": "alert", "order": 0, "size": 1,
                "apps": ["notes"], "href": "/admin/runs", "connection": 7, "connection_name": "Studio",
                "collector": collector, "kind": kind, "text_zh": "x", "text_en": "x"}

    line = signals.digest([failure("apple.sales"), failure("apple.reviews"), failure("apple.ratings")])
    item = line["groups"][0]["items"]
    assert len(item) == 1 and item[0]["key"] == "collectors:7:failed" and len(item[0]["children"]) == 3
    assert item[0]["text_zh"] == "Studio · 3 个采集器连续失败：apple.sales、apple.reviews、apple.ratings"
    assert item[0]["text_en"] == "Studio · 3 collectors failing: apple.sales, apple.reviews, apple.ratings"
    rebuilt = signals.digest([failure("apple.sales", "rebuild"), failure("apple.reviews", "rebuild")])
    item = rebuilt["groups"][0]["items"][0]
    assert item["key"] == "collectors:7:rebuild" and item["text_zh"] == "Studio · 2 个采集器的看板重建失败：apple.sales、apple.reviews"
    assert item["text_en"] == "Studio · 2 collectors with a failed dashboard rebuild: apple.sales, apple.reviews"
    # A cause with one part today keeps its own sentence and the same name it will have when it grows.
    single = signals.digest([failure("apple.sales")])["groups"][0]["items"][0]
    assert single["key"] == "collectors:7:failed" and single["text_zh"] == "x" and "children" not in single


def test_monitor_alerts_come_from_the_same_detector(db, monkeypatch, portfolio_apps):
    from src.models import Setting
    from src.services import automation

    channel = NotifyChannel(name="Alerts", type="webhook")
    db.add(channel)
    db.flush()
    automation.write(db, "automation", {"channel_id": channel.id})
    db.commit()
    monkeypatch.setattr(automation, "datetime", FrozenDateTime)
    monkeypatch.setattr(automation.get_settings(), "report_lang", "zh")
    messages = []
    monkeypatch.setattr(automation.notify, "send", lambda *args, **kwargs: messages.append(args))
    try:
        automation.monitor()
        lines = messages[0][3].splitlines()
        assert "GitHub · github.repos 连续失败" in lines
        assert "Notes · App Store · 3 条新增低分评论" in lines
        assert "Duet · App Store · 1 条新增低分评论" in lines
        assert "Duet · Play 崩溃 2 → 8（7 天对比，截至 2026-12-22）" in lines
        assert "Tracker · 装机 / 活跃设备 滞后 18 天（预期 16 天）" in lines
        assert len(automation.read(db, "alert_status", {})["active"]) == 11
        automation.monitor()                 # nothing changed: no second push
        assert len(messages) == 1
    finally:
        db.delete(channel)
        db.query(Setting).filter(Setting.key.in_(("automation", "alert_status"))).delete()
        db.commit()


def test_ranking_compares_one_complete_week_on_one_platform():
    from src.services.portfolio import common_window, rank_snapshot, rank_window

    full = {day(offset): 10 for offset in range(-40, 0)}
    lagging = {day(offset): 20 for offset in range(-40, -2)}       # two days behind
    result = rank_window({"notes": full, "duet": lagging, "tracker": {}, "stale": {day(-40): 1, day(-26): 1}})
    assert result["window"] == {"start": "2026-12-18", "end": "2026-12-24", "days": 7}
    # Values are summed over the shared week, not over each app's own latest week.
    assert result["rows"] == [{"key": "duet", "value": 140, "previous": 140, "latest": "2026-12-24", "delta": 0.0},
                              {"key": "notes", "value": 70, "previous": 70, "latest": "2026-12-26", "delta": 0.0}]
    assert result["excluded"] == [{"key": "tracker", "reason": "empty"},
                                  {"key": "stale", "reason": "stale", "latest": "2026-12-01", "behind": 25}]

    gapped = {**full, day(-7): None}
    del gapped[day(-7)]
    result = rank_window({"notes": full, "duet": gapped})
    assert result["window"]["end"] == "2026-12-26" and [row["key"] for row in result["rows"]] == ["notes"]
    assert result["excluded"] == [{"key": "duet", "reason": "gaps", "days": ["2026-12-20"]}]

    # Missing history before the shared week leaves the change unknown instead of zero.
    short = {day(offset): 5 for offset in range(-6, 1)}
    assert rank_window({"a": short})["rows"][0]["previous"] is None
    assert common_window({"a": {day(-3): 1}, "b": {day(-30): 1}})[0] is None
    assert rank_snapshot({"a": 4.5, "b": None, "c": 4.7}) == {
        "window": None, "rows": [{"key": "c", "value": 4.7}, {"key": "a", "value": 4.5}],
        "excluded": [{"key": "b", "reason": "empty"}]}


def test_portfolio_page_data(db, monkeypatch, portfolio_apps):
    from fastapi.testclient import TestClient

    from src.main import app as api
    from src.services import signals

    monkeypatch.setattr(signals, "utc_today", lambda: TODAY)
    client = TestClient(api)
    assert client.get("/api/portfolio").status_code == 401
    assert client.post("/api/auth/login", json={"password": "test-password-123"}).status_code == 200
    payload = client.get("/api/portfolio").json()
    assert set(payload) == {"generated_at", "today", "apps", "digest", "ranking", "totals", "brief"}
    assert payload["today"] == "2026-12-27" and payload["brief"]["enabled"] is False
    rows = {row["key"]: row for row in payload["apps"]}
    duet_id = portfolio_apps["duet"].id
    assert [row["key"] for row in payload["apps"]] == ["notes", "tracker", "library", "duet"]
    assert rows["notes"]["platforms"] == {"ios": True, "play": False, "github": False}
    assert rows["tracker"]["platforms"] == {"ios": False, "play": True, "github": False}
    assert rows["library"]["platforms"] == {"ios": False, "play": False, "github": True}
    assert rows["duet"]["platforms"] == {"ios": True, "play": True, "github": False}
    assert rows["notes"]["weeks"]["downloads"]["current"] == 70
    assert rows["notes"]["weeks"]["downloads"]["end"] == "2026-12-26"
    assert rows["tracker"]["weeks"]["installs"]["current"] == 35
    assert rows["notes"]["low"] == {"ios": 3, "play": 0} and rows["duet"]["low"] == {"ios": 1, "play": 0}
    assert rows["tracker"]["through"] == {"play": "2026-12-09"}
    assert rows["library"]["stars"] == 42 and rows["library"]["through"] == {"github": "2026-12-27"}
    assert rows["duet"]["attention"] == {"alerts": 2, "notices": 1}
    assert rows["tracker"]["attention"] == {"alerts": 0, "notices": 1}
    # One line per cause whether it has one part or several: its name stays the same on later days.
    assert rows["library"]["signals"] == [f"collectors:{portfolio_apps['github_connection']}:failed"]
    assert rows["duet"]["signals"] == [f"{duet_id}:crashes", f"reviews:{duet_id}:ios", "delays:duet"]
    late = [feed for feed in rows["tracker"]["feeds"] if feed["late"]]
    assert [feed["key"] for feed in late] == ["installs_daily", "store_traffic_daily", "crashes_daily"]
    # Every line of the digest points at a page of the app it names.
    for item in items(payload["digest"]):
        assert item["href"].startswith(("/health", "/releases", "/reputation", "/play-ratings", "/trends",
                                        "/play-installs", "/play-stability", "/admin/runs"))
        assert item["apps"] and all(key in rows for key in item["apps"])
    assert payload["digest"]["hidden"] == 0 and payload["digest"]["total"] == 6

    ranking = payload["ranking"]
    assert ranking["downloads"]["window"] == {"start": "2026-12-18", "end": "2026-12-24", "days": 7}
    assert [row["key"] for row in ranking["downloads"]["rows"]] == ["duet", "notes"]
    assert ranking["installs"]["window"]["end"] == "2026-12-09"
    assert [row["key"] for row in ranking["installs"]["rows"]] == ["duet", "tracker"]
    assert [row["key"] for row in ranking["stars"]["rows"]] == ["library"]
    assert [row["key"] for row in ranking["attention"]["rows"]] == ["duet", "library", "notes", "tracker"]
    assert ranking["ios_rating"]["rows"] == []
    assert {row["key"] for row in ranking["ios_rating"]["excluded"]} == {"notes", "duet"}
    # Evidence pages resolve for the app named in the link.
    for item in items(payload["digest"]):
        path, _, query = item["href"].partition("?")
        if path.startswith("/admin/"):
            continue
        assert client.get(f"/api/boards{path}?{query}").status_code == 200, item["href"]


def brief_channel(db):
    channel = NotifyChannel(name="Brief", type="webhook", config_enc="")
    db.add(channel)
    db.flush()
    return channel


@pytest.fixture
def brief_settings(db):
    keys = ("brief", "brief_status", "brief_history", "automation", "alert_status")
    yield
    from src.models import Setting
    db.query(Setting).filter(Setting.key.in_(keys)).delete()
    db.query(NotifyChannel).delete()
    db.commit()


def test_brief_is_sent_once_a_day_and_retries_after_failure(db, monkeypatch, portfolio_apps, brief_settings):
    from src.services import automation, brief_sender

    channel = brief_channel(db)
    automation.write(db, "brief", {"enabled": True, "time": "14:00", "channel_id": channel.id})
    db.commit()
    assert brief_sender.configured(db)
    assert brief_sender.next_run(db, NOW - timedelta(minutes=1)) == (
        datetime(2026, 12, 27, 14, 0, tzinfo=ZONE).isoformat())
    sent = []

    def deliver(kind, config, title, body, link, data=None):
        sent.append((title, body, link, data))
        if len(sent) == 1:
            raise OSError("timeout")

    monkeypatch.setattr(brief_sender.notify, "send", deliver)
    monkeypatch.setattr(brief_sender, "public_url", lambda _: "https://dials.example")
    monkeypatch.setattr(brief_sender.get_settings(), "report_lang", "zh")
    brief_sender.dispatch(NOW - timedelta(minutes=1))
    assert not sent
    brief_sender.dispatch(NOW)
    assert len(sent) == 1 and automation.read(db, "brief_status", {})["status"] == "failed"
    later = NOW + timedelta(minutes=15)
    brief_sender.dispatch(later)
    brief_sender.dispatch(later)
    brief_sender.dispatch(NOW + timedelta(hours=5))
    assert len(sent) == 2, "a failed push is retried, a delivered one is not repeated"
    title, body, link, data = sent[1]
    assert title == "AppDials · 每日简报 · 12月27日" and link == "https://dials.example/#/portfolio"
    assert body.startswith("采集问题 · 1\n· GitHub · github.repos 连续失败")
    assert data["date"] == "2026-12-27" and data["items"][0]["url"] == (
        "https://dials.example/#/admin/runs?collector=github.repos")
    assert data["items"][2]["apps"] == ["notes"] and "items" not in data["items"][2], "review texts stay out of pushes"
    status = automation.read(db, "brief_status", {})
    assert status["status"] == "sent" and status["attempts"] == 2 and status["count"] == 6
    assert brief_sender.next_run(db, later) == datetime(2026, 12, 28, 14, 0, tzinfo=ZONE).isoformat()
    automation.write(db, "brief", {"enabled": True, "time": "23:00", "channel_id": channel.id})
    db.flush()
    assert brief_sender.next_run(db, later) == datetime(2026, 12, 28, 23, 0, tzinfo=ZONE).isoformat()
    automation.write(db, "brief", {"enabled": True, "time": "14:00", "channel_id": channel.id})
    db.commit()
    # Sending by hand does not consume the day's scheduled delivery.
    assert brief_sender.send("manual", later)["status"] == "sent" and len(sent) == 3
    tomorrow = NOW + timedelta(days=1)
    brief_sender.dispatch(tomorrow - timedelta(minutes=1))
    assert len(sent) == 3, "tomorrow's brief waits for its time"
    brief_sender.dispatch(tomorrow)
    lines = sent[3][1].splitlines()
    assert len(sent) == 4 and sent[3][0] == "AppDials · 每日简报 · 12月28日"
    # Still-true problems say how long they have lasted; new and stale ones do not pretend.
    assert "· Tracker · 3 项数据延迟 · 崩溃 滞后 19 天（预期 5 天）（第 2 天）" in lines
    assert "· Duet · 3 项数据延迟 · 装机 / 活跃设备 滞后 18 天（预期 16 天）（第 2 天）" in lines
    assert "· Library · 仓库快照 滞后 1 天（预期 0 天）" in lines and "数据延迟 · 3" in lines
    assert "崩溃异常 · 1" not in lines, "a week that is now too old to act on is dropped"
    history = automation.read(db, "brief_history", [])
    assert [entry["status"] for entry in history] == ["sent", "sent", "sent", "failed"]
    assert history[1]["trigger"] == "manual" and len(history[2]["items"]) == 6
    assert history[2]["items"][0]["href"] == "/admin/runs?collector=github.repos"
    ages = {item["text_zh"]: item["days"] for item in history[0]["items"]}
    assert ages["Library · 仓库快照 滞后 1 天（预期 0 天）"] == 1
    assert all(days == 2 for text, days in ages.items() if "仓库快照" not in text)
    assert brief_sender.next_run(db, tomorrow) == datetime(2026, 12, 29, 14, 0, tzinfo=ZONE).isoformat()


def test_brief_gives_up_after_four_attempts_and_can_stay_quiet(db, monkeypatch, portfolio_apps, brief_settings):
    from src.services import automation, brief_sender

    real_local_now = brief_sender.local_now
    monkeypatch.setattr(brief_sender, "local_now", lambda now=None: real_local_now(now or NOW))
    channel = brief_channel(db)
    automation.write(db, "brief", {"enabled": True, "time": "09:00", "channel_id": channel.id})
    db.commit()
    calls = []

    def fail(*args, **kwargs):
        calls.append(args)
        raise RuntimeError("HTTP 503")

    monkeypatch.setattr(brief_sender.notify, "send", fail)
    for index in range(6):
        brief_sender.dispatch(datetime(2026, 12, 27, 1, 0 + index, tzinfo=timezone.utc))
    assert len(calls) == brief_sender.MAX_ATTEMPTS
    status = automation.read(db, "brief_status", {})
    assert status["status"] == "failed" and status["attempts"] == 4 and "HTTP 503" in status["error"]
    assert brief_sender.next_run(db, NOW) == datetime(2026, 12, 28, 9, 0, tzinfo=ZONE).isoformat()

    # Moving the time does not send a second brief today. A new channel retries a failed day.
    fixed = brief_channel(db)
    db.commit()
    brief_sender.save(db, brief_sender.BriefSettings(enabled=True, time="09:30", channel_id=channel.id))
    assert automation.read(db, "brief_status", {})["status"] == "failed"
    brief_sender.save(db, brief_sender.BriefSettings(enabled=True, time="09:30", channel_id=fixed.id))
    assert automation.read(db, "brief_status", {}) == {}
    db.commit()                                  # the scheduler reads through its own session
    assert brief_sender.next_run(db, NOW) == NOW.astimezone(ZONE).isoformat()
    monkeypatch.setattr(brief_sender.notify, "send", lambda *args, **kwargs: calls.append(args))
    brief_sender.dispatch(NOW)
    assert automation.read(db, "brief_status", {})["status"] == "sent" and len(calls) == 5

    automation.write(db, "brief", {"enabled": True, "time": "09:00", "channel_id": channel.id,
                                   "only_when_needed": True})
    automation.write(db, "brief_status", {})
    db.commit()
    # With nothing to report the brief stays silent, once, and counts the day as done.
    monkeypatch.setattr(brief_sender.signals, "collect", lambda *args, **kwargs: [])
    brief_sender.dispatch(NOW)
    assert len(calls) == 5
    assert automation.read(db, "brief_status", {})["status"] == "skipped"
    assert automation.read(db, "brief_history", [])[0]["status"] == "skipped"
    # A quiet day still confirms delivery when asked to.
    entry = brief_sender.send("manual", NOW)
    assert entry["status"] == "sent" and entry["count"] == 0 and len(calls) == 6


def test_repeated_lines_say_how_long_they_have_lasted():
    from src.services import brief_sender, signals

    def entry(day, *keys):
        return {"date": day.isoformat(), "items": [{"key": key} for key in keys]}

    history = [entry(TODAY, "a", "b", "c"), entry(TODAY, "a", "b"),            # a resend today
               entry(TODAY - timedelta(1), "a", "b"), entry(TODAY - timedelta(2), "a", "x"),
               entry(TODAY - timedelta(4), "a")]                                # a gap ends the streak
    assert brief_sender._ages({"a": 1, "b": 1, "c": 1}, history, TODAY) == {"a": 3, "b": 2, "c": 1}
    line = {"key": "late:1:downloads", "text_zh": "Notes · 每日下载 滞后 3 天",
            "text_en": "Notes · Daily downloads 3 days behind"}
    summary = {"groups": [{"label_zh": "数据延迟", "label_en": "Delayed data", "items": [dict(line, days=4)]}],
               "hidden": 0}
    assert signals.render(summary, "zh", TODAY)[1] == "数据延迟 · 1\n· Notes · 每日下载 滞后 3 天（第 4 天）"
    assert signals.render(summary, "en", TODAY)[1] == "Delayed data · 1\n· Notes · Daily downloads 3 days behind (day 4)"
    summary["groups"][0]["items"] = [line]                  # a line the sender has not dated reads as new
    assert signals.render(summary, "en", TODAY)[1].endswith("days behind")


def test_brief_settings_api(db, monkeypatch, portfolio_apps, brief_settings):
    from fastapi.testclient import TestClient

    from src.main import app as api
    from src.services import brief_sender

    client = TestClient(api)
    assert client.get("/api/notify/brief").status_code == 401
    assert client.post("/api/auth/login", json={"password": "test-password-123"}).status_code == 200
    assert client.post("/api/notify/brief/send").status_code == 400
    assert client.put("/api/notify/brief", json={"enabled": True, "time": "25:00"}).status_code == 422
    assert client.put("/api/notify/brief", json={"enabled": True, "channel_id": 999}).status_code == 400
    channel = client.post("/api/notify/channels", json={"type": "webhook", "name": "Hook"}).json()
    saved = client.put("/api/notify/brief", json={
        "enabled": True, "time": "14:00", "channel_id": channel["id"], "only_when_needed": True})
    assert saved.status_code == 200 and saved.json()["settings"] == {
        "enabled": True, "time": "14:00", "channel_id": channel["id"], "only_when_needed": True}
    assert saved.json()["next_run"] and saved.json()["history"] == []
    sent = []
    monkeypatch.setattr(brief_sender.notify, "send", lambda *args, **kwargs: sent.append(args))
    assert client.post("/api/notify/brief/send").json()["ok"] is True
    assert len(sent) == 1 and sent[0][4] is None, "no public URL configured means no link"
    view = client.get("/api/notify/brief").json()
    assert view["history"][0]["status"] == "sent" and view["status"] == {}
    # A later time today reopens delivery; the scheduler follows the configuration.
    moved = client.put("/api/notify/brief", json={"enabled": True, "time": "23:30", "channel_id": channel["id"]})
    assert moved.status_code == 200 and moved.json()["settings"]["time"] == "23:30"
    assert client.delete(f"/api/notify/channels/{channel['id']}").status_code == 200
    settings = client.get("/api/notify/brief").json()["settings"]
    assert settings["channel_id"] is None and settings["enabled"] is True
    assert brief_sender.configured(db) is False


def test_sample_keeps_failure_visible_without_platform_requests(db, portfolio_apps):
    from fastapi.testclient import TestClient
    from src.main import app as api
    from src.models import Setting
    from src.services import runner, scheduler

    marker = Setting(key="sample_instance", value="true")
    db.add(marker)
    db.commit()
    try:
        with TestClient(api) as client:
            client.post("/api/auth/login", json={"password": "test-password-123"})
            assert not scheduler.next_runs()
            assert runner.execute_all() == []
            collector = db.query(CollectorConfig).filter_by(collector_key="github.repos").first()
            assert client.post(f"/api/collectors/{collector.id}/run").status_code == 403
            assert client.post(f"/api/connections/{collector.connection_id}/test").status_code == 403
            groups = client.get("/api/portfolio").json()["digest"]["groups"]
            assert any(group["category"] == "collection" for group in groups)
    finally:
        db.delete(marker)
        db.commit()
