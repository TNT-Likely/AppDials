"""The repair preview, the actual collector and downloaded rows use the same app scope."""

import csv
import io
from dataclasses import replace
from datetime import date
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from appdials_providers import COLLECTORS, RunResult
from appdials_providers.apple import collectors as apple
from src.config import get_settings
from src.models import App, BoardPayload, CollectorConfig, Connection, Run, Series, Setting, Target
from src.services.stores import DbStateStore, FsRawStore


def test_catalog_details_and_import_are_scoped_to_the_selected_app(db, tools):
    client, app, _, _ = tools
    repo = next(target.external_id for target in app.targets if target.connection.provider == "github")
    archive = DbStateStore(f"github:{app.key}")
    archive.save("extended", {
        repo: {"datasets": {"github_actions": {
            "state": "ok", "latest": "2026-12-24", "records": [{"date": "2026-12-24", "workflow": "Release"}],
        }}},
        "other/private": {"datasets": {"github_actions": {
            "state": "ok", "latest": "2026-12-31", "records": [{"date": "2026-12-31", "workflow": "Private"}],
        }}},
    })
    listing = client.get("/api/data/catalog", params={"app": app.key}).json()["datasets"]
    item = next(dataset for dataset in listing if dataset["id"] == "github.extended:github_actions")
    assert item["through"] == "2026-12-24" and item["record_count"] == 1
    query = {"app": app.key, "dataset": item["id"]}
    rows = client.get("/api/data/catalog/records", params=query).json()["rows"]
    assert rows == [{"date": "2026-12-24", "workflow": "Release", "repository": repo}]
    assert client.get("/api/data/catalog/records", params={**query, "format": "json"}).json() == rows

    source = "date,event,currency,tier,amount,count,name\n2026-12-24,renewal,USD,Monthly,5,1,hidden\n"
    query = {"app": app.key, "dataset": "github_sponsors"}
    for preview in ("true", "false", "false"):
        response = client.post("/api/data/catalog/import", params={**query, "preview": preview},
                               files={"file": ("sponsors.csv", source)})
        assert response.status_code == 200 and response.json()["total"] == 1
        details = client.get("/api/data/catalog/records", params={**query, "dataset": "import:github_sponsors"}).json()
        if preview == "true":
            assert details["total"] == 0
        else:
            assert details["total"] == 1 and "name" not in details["columns"]


@pytest.fixture
def tools(db, monkeypatch):
    from src.bootstrap import reconcile_collectors
    from src.main import app as api

    key = f"tools-{uuid4().hex[:8]}"
    app = App(key=key, name="Sketch")
    apple_account = Connection(provider="apple", key=key, name="Studio")
    google = Connection(provider="play", key=key, name="Studio Play")
    github = Connection(provider="github", key=key, name="Studio GitHub")
    db.add_all([app, apple_account, google, github])
    db.flush()
    db.add_all([Target(app_id=app.id, connection_id=connection.id, external_id=external)
                for connection, external in ((apple_account, "101"), (google, "studio.sketch"),
                                             (github, "studio/sketch"), (github, "studio/plugin"))])
    db.commit()
    reconcile_collectors()
    monkeypatch.setattr(apple, "today_utc", lambda: date(2026, 12, 27))
    client = TestClient(api)
    assert client.post("/api/auth/login", json={"password": "test-password-123"}).is_success
    try:
        yield client, app, DbStateStore(f"apple:{key}"), FsRawStore(get_settings().raw_dir / "apple" / key)
    finally:
        db.rollback()
        db.query(Run).filter(Run.connection_id.in_([apple_account.id, google.id, github.id])).delete()
        db.query(Series).filter(Series.key.contains(key)).delete()
        db.delete(app)
        db.delete(apple_account)
        db.delete(google)
        db.delete(github)
        db.commit()


def test_freshness_refresh_scopes_collectors_and_joins_running_work(db, tools, monkeypatch):
    from src.main import app as api

    client, app, _, _ = tools
    targets = {target.connection.provider: target for target in app.targets}
    play = targets["play"]
    github = targets["github"]
    other = App(key=f"{app.key}-other", name="Unrelated")
    db.add(other)
    db.flush()
    other_play = Target(app_id=other.id, connection_id=play.connection_id, external_id="studio.other")
    db.add(other_play)
    db.flush()
    db.add(CollectorConfig(collector_key="play.gcs_reports", target_id=other_play.id))
    db.query(CollectorConfig).filter_by(collector_key="play.reviews", target_id=play.id).one().enabled = False
    running = Run(collector_key="github.repos", connection_id=github.connection_id, trigger="schedule",
                  status="running", trace_id=uuid4().hex)
    db.add(running)
    db.commit()

    calls = []

    def collect(key, ctx):
        calls.append((key, ctx.external_id))
        return RunResult(fetched=1)

    for key, spec in COLLECTORS.items():
        monkeypatch.setitem(COLLECTORS, key, replace(spec, run=lambda ctx, key=key: collect(key, ctx)))

    path = f"/api/data/refresh?app={app.key}"
    try:
        assert TestClient(api).post(path).status_code == 401
        response = client.post(path)
        assert response.status_code == 202, response.text
        runs = [client.get(f"/api/runs/{run_id}").json() for run_id in response.json()["run_ids"]]
        assert [(run["collector_key"], run["status"]) for run in runs] == [
            ("apple.sales", "ok"), ("github.repos", "running"),
            ("apple.analytics", "ok"), ("play.gcs_reports", "ok"),
        ]
        assert runs[1]["id"] == running.id
        assert calls == [
            ("apple.sales", None), ("apple.analytics", "101"), ("play.gcs_reports", "studio.sketch"),
        ]
        assert all(run["rebuild_status"] == "ok" for run in runs if run["id"] != running.id)
        assert db.query(Run).filter_by(collector_key="github.repos", connection_id=github.connection_id).count() == 1

        marker = Setting(key="sample_instance", value="true")
        db.add(marker)
        db.commit()
        try:
            assert client.post(path).status_code == 403
        finally:
            db.delete(marker)
            db.commit()
    finally:
        db.delete(other)
        db.commit()


def report(units):
    return f"Apple Identifier\tProduct Type Identifier\tUnits\n101\t1\t{units}\n"


def test_sales_repair_rechecks_scope_and_restores_only_selected_dates(db, tools, monkeypatch):
    client, app, state, raw = tools
    state.save("sales_daily", {"days": {"2026-12-23": {"202": {"units": 70}},
                                       "2026-12-24": {"_empty": True}}})
    raw.write("sales/2026-12-25.tsv", report(9))
    raw.write("sales/2025-12-25.tsv", report(8))
    fetch = Mock(return_value=report(3))
    monkeypatch.setattr(apple, "_fetch_sales", fetch)
    path = f"/api/data/repair?app={app.key}"
    plan = client.get(path).json()
    assert plan["days"]["2026-12-23"] == "ready"
    assert plan["days"]["2026-12-24"] == "download"
    assert plan["days"]["2026-12-25"] == "local"
    assert plan["days"]["2026-12-27"] == "waiting"
    assert client.get(path + "&month=2025-12-01").json()["days"]["2025-12-26"] == "expired"
    payload = {"app": app.key, "binding": plan["binding"], "source": "sales"}

    def submit(days, expected=409):
        response = client.post("/api/data/repair", json={**payload, "days": days})
        assert response.status_code == expected, response.text
        if expected == 202:
            return client.get("/api/runs/" + str(response.json()["run_id"])).json()

    for day in ("2026-12-23", "2026-12-25", "2026-12-27", "2025-12-26"):
        submit({day: "download"})
    submit({"2026-12-26": "local"})
    fetch.assert_not_called()
    result = submit({"2026-12-24": "download", "2026-12-25": "local"}, 202)
    assert result["status"] == result["rebuild_status"] == "ok"
    assert result["fetched"] == 2
    assert fetch.call_count == 1 and fetch.call_args.args[1:] == ("DAILY", "2026-12-24")
    days = state.load("sales_daily", {})["days"]
    assert days["2026-12-23"] == {"202": {"units": 70}}
    assert days["2026-12-24"]["101"]["units"] == 3
    assert days["2026-12-25"]["101"]["units"] == 9
    assert "2026-12-26" not in days
    assert client.get(path).json()["latest"]["id"] == result["id"]
    submit({"2026-12-24": "download"})
    assert fetch.call_count == 1

    marker = Setting(key="sample_instance", value="true")
    db.add(marker)
    db.commit()
    try:
        submit({"2026-12-26": "download"}, 403)
        assert submit({"2025-12-25": "local"}, 202)["fetched"] == 1
        assert fetch.call_count == 1
    finally:
        db.delete(marker)
        db.commit()


def test_sales_repair_preserves_progress_and_waits_for_existing_runs(db, tools, monkeypatch):
    client, app, state, raw = tools
    plan = client.get(f"/api/data/repair?app={app.key}").json()
    payload = {"app": app.key, "binding": plan["binding"], "source": "sales",
               "days": {f"2026-12-{day}": "download" for day in (23, 24, 25, 26)}}
    fetch = Mock(side_effect=[report(4), None, RuntimeError("Offline")])
    monkeypatch.setattr(apple, "_fetch_sales", fetch)
    conn_id = db.query(Connection).filter_by(provider="apple", key=app.key).one().id
    running = Run(collector_key="apple.sales", connection_id=conn_id, trigger="schedule",
                  status="running", trace_id=uuid4().hex)
    db.add(running)
    db.commit()

    def start():
        value = client.post("/api/data/repair", json=payload)
        assert value.status_code == 202
        return db.get(Run, value.json()["run_id"])

    assert start().status == "skipped"
    fetch.assert_not_called()
    running.status = "ok"
    db.commit()
    result = start()
    assert result.status == "partial" and result.rebuild_status == "ok"
    assert raw.exists("sales/2026-12-23.tsv")
    assert state.load("sales_daily", {})["days"]["2026-12-24"] == {"_empty": True}
    preview = client.get(f"/api/data/repair?app={app.key}").json()
    assert preview["days"]["2026-12-23"] == "ready"
    for day in ("2026-12-24", "2026-12-25", "2026-12-26"):
        assert preview["days"][day] == "download"
    assert fetch.call_count == 3


def test_offline_replay_preserves_history_when_raw_files_are_incomplete(db, tools, monkeypatch):
    client, app, _, raw = tools
    state = DbStateStore(f"apple:{app.key}:101", app.id)
    saved = {"sessions_daily": [{"date": "2026-12-20", "sessions": 5, "max_unique": 2, "duration": 5}]}
    state.save("analytics_series", saved)
    fetch = Mock(side_effect=AssertionError("Offline replay cannot contact Apple"))
    monkeypatch.setattr(apple, "_ensure_analytics_requests", fetch)
    plan = client.get(f"/api/data/repair?app={app.key}").json()
    payload = {"app": app.key, "binding": plan["binding"], "source": "analytics"}
    assert client.post("/api/data/repair", json=payload).status_code == 409
    raw.write("101/analytics/App_Sessions_Standard/2026-12-25.csv",
              "Date\tSessions\tUnique Devices\n2026-12-23\t10\t4\n")
    run = client.post("/api/data/repair", json=payload).json()
    assert db.get(Run, run["run_id"]).status == "failed"
    assert state.load("analytics_series", {}) == saved
    raw.write("101/analytics/App_Sessions_Standard/2026-12-22.csv",
              "Date\tSessions\tUnique Devices\n2026-12-20\t5\t2\n")
    saved["purchases_complete_days"] = ["2026-12-20"]
    state.save("analytics_series", saved)
    run = client.post("/api/data/repair", json=payload).json()
    assert db.get(Run, run["run_id"]).status == "failed"
    assert state.load("analytics_series", {}) == saved
    raw.write("101/analytics/App_Store_Purchases_Standard/2026-12-22.csv",
              "Date\tPurchases\tSales in USD\tProceeds in USD\n2026-12-20\t0\t0\t0\n")
    run = client.post("/api/data/repair", json=payload).json()
    assert db.get(Run, run["run_id"]).status == "ok"
    assert len(state.load("analytics_series", {})["sessions_daily"]) == 2
    assert db.query(BoardPayload).filter_by(app_id=app.id, board_key="health").count() == 1
    fetch.assert_not_called()


def test_date_export_respects_missing_days_products_and_linked_repositories(tools):
    client, app, state, _ = tools
    date1, date2, date3 = "2026-12-20", "2026-12-21", "2026-12-22"
    state.save("sales_daily", {"days": {date1: {"101": {"units": 0}, "202": {"units": 864}},
                                        date2: {"_empty": True}, "2026-12-25": {"101": {"units": 300}}}})
    DbStateStore(f"apple:{app.key}:101", app.id).save("analytics_series", {
        "purchases_daily": [{"date": date1, "purchases": 0, "sales_usd": -1, "proceeds_usd": -.7}],
        "purchases_complete_days": [date1, date3],
        "purchase_products_daily": [
            {"date": date1, "product_id": "sku", "name": "=SUM(1,2)", "purchases": 0, "sales_usd": -1,
             "adjustment_sales_usd": -1, "partial_refund_usd": -1, "private": "hidden"},
            {"date": "2026-12-24", "product_id": "later", "name": "hidden"},
        ],
    })
    DbStateStore(f"play:{app.key}:studio.sketch", app.id).save("series", {
        "installs_daily": [{"date": date2, "installs": 20, "unexpected": "hidden"}],
    })
    DbStateStore(f"github:{app.key}").save("repos", {"history": {
        date2: {"studio/sketch": {"stars": 13}},
        date3: {"studio/sketch": {"stars": 15}, "studio/plugin": {"stars": 4}, "elsewhere": {"stars": 90}},
    }})
    url = f"/api/data/export?start={date1}&end={date3}&app={app.key}"
    response = client.get(url + "&format=json")
    assert response.status_code == 200 and "hidden" not in response.text
    first, gap, last = response.json()
    assert first["date"] == date1 and first["ios_downloads"] == 0
    assert first["ios_partial_refund_usd"] == -1
    assert gap["ios_downloads"] is None and gap["ios_purchases"] is None
    assert gap["play_installs"] == 20 and gap["github_stars"] is None
    assert last["github_stars"] == 19 and last["ios_purchases"] == 0 and last["ios_purchases_complete"]
    assert client.get(url + "&dataset=products&format=json").json()[0]["name"] == "=SUM(1,2)"
    product_csv = client.get(url + "&dataset=products")
    assert "hidden" not in product_csv.text and "attachment" in product_csv.headers["content-disposition"]
    product, = csv.DictReader(io.StringIO(product_csv.text))
    assert product["name"] == "'=SUM(1,2)" and product["sales_usd"] == "-1"
    assert client.get(url.replace(date1, "2026-12-25")).status_code == 400
    assert client.get(url.replace(app.key, "missing-app")).status_code == 404
    assert client.get(url.replace(app.key, "")).status_code == 422
    client.cookies.clear()
    assert client.get(url).status_code == 401
    assert client.get(f"/api/data/repair?app={app.key}").status_code == 401
    assert client.post("/api/data/repair", json={}).status_code == 401


@pytest.mark.parametrize(("filename", "contents"), [
    ("report.json", '[{"date":"2026-12-24","event":{"label":"incorrect shape"},"amount":1,"currency":"USD"}]'),
    ("report.json", '[{"date":"2026-12-24","event":"renewal","currency":"USD","amount":1e1000000}]'),
    ("report.json", '[{"date":"2026-12-24","event":"renewal","currency":"USD","amount":NaN}]'),
    ("report.json", '[' * 1200 + '0' + ']' * 1200),
    ("report.csv", "date,event,event,count\n2026-12-24,duplicate,renewal,1\n"),
])
def test_catalog_import_rejects_invalid_or_out_of_range_rows_without_saving(tools, filename, contents):
    client, app, _, _ = tools
    query = {"app": app.key, "dataset": "github_sponsors"}
    result = client.post("/api/data/catalog/import", params={**query, "preview": "false"},
                         files={"file": (filename, contents)})
    assert result.status_code == 422
    page = client.get("/api/data/catalog/records",
                      params={**query, "dataset": "import:github_sponsors"}).json()
    assert page["total"] == 0
