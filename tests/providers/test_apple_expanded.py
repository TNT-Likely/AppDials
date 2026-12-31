from datetime import date
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from appdials_providers._http import PermissionDenied
from appdials_providers.apple import analytics_extended, analytics_files, collectors, extended, extended_resources
from appdials_providers.apple.parse import parse_finance_tsv
from appdials_providers.types import CollectContext
from src.services.stores import FsRawStore


class FakeState(dict):
    def save(self, key, value):
        self[key] = value

    load = dict.get


@pytest.fixture()
def context(tmp_path):
    return CollectContext(
        cred={"ASC_VENDOR_NUMBER": "100"}, raw=FsRawStore(tmp_path), state=FakeState(),
        conn_state=FakeState(), log=Mock(), external_id="42", options={"expanded_max_instances": 2},
    )


def test_subscription_event_replaces_business_date_only_after_complete_instance(context, monkeypatch):
    spec = analytics_extended.REPORTS[0]
    prefix = f"analytics-expanded/{spec.key}/detailed/daily"
    old = {"id": "old", "attributes": {"processingDate": "2026-12-29"}}
    corrected = {"id": "corrected", "attributes": {"processingDate": "2026-12-31"}}
    header = "Event Date\tApp Apple Identifier\tCounts\tCampaign\tPreview\n"
    monkeypatch.setattr(analytics_files, "paged", lambda _, url: [
        {"attributes": {"url": f"download-{part}"}} for part in range(1 if "/old/" in url else 2)
    ])
    download = Mock(return_value=(header + "2026-12-27\t42\t10\tDecember\tprivate\n").encode())
    monkeypatch.setattr(analytics_files, "http_get", download)
    assert analytics_files.fetch_instance(
        context, prefix, old, "ONGOING", date_fields=("Event Date",), validate_dates=True
    )[1]
    monkeypatch.setattr(analytics_extended, "paged", lambda _, url: [corrected] if "DAILY" in url else [])
    reports = [("App Store Subscription Event Detailed", "test", "ONGOING")]
    download.side_effect = [(header + "2026-12-27\t42\t19\tDecember\tprivate\n").encode(),
                            RuntimeError("segment unavailable")]
    records, _, failures = analytics_extended.collect_report(context, spec, reports)
    assert failures == 1
    assert records == [{"date": "2026-12-27", "period": "daily", "variant": "detailed",
                        "count": 10, "campaign": "December", "provisional": True}]
    download.side_effect = [(header + "2026-12-27\t42\t19\tDecember\tprivate\n").encode(),
                            (header + "2026-12-27\t99\t99\tDecember\tother app\n").encode()]
    records, changed, failures = analytics_extended.collect_report(context, spec, reports)
    assert changed == 1
    assert failures == 0
    assert records == [{"date": "2026-12-27", "period": "daily", "variant": "detailed",
                        "count": 19, "campaign": "December", "provisional": False}]


def test_purchases_keeps_zero_refunds_and_distinct_users_at_report_grain():
    spec = next(item for item in analytics_extended.REPORTS if item.key == "apple_purchases_detail")
    rows = analytics_extended.project_report(spec, [
        {"Date": "2026-12-29", "Purchases": "0", "Paying Users": "1", "Proceeds in USD": "-1.25",
         "Campaign": "December", "Content Name": "Annual", "Email": "ignored@example.test"},
        {"Date": "2026-12-29", "Purchases": "2", "Paying Users": "1", "Sales in USD": "NaN",
         "Campaign": "December", "Content Name": "Monthly"},
    ], "daily", "detailed", app_id="42")
    assert [row["paying_users_in_row"] for row in rows] == [1, 1]
    assert rows[0]["purchases"] == 0
    assert rows[0]["proceeds_usd"] == "-1.25"
    assert "Email" not in rows[0] and "sales_usd" not in rows[1]


def test_finance_uses_only_matching_official_periods_per_app_and_currency():
    header = "Start Date\tEnd Date\tApple Identifier\tPartner Share Currency\tQuantity\tExtended Partner Share\n"
    body = (
        "10/25/2026\t11/21/2026\t42\tUSD\t2\t10.00\n"
        "10/25/2026\t11/21/2026\t42\tUSD\t-1\t-2.00\n"
        "10/25/2026\t11/21/2026\t42\tEUR\t4\t20.00\n"
        "10/26/2026\t11/21/2026\t42\tEUR\t1\t3.00\n"
        "10/25/2026\t\t42\tJPY\t1\t100\n"
    )
    by_currency = {row["currency"]: row for row in parse_finance_tsv(header + body)["42"]}
    assert by_currency["USD"] == {"currency": "USD", "units": 1, "proceeds": 8,
                                  "period_start": "2026-10-25", "period_end": "2026-11-21"}
    assert by_currency["EUR"] == {"currency": "EUR", "units": 5, "proceeds": 23}
    assert by_currency["JPY"] == {"currency": "JPY", "units": 1, "proceeds": 100}


def test_finance_backfill_updates_only_matching_legacy_metadata(context, monkeypatch):
    context.state.save("finance_monthly", {"months": {"2026-11": {"42": [
        {"currency": "USD", "units": 2, "proceeds": 10.0},
        {"currency": "EUR", "units": 3, "proceeds": 4.0},
    ]}}})
    context.raw.write("finance/2026-11.tsv", (
        "Start Date\tEnd Date\tApple Identifier\tPartner Share Currency\tQuantity\tExtended Partner Share\n"
        "10/25/2026\t11/21/2026\t42\tUSD\t2\t10.00\n"
        "10/25/2026\t11/21/2026\t42\tEUR\t3\t6.00\n"
    ))
    monkeypatch.setattr(collectors, "_past_completed_months", lambda *_: ["2026-11"])
    fetch = Mock(side_effect=AssertionError("Existing settlements must not be re-fetched"))
    monkeypatch.setattr(collectors, "_fetch_finance", fetch)
    assert collectors.collect_finance(context).skipped == 1
    usd, eur = context.state["finance_monthly"]["months"]["2026-11"]["42"]
    assert usd == {"currency": "USD", "units": 2, "proceeds": 10.0,
                   "period_start": "2026-10-25", "period_end": "2026-11-21"}
    assert eur == {"currency": "EUR", "units": 3, "proceeds": 4.0}
    fetch.assert_not_called()


def test_catalogue_discloses_new_report_without_collecting_its_data(context, monkeypatch):
    def list_resources(_, url):
        if url.endswith("/analyticsReportRequests"):
            return [{"id": "request", "attributes": {"accessType": "ONGOING"}}]
        assert url.endswith("/analyticsReportRequests/request/reports")
        return [{"id": "opaque", "attributes": {"name": "Unknown Apple Report", "category": "OTHER"}}]

    monkeypatch.setattr(analytics_extended, "paged", list_resources)
    result, reports = analytics_extended.analytics_catalog(context)
    assert result[0]["report"] == "Unknown Apple Report"
    assert result[0]["extended_supported"] is False
    assert analytics_extended.collect_report(context, analytics_extended.REPORTS[0], reports) == ([], 0, 0)


def test_unknown_schema_does_not_repeat_segment_downloads(context, monkeypatch):
    spec = analytics_extended.REPORTS[-1]
    monkeypatch.setattr(analytics_extended, "paged", lambda *_: [
        {"id": "a", "attributes": {"processingDate": "2026-12-30"}},
        {"id": "b", "attributes": {"processingDate": "2026-12-29"}},
    ])
    monkeypatch.setattr(analytics_files, "paged", lambda *_: [{"attributes": {"url": "segment"}}])
    download = Mock(return_value=b"Unknown column\tCount\n2026-12-29\t123\n")
    monkeypatch.setattr(analytics_files, "http_get", download)
    items = [("App Sessions Context", "report", "ONGOING")]
    assert analytics_extended.collect_report(context, spec, items) == ([], 0, 1)
    assert download.call_count == 1


def test_extended_independent_failure_preserves_last_success_and_build_links(context, monkeypatch):
    context.state.save("extended", {"datasets": {"apple_products": {
        "state": "ok", "records": [{"product": "Prior"}], "latest": "2026-12-29",
        "last_success": "2026-12-29T12:10:00Z",
    }}})
    monkeypatch.setattr(extended, "analytics_catalog", lambda _: ([], []))
    monkeypatch.setattr(extended, "collect_report", lambda *_: ([], 0, 0))
    monkeypatch.setattr(extended, "app_metadata", lambda _: [{"app_id": "42", "bundle_id": "com.example.app"}])
    monkeypatch.setattr(extended, "testflight_builds", lambda _: [
        {"build_id": "build", "version": "2.4.0", "build": "22", "date": "2026-12-21"}
    ])
    monkeypatch.setattr(extended, "testflight_feedback", lambda _, kind: [
        {"date": "2026-12-30", "kind": kind, "build_id": "build", "count": 2}
    ])
    monkeypatch.setattr(extended, "in_app_purchases", Mock(side_effect=PermissionDenied("missing role")))
    for func in ("testflight_groups", "review_submissions", "performance_overview", "subscriptions",
                 "app_availability"):
        monkeypatch.setattr(extended, func, lambda *args: [])

    result = extended.collect_extended(context)
    datasets = context.state["extended"]["datasets"]
    assert result.partial_error
    assert datasets["apple_products"]["state"] == "denied"
    assert datasets["apple_products"]["latest"] == "2026-12-29"
    assert datasets["apple_products"]["last_success"] == "2026-12-29T12:10:00Z"
    assert datasets["apple_products"]["records"] == [{"product": "Prior"}]
    assert datasets["apple_testflight_crash_feedback"]["records"][0]["version"] == "2.4.0"
    assert datasets["apple_testflight_screenshot_feedback"]["records"][0]["count"] == 2


def test_testflight_feedback_requests_and_stores_aggregates_only(context, monkeypatch):
    def list_feedback(_, url, **kwargs):
        query = parse_qs(urlsplit(url).query)
        assert query["fields[betaFeedbackCrashSubmissions]"] == [
            "createdDate,deviceModel,osVersion,appPlatform,build"
        ]
        assert query["include"] == ["build"]
        assert query["fields[builds]"] == ["version"]
        return [{"id": "private-feedback-id", "attributes": {
            "createdDate": "2026-12-29T01:23:00+00:00", "deviceModel": "iPhone",
            "email": "unexpected@example.test", "comment": "Private comment",
        }, "relationships": {"build": {"data": {"id": "build"}}}}] * 2

    monkeypatch.setattr(extended_resources, "paged", list_feedback)
    assert extended_resources.testflight_feedback(context, "crash") == [{
        "date": "2026-12-29", "kind": "crash", "build_id": "build", "device": "iPhone",
        "os_version": None, "platform": None, "count": 2,
    }]


def test_win_back_account_state_and_version_are_authoritative(context, monkeypatch):
    headers = "App Apple ID\tSubscription Name\tTerritory\tChurned Subscription Count\n"
    monkeypatch.setattr(extended, "today_utc", lambda: date(2026, 12, 31))
    context.options["win_back_days"] = 1
    response = Mock(return_value=(headers + "42\tAnnual\tUS\t25\n99\tMonthly\tGB\t18\n").encode())
    monkeypatch.setattr(collectors, "http_get", response)
    monkeypatch.setattr(collectors, "asc_headers", lambda _: {})
    assert extended.collect_win_back(context).fetched == 1
    query = parse_qs(urlsplit(response.call_args.args[0]).query)
    assert query["filter[version]"] == ["1_0"]
    assert query["filter[reportType]"] == ["WIN_BACK_ELIGIBILITY"]
    assert query["filter[frequency]"] == ["DAILY"]
    assert context.state["win_back"]["apps"]["42"][0]["churned_subscriptions"] == 25
    assert context.state["win_back"]["apps"]["99"][0]["churned_subscriptions"] == 18
    assert extended.collect_win_back(context).fetched == 0
    assert response.call_count == 1
    collectors._fetch_subscription_report(context, "SUBSCRIPTION_OFFER_CODE_REDEMPTION", "2026-12-29")
    assert parse_qs(urlsplit(response.call_args.args[0]).query)["filter[version]"] == ["1_0"]


def test_catalog_projects_win_back_from_account_for_only_the_selected_app():
    from src.services.data_catalog import _extended

    personal = {"date": "2026-12-28", "churned_subscriptions": 11}
    state = {"state": "ok", "apps": {
        "42": [personal], "99": [{"date": "2026-12-29", "churned_subscriptions": 31}],
    }, "checked_at": "2026-12-31T10:30:00Z", "last_success": "2026-12-31T10:30:00Z"}
    reader = Mock(apple_id="42", conn=Mock(return_value=state))
    records = _extended(reader, "apple.win_back")["apple_win_back_eligibility"]
    assert records == [(None, {"state": "ok", "latest": "2026-12-28", "records": [personal],
                               "observed_at": "2026-12-31T10:30:00Z",
                               "last_success": "2026-12-31T10:30:00Z", "detail": None})]
    reader.conn.assert_called_with("apple", "win_back", {})
    reader.apple_id = "17"
    records = _extended(reader, "apple.win_back")["apple_win_back_eligibility"]
    assert records[0][1]["state"] == "waiting"
    assert not records[0][1]["records"]
