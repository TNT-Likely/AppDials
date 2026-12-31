"""Regression coverage for Play's separate data lines and resumable event ingestion."""

import base64
import io
import json
import zipfile
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from appdials_providers._http import PermissionDenied
from appdials_providers.play import collectors, publisher, reporting, rtdn
from appdials_providers.play.parse import parse_play_commerce, parse_vitals
from appdials_providers.types import CollectContext


class State(dict):
    def load(self, name, default):
        return self.get(name, default)

    def save(self, name, value):
        self[name] = value


class Raw(dict):
    def list(self, prefix):
        return [key for key in self if key.startswith(prefix)]

    def exists(self, name):
        return name in self

    def mtime(self, name):
        return None

    def read(self, name):
        return self[name]

    def write(self, name, value):
        self[name] = value


def context(**credentials):
    return CollectContext(cred=credentials, raw=Raw(), state=State(), log=None, external_id="org.example")


def metric_row(day, metrics, dims=None):
    return {
        "startTime": {"year": 2026, "month": 12, "day": day},
        "metrics": [{"metric": key, "decimalValue": {"value": str(value)}} for key, value in metrics.items()],
        "dimensions": [{"dimension": key, "stringValue": value} for key, value in (dims or {}).items()],
    }


def test_vitals_parser_does_not_mix_distinct_user_cohorts():
    data = parse_vitals({
        "crashRateMetricSet": {"rows": [metric_row(30, {"crashRate": 0.003, "distinctUsers": 120})]},
        "anrRateMetricSet": {"rows": [
            metric_row(30, {"anrRate": 0.01, "userPerceivedAnrRate": 0.002, "distinctUsers": 150}),
            metric_row(30, {"anrRate": 0.06}, {"deviceModel": "example/device"}),
        ]},
        "slowStartRateMetricSet": {"rows": [
            metric_row(30, {"slowStartRate": 0.03, "distinctUsers": 170}, {"startType": "COLD"}),
            metric_row(30, {"slowStartRate": 0.01}, {"startType": "WARM"}),
        ]},
        "slowRenderingRateMetricSet": {"rows": [metric_row(30, {"slowRenderingRate20Fps": 0.02})]},
        "stuckBackgroundWakelockRateMetricSet": {"rows": [metric_row(30, {"stuckBgWakelockRate": 0.008})]},
    })["vitals_daily"][0]
    assert data["anr_rate_pct"] == 1
    assert data["user_perceived_anr_rate_pct"] == 0.2
    assert data["slow_start_pct"] is None
    assert data["slow_start_cold_pct"] == 3
    assert data["slow_start_warm_pct"] == 1
    assert data["slow_rendering_20fps_pct"] == 2
    assert data["stuck_wakelock_pct"] == 0.8
    assert data["distinct_users"] == 120


def test_vitals_uses_freshness_paginates_and_preserves_prior_errors(monkeypatch):
    ctx = context()
    ctx.state["vitals"] = {"anrRateMetricSet": {
        "rows": [metric_row(29, {"anrRate": 0.01, "userPerceivedAnrRate": 0.001})],
    }}
    monkeypatch.setattr(reporting, "google_token", lambda *_: "test")
    monkeypatch.setattr(reporting, "now_iso", lambda: "2026-12-31T16:00:00+00:00")

    def metadata(url, headers, params=None):
        if url.endswith("anrRateMetricSet"):
            raise PermissionDenied("HTTP 403")
        if url.endswith("errorReports:search"):
            return {"errorReports": [{
                "eventTime": "2026-12-30T23:00:00Z",
                "type": "ANR", "issue": "apps/org.example/errorIssues/abc",
                "appVersion": {"versionCode": 70}, "osVersion": {"apiLevel": 36},
                "deviceModel": {"deviceId": {"buildBrand": "google", "buildDevice": "test"}},
                "reportText": "private content\n at app.Main.run(Main.java:30)\nsecret@example.com",
            }]}
        return {"freshnessInfo": {"freshnesses": [{
            "aggregationPeriod": "DAILY", "latestEndTime": {"year": 2026, "month": 12, "day": 31},
        }]}}

    requests = []

    def query(url, body, headers):
        requests.append((url, body))
        assert body["timelineSpec"]["endTime"]["day"] == 31
        if "slowStartRateMetricSet" in url:
            assert body["dimensions"] == ["startType"]
        if "crashRateMetricSet" in url and not body.get("dimensions"):
            if body.get("pageToken") == "two":
                return {"rows": [metric_row(30, {"crashRate": 0.005})]}
            return {"rows": [metric_row(29, {"crashRate": 0.003})], "nextPageToken": "two"}
        return {"rows": []}

    monkeypatch.setattr(reporting, "get_json", metadata)
    monkeypatch.setattr(reporting, "http_post_json", query)
    result = reporting.collect_vitals(ctx)
    assert result.partial_error
    daily = ctx.state["vitals"]["vitals_daily"]
    assert daily[0]["user_perceived_anr_rate_pct"] == 0.1
    assert daily[1]["crash_rate_pct"] == 0.5
    datasets = ctx.state["vitals_extended"]["datasets"]
    assert datasets["play_vitals_anrRateMetricSet"]["state"] == "denied"
    assert datasets["play_vitals_crashRateMetricSet"]["latest"] == "2026-12-30"
    assert any(body.get("dimensions") == ["deviceModel"] for _, body in requests)
    assert any("slowRenderingRate30Fps" in body["metrics"] for _, body in requests)
    assert any("stuckBgWakelockRate" in body["metrics"] for _, body in requests)
    report = datasets["play_error_reports"]["records"][0]
    assert report["device"] == "google/test"
    assert report["stack_frames"] == "at app.Main.run(Main.java:30)"
    assert "private content" not in json.dumps(ctx.state)


def test_subscription_plans_keep_distinct_offers_and_settlement_period():
    report = (
        "Transaction Date,Merchant Currency,Transaction Type,Fee Description,Amount (Merchant Currency)\n"
        "2026-11-30,EUR,Charge,,10.00\n"
        "2026-11-30,EUR,Google fee,Service Fee,-1.50\n"
    )
    day = "2026-12-01"
    plans = [
        {"Date": day, "Subscription ID": "pro", "Base Plan ID": "monthly", "Active Subscriptions": "14"},
        {"Date": day, "Subscription ID": "pro", "Base Plan ID": "monthly", "Offer ID": "trial",
         "Active Subscriptions": "10"},
        {"Date": day, "Subscription ID": "pro", "Base Plan ID": "yearly", "Active Subscriptions": "7"},
    ]
    result = parse_play_commerce(
        [], [("earnings/202612_statement.csv", report.encode())], plans, "org.example",
        read_sub_country_rows=[{**row, "Country": "DE"} for row in plans],
    )
    assert result["subscriptions_daily"][0]["active"] == 31
    assert result["subscriptions_by_country"][0]["active"] == 31
    assert len(result["subscriptions_plans_by_country"]) == 3
    assert result["earnings_monthly"] == [{"month": "2026-12", "currency": "EUR", "amount": 8.5}]
    assert result["earnings_by_transaction_type"][1]["transaction_type"] == "Google fee"


def test_publisher_observes_release_transition_and_keeps_only_voided_aggregates(monkeypatch):
    ctx = context()
    monkeypatch.setattr(publisher, "google_token", lambda *_: "test")
    monkeypatch.setattr(publisher, "now_iso", lambda: "2026-12-31T12:00:00+00:00")
    status = "RELEASE_LIFECYCLE_STATE_IN_REVIEW"

    def fake(url, headers, params=None):
        if url.endswith("/production/releases"):
            return {"releases": [{
                "releaseName": "2.1.0", "activeArtifacts": [{"versionCode": 71}], "releaseLifecycleState": status,
            }]}
        if url.endswith("/subscriptions"):
            return {"subscriptions": [{
                "productId": "pro", "basePlans": [{
                    "basePlanId": "monthly", "state": "ACTIVE",
                    "regionalConfigs": [{"regionCode": "FR", "newSubscriberAvailability": True,
                                         "price": {"currencyCode": "EUR", "units": "2", "nanos": 990_000_000}}],
                }],
            }]}
        if url.endswith("/voidedpurchases"):
            assert params["type"] == 1
            return {"voidedPurchases": [{
                "voidedTimeMillis": "1798588800000", "orderId": "private-order",
                "purchaseToken": "private-token", "voidedReason": 1, "voidedSource": 2,
            }]}
        return {}

    monkeypatch.setattr(publisher, "get_json", fake)
    publisher.collect_publisher(ctx)
    status = "RELEASE_LIFECYCLE_STATE_PUBLISHED"
    monkeypatch.setattr(publisher, "now_iso", lambda: "2026-12-31T13:00:00+00:00")
    publisher.collect_publisher(ctx)
    publisher.collect_publisher(ctx)
    datasets = ctx.state["extended"]["datasets"]
    lifecycle = datasets["play_release_lifecycle"]
    assert len(lifecycle["records"]) == 2
    assert lifecycle["records"][1]["lifecycle_state"] == status
    assert "latest" not in lifecycle
    assert datasets["play_subscription_catalog"]["records"][0]["amount"] == "2.99"
    assert datasets["play_voided_purchases"]["records"][0]["count"] == 1
    assert "private-" not in json.dumps(ctx.state)


def test_orders_sample_batches_matching_local_ids_and_stores_only_aggregates(monkeypatch):
    ctx = context()
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as report:
        report.writestr(
            "salesreport_202612.csv",
            "Order Number,Package ID,Order Charged Date\n"
            "GPA.synthetic.private,org.example,2026-12-30\n"
            "GPA.synthetic.unrelated,org.unrelated,2026-12-31\n",
        )
    ctx.raw["sales/202612.zip"] = content.getvalue()
    monkeypatch.setattr(publisher, "now_iso", lambda: "2026-12-31T12:00:00+00:00")

    def get(url, headers, params=None):
        assert url.endswith("/orders:batchGet")
        assert params["orderIds"] == ["GPA.synthetic.private"]
        assert "buyerAddress" not in params["fields"]
        return {"orders": [{
            "orderId": "GPA.synthetic.private", "createTime": "2026-12-30T12:00:00Z", "state": "PROCESSED",
            "total": {"currencyCode": "EUR", "units": "2"}, "tax": {"currencyCode": "EUR", "nanos": 300_000_000},
        }]}

    monkeypatch.setattr(publisher, "get_json", get)
    rows = publisher._order_sample(ctx, ctx.external_id, publisher.publisher_base(ctx.external_id), {})
    assert rows == [{
        "date": "2026-12-30", "currency": "EUR", "order_state": "PROCESSED", "sales_channel": "",
        "count": 1, "charged": "2", "tax": "0.3", "developer_revenue": None,
    }]


def test_gcs_updates_generation_only_after_validated_replacement(monkeypatch):
    ctx = context()
    key = "stats/202612_overview.csv"
    ctx.raw[key] = "previous"
    generations = {key: "1"}
    obj = {"name": "example.csv", "generation": "2"}
    monkeypatch.setattr(collectors, "http_get", lambda *_: b"<html>temporary error</html>")
    with pytest.raises(ValueError):
        collectors._fetch_report(ctx, "bucket", obj, key, {}, generations)
    assert generations[key] == "1"
    assert ctx.raw[key] == "previous"
    requests = []

    def fetch(url, *_):
        requests.append(url)
        return b"Date,Value\n2026-12-31,1"

    monkeypatch.setattr(collectors, "http_get", fetch)
    assert collectors._fetch_report(ctx, "bucket", obj, key, {}, generations)
    assert not collectors._fetch_report(ctx, "bucket", obj, key, {}, generations)
    assert len(requests) == 1 and "generation=2" in requests[0]
    assert generations[key] == "2"


def test_reviews_merge_stable_csv_ids_and_never_fuzzy_match():
    api = {"google-review": {
        "api_id": "google-review", "rating": 3, "text": "Same words",
        "submitted": "2026-12-30T12:00:00+00:00", "updated": "2026-12-30T12:00:00+00:00",
    }}
    day = datetime.fromisoformat(api["google-review"]["submitted"])
    millis = str(round(day.timestamp() * 1000))
    csv = {millis: {"submitted": "2026-12-30", "rating": 3, "text": "Same words"}}
    merged = collectors._merge_reviews({}, csv, api)
    assert list(merged) == [millis]
    assert merged[millis]["api_id"] == "google-review"
    assert merged[millis]["submitted"] == "2026-12-30"
    wrong = {str(int(millis) + 1_000): next(iter(csv.values()))}
    assert len(collectors._merge_reviews({}, wrong, api)) == 2


def test_rtdn_deduplicates_verified_events_and_saves_before_acknowledging(monkeypatch):
    ctx = context(**{"PLAY_RTDN_SUBSCRIPTIONS": '{"org.example":"projects/demo/subscriptions/app"}'})
    monkeypatch.setattr(rtdn, "now_iso", lambda: "2026-12-31T12:00:00+00:00")
    monkeypatch.setattr(rtdn, "google_token", lambda *_: "test")
    millis = round(datetime(2026, 12, 31, tzinfo=timezone.utc).timestamp() * 1000)
    payload = {"packageName": "org.example", "eventTimeMillis": str(millis),
               "subscriptionNotification": {"notificationType": 2, "purchaseToken": "private-token"}}
    message = {"messageId": "1", "data": base64.b64encode(json.dumps(payload).encode()).decode()}
    reads = []
    acks = []

    def post(url, body, headers, **kwargs):
        if url.endswith(":pull"):
            return {"receivedMessages": [{"ackId": "opaque-ack", "message": message}]}
        assert ctx.state["rtdn_extended"]["datasets"]["play_rtdn"]["records"]
        acks.extend(body["ackIds"])
        return {}

    def state_lookup(url, headers):
        reads.append(url)
        return {"subscriptionState": "SUBSCRIPTION_STATE_ACTIVE", "latestOrderId": "private-order"}

    monkeypatch.setattr(rtdn, "http_post_json", post)
    monkeypatch.setattr(rtdn, "get_json", state_lookup)
    assert rtdn.collect_rtdn(ctx).fetched == 1
    assert rtdn.collect_rtdn(ctx).fetched == 0
    assert len(reads) == 1 and len(acks) == 2
    assert "private-" not in json.dumps(ctx.state)
    assert "opaque-ack" not in json.dumps(ctx.state)


def test_scheduler_only_pulls_for_the_assigned_active_play_target(monkeypatch):
    from src.services import scheduler

    target = SimpleNamespace(id=1, enabled=True, app=SimpleNamespace(enabled=True),
                             connection=SimpleNamespace(enabled=True), external_id="org.example")
    config = SimpleNamespace(target_id=1)
    db = SimpleNamespace(get=lambda model, key: target)
    monkeypatch.setattr(scheduler, "credentials_for", lambda *_: {"PLAY_RTDN_SUBSCRIPTIONS": "invalid"})
    assert not scheduler._rtdn_enabled(db, config)
    monkeypatch.setattr(scheduler, "credentials_for", lambda *_: {
        "PLAY_RTDN_SUBSCRIPTIONS": '{"org.example":"projects/demo/subscriptions/app"}',
    })
    assert scheduler._rtdn_enabled(db, config)
    target.enabled = False
    assert not scheduler._rtdn_enabled(db, config)
