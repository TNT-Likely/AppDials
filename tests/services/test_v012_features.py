"""Unit and integration tests for AppDials v0.12.0 features."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from unittest.mock import patch

import pytest


# ---------------------------------------------------------------------------
# Wave 1: Provider parsers & helpers
# ---------------------------------------------------------------------------


def test_apple_subscriber_cohorts_privacy_and_offer_codes():
    from appdials_providers.apple.parse import parse_offer_code_tsv, parse_subscriber_cohorts

    tsv = (
        "App Apple ID\tEvent Date\tSubscriber ID\tSubscription Name\tIntroductory Price Type\t"
        "Customer Price\tDeveloper Proceeds\tProceeds Currency\tUnits\tRefund\n"
        "64001\t2026-09-05\tRAW-SUB-AAA\tPro Monthly\tFree Trial\t0.00\t0.00\tUSD\t1\t\n"
        "64001\t2026-09-12\tRAW-SUB-AAA\tPro Monthly\t\t4.99\t4.24\tUSD\t1\t\n"
        "64001\t2026-10-12\tRAW-SUB-AAA\tPro Monthly\t\t4.99\t4.24\tUSD\t1\t\n"
        "64001\t2026-11-12\tRAW-SUB-AAA\tPro Monthly\t\t4.99\t4.24\tUSD\t1\t\n"
        "64001\t2026-09-08\tRAW-SUB-BBB\tPro Monthly\tFree Trial\t0.00\t0.00\tUSD\t1\t\n"
        "64001\t2026-09-15\tRAW-SUB-BBB\tPro Monthly\t\t4.99\t4.24\tUSD\t1\t\n"
        "64001\t2026-10-15\tRAW-SUB-BBB\tPro Monthly\t\t4.99\t4.24\tUSD\t1\tYes\n"
        "64001\t2026-09-20\tRAW-SUB-CCC\tPro Monthly\tFree Trial\t0.00\t0.00\tUSD\t1\t\n"
    )
    out = parse_subscriber_cohorts([tsv])
    serialized = json.dumps(out)
    assert "RAW-SUB-AAA" not in serialized
    assert "RAW-SUB-BBB" not in serialized

    app = out["64001"]
    assert app["total_subscribers"] == 3
    assert app["paid_subscribers"] == 2
    c0 = app["cohorts"][0]
    assert c0["cohort_month"] == "2026-09"
    assert c0["trial_starts"] == 3
    assert c0["trial_converted"] == 2
    assert c0["conversion_pct"] == pytest.approx(66.7)
    # Month 0: 2/2 paid = 100%, Month 1 (2026-10): AAA paid (BBB refunded) = 50%, Month 2 (2026-11): AAA paid = 50%
    assert c0["retention"] == [100.0, 50.0, 50.0]

    offer_tsv = (
        "App Apple ID\tOffer Code\tOffer Reference Name\tSubscription Name\tCountry\tRedemptions\n"
        "64001\tWINTER50\tWinter Launch\tPro Annual\tUS\t25\n"
        "64001\tWINTER50\tWinter Launch\tPro Annual\tCN\t10\n"
    )
    offers = parse_offer_code_tsv(offer_tsv)["64001"]
    assert len(offers) == 1
    assert offers[0]["code"] == "WINTER50"
    assert offers[0]["redemptions"] == 35
    assert offers[0]["top_country"] == "US"


def test_apple_aso_merge_and_diagnostic_logs_parser():
    from appdials_providers.apple.actions import parse_diagnostic_logs
    from appdials_providers.apple.parse import merge_aso_snapshot

    snap = merge_aso_snapshot(
        {},
        "2026-12-30",
        {"cn": {"free_rank": 12, "paid_rank": None}},
        {"cn": {"记账": 5}},
        countries=["cn"],
        keywords_config=["记账"],
        updated_at="2026-12-30T10:00:00Z",
    )
    assert snap["charts"]["cn"] == [{"date": "2026-12-30", "free_rank": 12, "paid_rank": None}]
    assert snap["keywords"]["cn"]["记账"] == [{"date": "2026-12-30", "rank": 5}]

    logs = parse_diagnostic_logs({
        "productData": [{
            "diagnosticLogs": [{
                "diagnosticMetaData": {
                    "appVersion": "2.4.0",
                    "buildVersion": "2401",
                    "osVersion": "iOS 18.2",
                    "deviceType": "iPhone16,1",
                    "terminationReason": "SIGSEGV",
                },
                "callStackTree": {
                    "callStacks": [{
                        "threadAttributed": True,
                        "callStackRootFrames": [{
                            "binaryName": "App",
                            "symbolName": "Sync.run()",
                            "offsetIntoBinaryTextSegment": 128,
                            "subFrames": [{
                                "binaryName": "SQLite",
                                "symbolName": "step",
                                "offsetIntoBinaryTextSegment": 32,
                            }],
                        }],
                    }],
                },
            }],
        }]
    })
    assert len(logs) == 1
    assert logs[0]["version"] == "2.4.0"
    assert logs[0]["termination_reason"] == "SIGSEGV"
    assert len(logs[0]["frames"]) == 2
    assert "App :: Sync.run()" in logs[0]["frames"][0]


def test_play_country_conversion_buyers_vitals_and_github_platforms():
    from appdials_providers.github.collectors import classify_asset_platform, summarize_community_pulse
    from appdials_providers.play.parse import parse_gcs_reports, parse_play_commerce, parse_vitals

    gcs = parse_gcs_reports(lambda kind, dim: [
        {"Country": "US", "Store listing visitors": "1000", "Store listing acquisitions": "80"},
        {"Country": "JP", "Store listing visitors": "500", "Store listing acquisitions": "15"},
    ] if (kind, dim) == ("store_performance", "country") else [])
    by_c = gcs["store_traffic_by_country"]
    assert by_c[0]["name"] == "US" and by_c[0]["conversion_pct"] == 8.0
    assert by_c[1]["name"] == "JP" and by_c[1]["conversion_pct"] == 3.0

    comm = parse_play_commerce(
        [], [], [], "com.test",
        read_buyers_rows=[{"Date": "2026-12-01", "Buyers": "30", "First-time buyers": "20", "Repeat buyers": "10"}],
        read_sub_country_rows=[{"Date": "2026-12-01", "Country": "US", "Active subscriptions": "80", "New subscriptions": "10", "Cancelled subscriptions": "2"}],
    )
    assert comm["buyers_daily"][0] == {"date": "2026-12-01", "buyers": 30, "first_time": 20, "repeat": 10}
    assert comm["subscriptions_by_country"][0]["country"] == "US"

    vit = parse_vitals({
        "excessiveWakeupRateMetricSet": {"rows": [{
            "startTime": {"year": 2026, "month": 12, "day": 1},
            "metrics": [{"metric": "excessiveWakeupRate", "decimalValue": {"value": "0.025"}}],
        }]},
        "anomalies": {"anomalies": [{
            "name": "apps/com.test/anomalies/a1",
            "metricSet": "crashRateMetricSet",
            "metric": {"metric": "crashRate"},
            "activePeriod": {"startTime": {"year": 2026, "month": 12, "day": 1}, "endTime": {"year": 2026, "month": 12, "day": 2}},
            "dimensions": [{"dimension": "versionCode", "stringValue": "520"}],
        }]},
    })
    assert vit["vitals_daily"][0]["excessive_wakeup_pct"] == pytest.approx(2.5)
    assert len(vit["vitals_anomalies"]) == 1

    assert classify_asset_platform("BeeCount-2.4.0-arm64.apk") == "Android APK"
    assert classify_asset_platform("App-2.4.0-arm64.dmg") == "macOS"
    assert classify_asset_platform("App-Setup-2.4.0.exe") == "Windows"
    assert classify_asset_platform("App-2.4.0.AppImage") == "Linux"
    assert classify_asset_platform("SHA256SUMS.txt") is None
    assert classify_asset_platform("latest-mac.yml") is None

    pulse = summarize_community_pulse([
        {"state": "open", "created_at": "2026-12-20T00:00:00Z", "labels": [{"name": "bug"}]},
        {"state": "open", "created_at": "2026-12-21T00:00:00Z", "labels": [{"name": "enhancement"}]},
        {"state": "closed", "created_at": "2026-12-20T00:00:00Z", "closed_at": "2026-12-20T12:00:00Z", "labels": []},
        {"state": "closed", "created_at": "2026-12-22T00:00:00Z", "closed_at": "2026-12-23T12:00:00Z", "labels": []},
        {"state": "open", "created_at": "2026-12-25T00:00:00Z", "pull_request": {}, "labels": [{"name": "bug"}]},
    ], now_dt=datetime(2026, 12, 30, tzinfo=timezone.utc))
    assert pulse["open_bugs"] == 1
    assert pulse["open_features"] == 1
    assert pulse["closed_30d"] == 2
    assert pulse["median_close_hours"] == 24.0


# ---------------------------------------------------------------------------
# Wave 2: Reconciliation, ASO API, Play rollout, Diagnostic logs & Events
# ---------------------------------------------------------------------------


def test_revenue_reconciliation_preserves_currencies():
    from datetime import date, timedelta

    from src.services.dashboard.build import _reconcile_apple_revenue, _reconcile_play_revenue

    start = date(2026, 10, 25)
    rows = [
        {"date": (start + timedelta(days=offset)).isoformat(), "complete": True,
         "sales_usd": 100.0, "proceeds_usd": 85.0, "refunds": 0}
        for offset in range(28)
    ]
    apple_rec = _reconcile_apple_revenue(
        {"daily": rows + [{"date": "2026-11-22", "complete": True,
                            "sales_usd": 999, "proceeds_usd": 850}]},
        {"months": [
            {"month": "2026-11", "currency": "USD", "units": 20, "proceeds": 2378.0,
             "period_start": "2026-10-25", "period_end": "2026-11-21"},
            {"month": "2026-11", "currency": "EUR", "units": 5, "proceeds": 40.0,
             "period_start": "2026-10-25", "period_end": "2026-11-21"},
        ]},
    )
    by_cur = {r["currency"]: r for r in apple_rec if r["month"] == "2026-11"}
    assert by_cur["USD"]["est_sales"] == 2800.0
    assert by_cur["USD"]["est_proceeds"] == 2380.0
    assert by_cur["USD"]["gross_to_proceeds_gap_pct"] == 15.0
    assert by_cur["USD"]["variance"] == -2.0
    assert by_cur["USD"]["complete_days"] == by_cur["USD"]["expected_days"] == 28
    assert by_cur["USD"]["comparison_status"] == "matched"
    assert by_cur["EUR"]["est_sales"] is None
    assert by_cur["EUR"]["settled_proceeds"] == 40.0
    assert by_cur["EUR"]["variance"] is None

    play_rec = _reconcile_play_revenue({
        "daily": [{"date": "2026-11-01", "orders": 10, "refunds": 1,
                   "sales_by_currency": {"EUR": 50.0}, "proceeds_by_currency": {"EUR": 42.5}}],
        "earnings_monthly": [{"month": "2026-11", "currency": "EUR", "amount": 42.0}],
    })
    assert play_rec[0]["currency"] == "EUR"
    assert play_rec[0]["gross_to_proceeds_gap_pct"] == 15.0
    assert play_rec[0]["variance"] == -0.5


def test_apple_reconciliation_preserves_legacy_settlement_and_omits_incomplete_variance():
    from src.services.dashboard.build import _apple_finance, _reconcile_apple_revenue

    finance_state = {"months": {
        "2026-11": {"123": [{"currency": "USD", "units": 1, "proceeds": 8}]},
        "2026-12": {"123": [{"currency": "USD", "units": 1, "proceeds": 12,
                            "period_start": "2026-11-22", "period_end": "2026-12-19"}]},
    }}

    class Reader:
        def conn(self, *_):
            return finance_state

    finance = _apple_finance(Reader(), "123")
    assert finance["months"][0]["period_start"] is None
    assert finance["months"][1]["period_start"] == "2026-11-22"
    rec = _reconcile_apple_revenue({"daily": [
        {"date": "2026-11-22", "complete": True, "sales_usd": 15.0, "proceeds_usd": 12.5},
        {"date": "2026-11-23", "complete": True, "sales_usd": 2.0, "proceeds_usd": None},
        {"date": "2026-12-19", "complete": False, "sales_usd": 10, "proceeds_usd": 9.0},
    ]}, finance)
    by_month = {r["month"]: r for r in rec}
    assert by_month["2026-11"]["settled_proceeds"] == 8
    assert by_month["2026-11"]["est_proceeds"] is None
    assert by_month["2026-11"]["comparison_status"] == "missing_fiscal_period"
    assert by_month["2026-12"]["est_proceeds"] == 12.5
    assert by_month["2026-12"]["complete_days"] == 1
    assert by_month["2026-12"]["expected_days"] == 28
    assert by_month["2026-12"]["comparison_status"] == "incomplete_estimates"
    assert all(row["variance"] is None for row in rec)


def test_aso_keywords_play_rollout_and_events_attribution_apis(db):
    from fastapi.testclient import TestClient

    from src.main import app
    from src.models import App, Connection, ReleaseEvent, Series, Setting, Target
    from src.security import encrypt_credentials

    client = TestClient(app)
    client.post("/api/auth/login", json={"password": "test-password-123"}).raise_for_status()

    app_row = None
    conns = []
    series_keys = []
    try:
        apple_conn = Connection(provider="apple", key="v012test", name="Test Apple",
                                credentials_enc=encrypt_credentials({"ASC_KEY_ID": "K", "ASC_ISSUER_ID": "I", "ASC_P8": "P"}))
        play_conn = Connection(provider="play", key="v012test", name="Test Play",
                               credentials_enc=encrypt_credentials({"PLAY_SA_JSON": "{}", "PLAY_GCS_BUCKET": "b"}))
        app_row = App(key="v012-test-app", name="V012 Test", sort=98)
        db.add_all([apple_conn, play_conn, app_row])
        db.flush()
        conns = [apple_conn, play_conn]
        db.add_all([
            Target(app_id=app_row.id, connection_id=apple_conn.id, external_id="999012"),
            Target(app_id=app_row.id, connection_id=play_conn.id, external_id="com.v012.test"),
        ])
        sales_key = "apple:v012test:sales_daily"
        tracks_key = "play:v012test:com.v012.test:tracks"
        pseries_key = "play:v012test:com.v012.test:series"
        series_keys = [sales_key, tracks_key, pseries_key]
        db.add_all([
            Series(key=sales_key, app_id=None, payload=json.dumps({
                "days": {
                    f"2026-12-{d:02d}": {"999012": {"units": 10 if d < 10 else 20, "updates": 0}}
                    for d in range(1, 20)
                }
            })),
            Series(key=tracks_key, app_id=app_row.id, payload=json.dumps({
                "permission_denied": False,
                "tracks": [{"track": "production", "releases": [
                    {"name": "5.2.0", "version_codes": ["520"], "status": "inProgress", "user_fraction": 0.2},
                ]}],
            })),
            Series(key=pseries_key, app_id=app_row.id, payload=json.dumps({
                "installs_daily": [{"date": f"2026-12-{d:02d}", "installs": 10, "uninstalls": 1, "upgrades": 5, "active_devices": 100}
                                   for d in range(1, 20)],
                "version_adoption_daily": [{"date": f"2026-12-{d:02d}", "series": {"520": 50}, "other": 0}
                                           for d in range(8, 20)],
            })),
        ])
        db.commit()

        # 1. ASO keywords CRUD via main app router
        res = client.put("/api/aso/keywords", json={
            "app": "v012-test-app", "countries": ["CN", "us", "cn"], "keywords": ["Budget", "budget", "记账"]
        })
        assert res.status_code == 200
        assert res.json() == {"app": "v012-test-app", "countries": ["cn", "us"], "keywords": ["Budget", "记账"]}

        # 2. App-wide launch event +3d/+7d attribution
        ev_post = client.post("/api/releases/events", json={
            "app": "v012-test-app", "source": "all", "date": "2026-12-10",
            "kind": "launch", "title": "V2EX Post", "note": "Showcased v0.12",
        })
        assert ev_post.status_code == 201
        ev_list = client.get("/api/releases/events", params={"app": "v012-test-app"}).json()
        assert len(ev_list) == 1
        d3 = ev_list[0]["attribution"]["d3"]["ios_downloads"]
        assert d3["before"] == 30 and d3["after"] == 60 and d3["complete"] is True and d3["delta_pct"] == 100.0

        # 3. Play rollout control action
        with patch("appdials_providers.play.actions.update_play_rollout", return_value={
            "track": "production", "name": "5.2.0", "version_codes": ["520"],
            "status": "inProgress", "user_fraction": 0.5,
        }):
            pr = client.post("/api/releases/play-rollout", json={
                "app": "v012-test-app", "track": "production", "version_code": "520",
                "version": "520", "action": "UPDATE_FRACTION", "user_fraction": 0.5, "days": 7,
            })
            assert pr.status_code == 200
            assert pr.json()["play_rollout"]["user_fraction"] == 0.5

        # 4. On-demand diagnostic stack logs
        with patch("appdials_providers.apple.actions.fetch_diagnostic_logs", return_value=[{
            "version": "2.4.0", "build": "2401", "os_version": "iOS 18", "device": "iPhone16,1",
            "termination_reason": "HANG", "frames": ["App :: main (+10)"],
        }]):
            dl = client.get("/api/releases/diagnostic-logs", params={"app": "v012-test-app", "signature_id": "sig-1"})
            assert dl.status_code == 200
            assert dl.json()["logs"][0]["frames"] == ["App :: main (+10)"]
    finally:
        db.query(Setting).filter(Setting.key == "aso_keywords").delete(synchronize_session=False)
        if series_keys:
            db.query(Series).filter(Series.key.in_(series_keys)).delete(synchronize_session=False)
        if app_row is not None:
            db.query(ReleaseEvent).filter(ReleaseEvent.app_id == app_row.id).delete(synchronize_session=False)
            db.query(Target).filter(Target.app_id == app_row.id).delete(synchronize_session=False)
            db.delete(app_row)
        for c in conns:
            db.delete(c)
        db.commit()
