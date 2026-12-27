from datetime import date
from unittest.mock import Mock

import pytest


def test_analytics_merges_legacy_segments_and_replaces_complete_instances(tmp_path, monkeypatch):
    from appdials_providers.apple import analytics_files
    from src.services.stores import FsRawStore

    raw = FsRawStore(tmp_path)
    prefix = "analytics/App_Sessions_Standard"
    header = "Date\tSessions\n"
    raw.write(f"{prefix}/2026-08-03_0.csv", header + "2026-08-01\t8\n")
    raw.write(f"{prefix}/2026-08-03_1.csv", header + "2026-08-01\t12\n")
    raw.write(f"{prefix}/2026-08-04_0.csv", header + "2026-08-01\t999\n")
    legacy = {"2026-08-03": {"segments": 2}, "2026-08-04": {"segments": 2}}

    def sessions():
        return sum(int(r["Sessions"]) for r in analytics_files.read_report(raw, prefix, legacy))

    assert sessions() == 20
    instance = {"id": "corrected", "attributes": {"processingDate": "2026-08-05"}}
    monkeypatch.setattr(analytics_files, "paged", lambda *args: [
        {"attributes": {"url": f"segment-{i}"}} for i in range(2)])
    fetch = Mock(side_effect=[(header + "2026-08-01\t2\n").encode(), RuntimeError("request failed")])
    monkeypatch.setattr(analytics_files, "http_get", fetch)
    ctx = Mock(raw=raw)
    with pytest.raises(RuntimeError, match="2/2"):
        analytics_files.fetch_instance(ctx, prefix, instance, "ONGOING")
    assert sessions() == 20

    fetch.side_effect = [(header + "2026-08-01\t2\n").encode(), b"Date\tCrashes\n2026-08-01\t20\n"]
    with pytest.raises(RuntimeError, match="2/2"):
        analytics_files.fetch_instance(ctx, prefix, instance, "ONGOING")
    assert sessions() == 20

    fetch.side_effect = [(header + "2026-08-01\t2\n").encode(), (header + "2026-08-01\t20\n").encode()]
    assert analytics_files.fetch_instance(ctx, prefix, instance, "ONGOING")[1] is True
    assert sessions() == 22
    assert analytics_files.fetch_instance(ctx, prefix, instance, "ONGOING")[1] is False


def test_apple_purchase_batch_tracks_confirmed_zero_and_provisional_rows(tmp_path, monkeypatch):
    from appdials_providers.apple import analytics_files
    from appdials_providers.apple.parse import parse_analytics_raw
    from src.services.stores import FsRawStore

    raw = FsRawStore(tmp_path)
    report = "App_Store_Purchases_Standard"
    ctx = Mock(raw=raw)
    monkeypatch.setattr(analytics_files, "paged", lambda *args: [{"attributes": {"url": "segment"}}])
    header = "Date\tPurchases\tProceeds in USD\tSales in USD\tPaying Users\n"
    fetch = Mock(side_effect=[
        (header + "2026-08-02\t0\t-2.5\t-3\t1\n").encode(),
        (header + "2026-08-02\t0\t-2.5\t-3\t1\n").encode(),
    ])
    monkeypatch.setattr(analytics_files, "http_get", fetch)
    instance = {"id": "one", "attributes": {"processingDate": "2026-08-03"}}
    analytics_files.fetch_instance(ctx, f"analytics/{report}", instance, "ONGOING")

    def results():
        settled = set()
        out = parse_analytics_raw(lambda name: analytics_files.read_report(
            raw, f"analytics/{report}", {}, purchase_days=settled) if name == report else [])
        return settled, out["purchases_daily"]

    settled, rows = results()
    assert settled == {"2026-08-01"}
    assert rows == [
        {"date": "2026-08-01", "purchases": 0, "sales_usd": 0, "proceeds_usd": 0},
        {"date": "2026-08-02", "purchases": 0, "sales_usd": -3, "proceeds_usd": -2.5},
    ]
    instance = {"id": "two", "attributes": {"processingDate": "2026-08-04"}}
    analytics_files.fetch_instance(ctx, f"analytics/{report}", instance, "ONGOING")
    assert results() == ({"2026-08-01", "2026-08-02"}, rows)


def test_legacy_and_fresh_sales_distinguish_redownloads_updates_and_other_types():
    from appdials_providers.apple.parse import parse_sales_tsv, sales_entry_metrics

    parsed = parse_sales_tsv(
        "Apple Identifier\tProduct Type Identifier\tUnits\tCountry Code\n"
        "101\t1F\t6\tUS\n101\t3F\t3\tCA\n101\t7F\t2\tUS\n"
        "101\tzz\t7\tGB\n101\tFI1\t1\tCA\n"
    )["101"]
    assert (parsed["units"], parsed["redownloads"], parsed["updates"], parsed["in_app"]) == (6, 3, 2, 1)
    assert parsed["by_country"] == {"US": 6}
    assert parsed["unknown_by_type"] == {"zz": 7}
    legacy = sales_entry_metrics({"units": 14, "updates": 5, "by_type": parsed["by_type"],
                                  "by_country": {"US": 6, "GB": 7, "CA": 1}})
    assert (legacy["units"], legacy["redownloads"], legacy["updates"]) == (6, 3, 2)
    assert not legacy["by_country"]


def test_github_partial_snapshots_and_recovery(db, monkeypatch):
    from appdials_providers.github import collectors
    from src.bootstrap import reconcile_collectors
    from src.models import App, CollectorConfig, Connection, Run, Target
    from src.services import runner
    from src.services.dashboard.build import build
    from src.services.dashboard.reader import StateReader

    conn = Connection(provider="github", key="integrity", name="Example repos")
    app = App(key="gh-partial", name="GitHub")
    db.add_all([conn, app])
    db.flush()
    repos = ["example/a", "example/b"]
    db.add_all([Target(app_id=app.id, connection_id=conn.id, external_id=repo) for repo in repos])
    db.commit()
    reconcile_collectors()
    config = db.query(CollectorConfig).filter_by(connection_id=conn.id, collector_key="github.repos").one()
    day = date(2026, 8, 10)
    failure = None

    def request(path, *args, **kwargs):
        if "releases" in path:
            if failure == "releases":
                raise RuntimeError("Release refresh rate limited")
            return [{"assets": [{"download_count": 4}], "tag_name": "v1.0"}]
        if failure == "all" or (failure == "one" and path.endswith("example/b")):
            raise RuntimeError("Repository rate limited")
        return {"stargazers_count": 90 if path.endswith("example/b") else 10}

    monkeypatch.setattr(collectors, "gh_api", request)
    monkeypatch.setattr(collectors, "_refresh_star_history", lambda *args: False)
    monkeypatch.setattr(collectors.shutil, "which", lambda name: None)
    monkeypatch.setattr(collectors, "today_utc", lambda: day)

    def collect(expected):
        run_id = runner.execute(config.id)
        db.expire_all()
        run = db.get(Run, run_id)
        assert run.status == expected
        assert run.rebuild_status == (None if expected == "failed" else "ok")
        return build(StateReader(db, app), as_of=day)["github"]

    try:
        complete = collect("ok")
        assert complete["stars_history"] == [{"date": "2026-08-10", "value": 100}]
        failure = "releases"
        stale_releases = collect("partial")
        assert stale_releases["latest"][repos[1]]["releases_stale"] is True
        history = StateReader(db, app).conn("github", "repos")["history"]
        assert history["2026-08-10"][repos[1]]["release_downloads_total"] == 4

        failure = "one"
        same_day = collect("partial")
        assert same_day["stars_history"] == complete["stars_history"]
        assert same_day["latest"][repos[1]]["stars"] == 90
        assert same_day["latest"][repos[1]]["stale"] is True
        day = date(2026, 8, 11)
        prior = collect("partial")
        assert prior["stars_history"] == complete["stars_history"]
        failure = "all"
        assert collect("failed") == prior
        failure = None
        recovered = collect("ok")
        assert recovered["stars_history"][-1] == {"date": "2026-08-11", "value": 100}
        assert not recovered["latest"][repos[1]].get("stale")
        db.query(Target).filter_by(app_id=app.id, external_id=repos[1]).delete()
        db.commit()
        unlinked = collect("ok")
        assert set(unlinked["latest"]) == {repos[0]}
        assert unlinked["stars_history"][-1] == {"date": "2026-08-11", "value": 10}
    finally:
        db.delete(app)
        db.commit()
        db.delete(conn)
        db.commit()


def test_apple_replay_cli_uses_raw_files_and_never_calls_apple(db, monkeypatch, capsys):
    import sys

    import cli
    from appdials_providers.apple import collectors
    from src.config import get_settings
    from src.models import App, BoardPayload, Connection, Run, Target
    from src.services.stores import DbStateStore, FsRawStore

    app = App(key="offline-replay", name="Replay")
    conn = Connection(provider="apple", key="offline-replay", name="Apple")
    db.add_all([app, conn])
    db.flush()
    target = Target(app_id=app.id, connection_id=conn.id, external_id="100")
    db.add(target)
    db.commit()
    raw = FsRawStore(get_settings().raw_dir / "apple" / "offline-replay" / "100")
    state = DbStateStore("apple:offline-replay:100", app_id=app.id)
    monkeypatch.setattr(sys, "argv", ["cli.py", "replay-apple", "--app", app.key])
    network = Mock(side_effect=AssertionError("Apple requests are forbidden during offline replay"))
    monkeypatch.setattr(collectors, "_ensure_analytics_requests", network)

    try:
        assert cli.main() == 1
        assert "No complete Apple Analytics data" in capsys.readouterr().out
        raw.write("analytics-weekly/App_Sessions_Standard/2026-08-12_0.csv",
                  "Date\tSessions\tUnique Devices\n2026-08-03\t8\t5\n")
        assert cli.main() == 0
        assert state.load("sessions_period", {})["weekly"] == [
            {"period_start": "2026-08-03", "sessions": 8, "unique_devices": 5},
        ]
        for part, count in enumerate((8, 12)):
            raw.write(f"analytics/App_Sessions_Standard/2026-08-12_{part}.csv",
                      f"Date\tSessions\tUnique Devices\n2026-08-10\t{count}\t5\n")
        assert cli.main() == 0
        assert state.load("analytics_series", {})["sessions_daily"][0]["sessions"] == 20
        assert db.query(BoardPayload).filter_by(app_id=app.id, board_key="engagement").count() == 1
        assert db.query(Run).filter_by(target_id=target.id, trigger="replay", status="ok").count() == 2
        network.assert_not_called()
    finally:
        db.delete(app)
        db.delete(conn)
        db.commit()
