"""Unit and integration tests for AppDials v0.11.0 features."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import pytest


# ---------------------------------------------------------------------------
# Wave 1: Provider fixes & new parsers
# ---------------------------------------------------------------------------


def test_apple_allowlist_excludes_sessions_context():
    from appdials_providers.apple.collectors import REPORT_ALLOWLIST

    assert "App Sessions Standard" in REPORT_ALLOWLIST
    assert "App Sessions Detailed" in REPORT_ALLOWLIST
    assert "App Sessions Context" not in REPORT_ALLOWLIST


def test_apple_subscriptions_finance_and_diagnostics_parsers():
    from appdials_providers.apple.parse import (
        parse_finance_tsv,
        parse_perf_power_metrics,
        parse_subscription_event_tsv,
        parse_subscription_tsv,
    )

    sub_tsv = (
        "App Apple ID\tSubscription Name\tActive Standard Price Subscriptions\t"
        "Active Free Trial Introductory Offer Subscriptions\tGrace Period\tBilling Retry\n"
        "64001\tPlus Monthly\t12\t4\t1\t2\n"
        "64001\tPlus Yearly\t8\t1\t0\t0\n"
    )
    subs = parse_subscription_tsv(sub_tsv)
    assert subs["64001"]["active_paid"] == 20
    assert subs["64001"]["free_trial"] == 5
    assert subs["64001"]["grace_period"] == 1
    assert subs["64001"]["billing_retry"] == 2
    assert len(subs["64001"]["products"]) == 2

    evt_tsv = (
        "App Apple ID\tEvent\tQuantity\n"
        "64001\tSubscribe\t3\n"
        "64001\tStart Introductory Offer\t5\n"
        "64001\tPaid Subscription from Introductory Offer\t2\n"
        "64001\tRenew\t9\n"
        "64001\tCancel\t1\n"
        "64001\tRefund\t1\n"
    )
    evts = parse_subscription_event_tsv(evt_tsv)
    assert evts["64001"] == {
        "subscribe": 3,
        "trial_start": 5,
        "trial_convert": 2,
        "renew": 9,
        "cancel": 1,
        "refund": 1,
    }

    fin_tsv = (
        "Apple Identifier\tPartner Share Currency\tQuantity\tExtended Partner Share\n"
        "64001\tUSD\t10\t25.40\n"
        "64001\tUSD\t2\t5.10\n"
        "64001\tEUR\t4\t9.80\n"
    )
    fin = parse_finance_tsv(fin_tsv)
    by_cur = {r["currency"]: r for r in fin["64001"]}
    assert by_cur["USD"]["units"] == 12
    assert by_cur["USD"]["proceeds"] == pytest.approx(30.50)
    assert by_cur["EUR"]["proceeds"] == pytest.approx(9.80)

    perf = parse_perf_power_metrics({
        "productData": [{
            "platform": "iOS",
            "metricCategories": [{
                "identifier": "LAUNCH",
                "metrics": [{
                    "identifier": "launchTime",
                    "unit": {"displayName": "ms"},
                    "datasets": [{
                        "filterCriteria": {"percentile": "percentile.fifty", "device": "iPhone16,1"},
                        "points": [{"version": "2.4.0", "value": 410.5}],
                    }],
                }],
            }],
        }]
    })
    assert len(perf) == 1
    assert perf[0]["category"] == "LAUNCH"
    assert perf[0]["version"] == "2.4.0"
    assert perf[0]["value"] == pytest.approx(410.5)


def test_apple_active_by_territory_90d():
    from appdials_providers.apple.parse import parse_analytics_raw

    rows = [
        {"Date": "2026-12-01", "Territory": "US", "Unique Devices": "10", "Sessions": "30"},
        {"Date": "2026-12-02", "Territory": "US", "Unique Devices": "20", "Sessions": "60"},
        {"Date": "2026-12-01", "Territory": "CN", "Unique Devices": "40", "Sessions": "120"},
        {"Date": "2026-12-02", "Territory": "CN", "Unique Devices": "40", "Sessions": "100"},
    ]
    parsed = parse_analytics_raw(lambda name: rows if name == "App_Sessions_Standard" else [])
    terr = parsed["active_by_territory_90d"]
    assert terr[0] == {"name": "CN", "value": 40.0}
    assert terr[1] == {"name": "US", "value": 15.0}


def test_play_commerce_and_vitals_parsers():
    from appdials_providers.play.parse import parse_play_commerce, parse_vitals

    sales_csv = (
        "Order Charged Date,Package ID,SKU ID,Product Title,Financial Status,"
        "Currency of Sale,Charged Amount,Item Price\n"
        "2026-12-01,com.test.app,pro_mo,Pro Monthly,Charged,USD,2.99,2.99\n"
        "2026-12-01,com.test.app,pro_mo,Pro Monthly,Charged,EUR,2.50,2.50\n"
        "2026-12-01,com.test.app,pro_mo,Pro Monthly,Refunded,USD,-2.99,-2.99\n"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("salesreport_202612.csv", sales_csv.encode("utf-8"))
    commerce = parse_play_commerce(
        [("sales/salesreport_202612.zip", buf.getvalue())],
        [],
        [],
        "com.test.app",
    )
    assert len(commerce["daily"]) == 1
    d0 = commerce["daily"][0]
    assert d0["date"] == "2026-12-01"
    assert d0["orders"] == 2
    assert d0["refunds"] == 1
    # Never fake FX conversion: USD stays 0.00 (2.99 - 2.99), EUR tracked separately
    assert d0["sales_by_currency"]["EUR"] == pytest.approx(2.50)

    vitals = parse_vitals({
        "crashRateMetricSet": {"rows": [{
            "startTime": {"year": 2026, "month": 12, "day": 1},
            "metrics": [
                {"metric": "crashRate", "decimalValue": {"value": "0.0042"}},
                {"metric": "distinctUsers", "decimalValue": {"value": "1200"}},
            ],
        }]},
        "anrRateMetricSet": {"rows": [{
            "startTime": {"year": 2026, "month": 12, "day": 1},
            "metrics": [{"metric": "anrRate", "decimalValue": {"value": "0.0015"}}],
        }]},
        "slowStartRateMetricSet": {"rows": [{
            "startTime": {"year": 2026, "month": 12, "day": 1},
            "metrics": [{"metric": "slowStartRate", "decimalValue": {"value": "0.032"}}],
        }]},
        "errorIssues": {"errorIssues": [{
            "name": "apps/com.test/errorIssues/e1",
            "type": "CRASH",
            "cause": "NullPointerException",
            "location": "Main.kt:12",
            "distinctUsers": "42",
            "errorReportCount": "99",
            "firstAppVersion": {"versionCode": "10"},
            "lastAppVersion": {"versionCode": "12"},
        }]},
    })
    assert len(vitals["vitals_daily"]) == 1
    assert vitals["vitals_daily"][0]["crash_rate_pct"] == pytest.approx(0.42)
    assert vitals["vitals_daily"][0]["anr_rate_pct"] == pytest.approx(0.15)
    assert vitals["vitals_daily"][0]["slow_start_pct"] == pytest.approx(3.2)
    assert vitals["error_issues"][0]["distinct_users"] == 42


def test_github_traffic_archive_merge_and_anonymous_star_guard(monkeypatch):
    from appdials_providers.github import collectors

    prior = {
        "status": "ok",
        "daily": {"2026-11-01": {"views": 100, "views_uniques": 40, "clones": 10, "clones_uniques": 5}},
        "referrers_history": [],
    }
    merged = collectors.merge_traffic_history(
        prior,
        {"count": 50, "uniques": 20, "views": [
            {"timestamp": "2026-11-01T00:00:00Z", "count": 120, "uniques": 45},
            {"timestamp": "2026-12-01T00:00:00Z", "count": 50, "uniques": 20},
        ]},
        {"count": 12, "uniques": 6, "clones": [
            {"timestamp": "2026-12-01T00:00:00Z", "count": 12, "uniques": 6},
        ]},
        [{"referrer": "github.com", "count": 30, "uniques": 15}],
        [{"path": "/o/r", "title": "README", "count": 40, "uniques": 20}],
        today="2026-12-02",
        updated_at="2026-12-02T00:00:00Z",
    )
    assert set(merged["daily"]) == {"2026-11-01", "2026-12-01"}
    assert merged["daily"]["2026-11-01"]["views"] == 120
    assert merged["views_14d"] == 50

    # Anonymous >500 stars must skip stargazer pagination cleanly
    monkeypatch.setattr(collectors.shutil, "which", lambda _: None)
    called = []
    monkeypatch.setattr(collectors, "gh_api", lambda *a, **kw: called.append(a))
    res = collectors._refresh_star_history(Mock(), "owner/bigrepo", "", 3190, {})
    assert res is False
    assert called == []


# ---------------------------------------------------------------------------
# Wave 2: Same-month stickiness, baseline auto-purge, 0-review status
# ---------------------------------------------------------------------------


def test_engagement_same_month_stickiness_and_no_cross_month_division():
    from src.services.dashboard.build import _engagement

    aging_dec = [{"date": f"2026-12-{d:02d}", "31+ days": 200} for d in range(1, 26)]
    # MAU is from July while aging is December -> stickiness MUST be None
    mismatch = _engagement(
        analytics={"active_aging": aging_dec},
        sessions_period={"monthly": [{"period_start": "2026-07-01", "unique_devices": 681, "sessions": 1000}]},
    )
    assert mismatch["dau_optin"] == 200.0
    assert mismatch["mau_optin"] == 681
    assert mismatch["stickiness_pct"] is None
    assert mismatch["real_mau_estimate"] is None

    # MAU is from December with 25 days of December aging -> 200 / 1000 = 20.0%
    matched = _engagement(
        analytics={"active_aging": aging_dec},
        sessions_period={"monthly": [{"period_start": "2026-12-01", "unique_devices": 1000, "sessions": 4000}]},
    )
    assert matched["stickiness_pct"] == 20.0
    assert matched["stickiness_month"] == "2026-12"


def test_purge_legacy_baselines_and_endpoint(db):
    from fastapi.testclient import TestClient

    from src.bootstrap import purge_legacy_baselines
    from src.main import app
    from src.models import Series

    keys = ["apple:test-purge:123:baseline", "play:test-purge:com.p:baseline"]
    try:
        for k in keys:
            db.add(Series(key=k, payload=json.dumps({"mau_optin": 681})))
        db.commit()

        deleted = purge_legacy_baselines(rebuild=False)
        assert deleted >= 2
        db.expire_all()
        assert db.query(Series).filter(Series.key.in_(keys)).count() == 0
        # Idempotent second run
        assert purge_legacy_baselines(rebuild=False) == 0

        # HTTP endpoint requires auth and works when logged in
        client = TestClient(app)
        assert client.post("/api/data/purge-legacy").status_code == 401
        client.post("/api/auth/login", json={"password": "test-password-123"}).raise_for_status()
        db.add(Series(key=keys[0], payload=json.dumps({"old": True})))
        db.commit()
        r = client.post("/api/data/purge-legacy")
        assert r.status_code == 200
        body = r.json()
        assert body["purged_baselines"] >= 1
        assert keys[0] in body["deleted_keys"]
    finally:
        db.query(Series).filter(Series.key.in_(keys)).delete(synchronize_session=False)
        db.commit()


# ---------------------------------------------------------------------------
# Wave 2: Per-app alert rules, quiet hours, ack/unack
# ---------------------------------------------------------------------------


def test_alert_rules_quiet_hours_and_ack_api(db):
    from fastapi.testclient import TestClient

    from src.main import app
    from src.models import Setting
    from src.services.automation import QuietHours, in_quiet_hours

    qh = QuietHours(enabled=True, start="23:00", end="08:00", timezone="UTC")
    assert in_quiet_hours(qh, datetime(2026, 12, 30, 23, 30, tzinfo=timezone.utc)) is True
    assert in_quiet_hours(qh, datetime(2026, 12, 31, 7, 59, tzinfo=timezone.utc)) is True
    assert in_quiet_hours(qh, datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)) is False

    client = TestClient(app)
    client.post("/api/auth/login", json={"password": "test-password-123"}).raise_for_status()
    try:
        r = client.get("/api/notify/alert-rules")
        assert r.status_code == 200
        assert "rules" in r.json() and "active_alerts" in r.json()

        put_res = client.put("/api/notify/alert-rules", json={
            "quiet_hours": {"enabled": True, "start": "23:00", "end": "08:00", "timezone": "Asia/Shanghai"},
            "default_channel_id": None,
            "apps": {
                "demo-app": {
                    "enabled": True,
                    "low_rating_max": 3,
                    "instant_low_rating": True,
                    "crash_rate_pct": 1.5,
                    "download_drop_pct": 40,
                    "late_report_alert": False,
                }
            },
        })
        assert put_res.status_code == 200
        saved = put_res.json()["rules"]
        assert saved["quiet_hours"]["enabled"] is True
        assert saved["apps"]["demo-app"]["crash_rate_pct"] == 1.5
        assert saved["apps"]["demo-app"]["late_report_alert"] is False

        ack_res = client.post("/api/notify/alerts/ack", json={
            "app_key": "demo-app",
            "alert_key": "demo:crashes",
            "hours": 24,
            "note": "investigating",
        })
        assert ack_res.status_code == 200
        assert "demo-app:demo:crashes" in ack_res.json()["acks"]

        unack_res = client.delete("/api/notify/alerts/ack", params={"app_key": "demo-app", "alert_key": "demo:crashes"})
        assert unack_res.status_code == 200
        assert "demo-app:demo:crashes" not in unack_res.json()["acks"]
    finally:
        db.query(Setting).filter(Setting.key.in_(["alert_rules", "alert_acks"])).delete(synchronize_session=False)
        db.commit()


# ---------------------------------------------------------------------------
# Wave 2: Inbox templates, anonymized GitHub issue draft, Phased Release anchor
# ---------------------------------------------------------------------------


def test_inbox_templates_and_anonymized_issue_and_phased_release(db):
    from fastapi.testclient import TestClient

    from src.main import app
    from src.models import App, Connection, Series, Setting, Target
    from src.security import encrypt_credentials
    from src.services.releases import ReleaseObservations

    client = TestClient(app)
    client.post("/api/auth/login", json={"password": "test-password-123"}).raise_for_status()

    app_row = None
    conns = []
    series_keys = []
    try:
        # 1. Templates default + save + reload
        t_res = client.get("/api/inbox/templates")
        assert t_res.status_code == 200
        assert len(t_res.json()["templates"]) >= 1

        p_res = client.put("/api/inbox/templates", json={
            "templates": [{"id": "t1", "title": "Fix incoming", "body": "Thanks! Fixed in next build."}]
        })
        assert p_res.status_code == 200
        assert p_res.json()["templates"][0]["title"] == "Fix incoming"

        # 2. Seed synthetic app with Apple review + version phased_release + GitHub token
        apple_conn = Connection(provider="apple", key="v011test", name="Test Apple",
                                credentials_enc=encrypt_credentials({"ASC_KEY_ID": "K", "ASC_ISSUER_ID": "I", "ASC_PRIVATE_KEY": "P"}))
        gh_conn = Connection(provider="github", key="v011test", name="Test GH",
                             credentials_enc=encrypt_credentials({"GITHUB_TOKEN": "ghp_synthetic"}))
        app_row = App(key="v011-test-app", name="V011 Test", sort=99)
        db.add_all([apple_conn, gh_conn, app_row])
        db.flush()
        conns = [apple_conn, gh_conn]
        db.add_all([
            Target(app_id=app_row.id, connection_id=apple_conn.id, external_id="999001"),
            Target(app_id=app_row.id, connection_id=gh_conn.id, external_id="acme/v011-test", config='{"main": true}'),
        ])
        rev_key = "apple:v011test:999001:reviews"
        ver_key = "apple:v011test:999001:versions"
        diag_key = "apple:v011test:999001:diagnostics"
        series_keys = [rev_key, ver_key, diag_key]
        db.add_all([
            Series(key=rev_key, app_id=app_row.id, payload=json.dumps({
                "_updated_at": "2026-12-30T00:00:00Z",
                "reviews": {
                    "r-pii": {
                        "rating": 1,
                        "title": "Crash on sync",
                        "body": "Contact me at private.user@example.com ASAP",
                        "nickname": "SecretRealName",
                        "territory": "USA",
                        "created": "2026-12-29T10:00:00Z",
                        "app_version": "2.4.0",
                        "responded": False,
                    }
                },
            })),
            Series(key=ver_key, app_id=app_row.id, payload=json.dumps({
                "apps": {"App": [{
                    "version": "2.4.0", "state": "READY_FOR_SALE", "platform": "IOS", "id": "ver-240",
                    "created": "2026-12-20T10:00:00Z",
                    "phased_release": {
                        "id": "pr-240", "state": "ACTIVE", "start_date": "2026-12-25T10:00:00Z",
                        "current_day": 5, "pause_duration": 0,
                    },
                }]}
            })),
            Series(key=diag_key, app_id=app_row.id, payload=json.dumps({
                "permission_denied": False,
                "metrics": [{"category": "LAUNCH", "metric": "Time", "version": "2.4.0", "value": 380, "unit": "ms"}],
                "signatures": [{"id": "s1", "version": "2.4.0", "type": "CRASHES", "signature": "Sync.run()", "weight": 0.6}],
            })),
        ])
        db.commit()

        # Draft anonymized GitHub issue -> strips nickname and redacts email
        draft = client.post("/api/inbox/github-issue", json={
            "app": "v011-test-app", "source": "ios", "id": "r-pii", "mode": "draft",
        })
        assert draft.status_code == 200
        dj = draft.json()
        assert dj["created"] is False
        assert dj["can_create_direct"] is True
        assert "SecretRealName" not in dj["body"]
        assert "private.user@example.com" not in dj["body"]
        assert "[redacted-email]" in dj["body"]
        assert dj["create_url"].startswith("https://github.com/acme/v011-test/issues/new")

        # Phased release anchor overrides created date (2026-12-25 vs 2026-12-20) and exposes diagnostics
        obs = ReleaseObservations(db, app_row, "ios").compare("2.4.0", 7)
        assert obs["date"] == "2026-12-25"
        assert obs["date_source"] == "phased_release"
        assert obs["phased_release"]["id"] == "pr-240"
        assert obs["diagnostics"]["version_matched"] is True
        assert len(obs["diagnostics"]["signatures"]) == 1

        # Phased release PAUSE action calls apple.actions.update_phased_release and updates state
        with patch("appdials_providers.apple.actions.update_phased_release", return_value={
            "id": "pr-240", "state": "PAUSED", "start_date": "2026-12-25T10:00:00Z",
            "current_day": 5, "pause_duration": 0,
        }) as mock_pr:
            pr_res = client.post("/api/releases/phased-release", json={
                "app": "v011-test-app", "version": "2.4.0", "action": "PAUSE", "days": 7,
            })
            assert pr_res.status_code == 200
            assert pr_res.json()["phased_release"]["state"] == "PAUSED"
            mock_pr.assert_called_once()
    finally:
        db.query(Setting).filter(Setting.key == "reply_templates").delete(synchronize_session=False)
        if series_keys:
            db.query(Series).filter(Series.key.in_(series_keys)).delete(synchronize_session=False)
        if app_row is not None:
            db.query(Target).filter(Target.app_id == app_row.id).delete(synchronize_session=False)
            db.delete(app_row)
        for c in conns:
            db.delete(c)
        db.commit()
