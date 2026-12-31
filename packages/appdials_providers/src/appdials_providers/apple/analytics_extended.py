"""Discover ASC Analytics reports and collect supported business-date datasets."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from .._http import PermissionDenied
from ..types import CollectContext
from .analytics_files import ReportSchemaError, fetch_instance, read_report
from .client import API, paged


@dataclass(frozen=True)
class AnalyticsReport:
    key: str
    stem: str
    date_field: str
    lag_days: int
    text_fields: tuple[tuple[str, str], ...]
    count_fields: tuple[tuple[str, str], ...]
    decimal_fields: tuple[tuple[str, str], ...] = ()
    detailed_only: bool = False
    detailed_periods: bool = False


SUBSCRIPTION_DIMENSIONS = (
    ("Subscription Name", "subscription"), ("Subscription Identifier", "product_id"),
    ("Subscription Group", "group"), ("Subscription Group Identifier", "group_id"),
    ("Subscription Duration", "duration"), ("Billing Frequency", "billing_frequency"),
    ("Billing Period", "billing_period"), ("Offer Pricing", "offer_pricing"),
    ("Offer Duration", "offer_duration"),
    ("Offer Type", "offer_type"), ("Offer Name", "offer"), ("Offer ID", "offer_id"),
    ("Territory", "territory"), ("App Download Source Type", "source"),
    ("App Download Source Info", "referrer"), ("Campaign", "campaign"),
    ("Page Type", "page_type"), ("Page Title", "page"),
    ("Original Purchase Device", "device"), ("Cancellation Reason", "cancellation_reason"),
)

REPORTS = (
    AnalyticsReport(
        "apple_subscription_event", "subscription event", "Event Date", 3,
        (("Event Sub Type", "event_type"), ("Event Grouping", "event_group"),
         ("Plan Change Type", "plan_change"), ("Previous Subscription Identifier", "previous_product_id"))
        + SUBSCRIPTION_DIMENSIONS,
        (("Counts", "count"),), detailed_periods=True,
    ),
    AnalyticsReport(
        "apple_subscription_state", "subscription state", "Date", 3,
        (("State Metric", "subscription_state"), ("State Metric Grouping", "state_group"),
         ("Auto-Renew Status", "auto_renew")) + SUBSCRIPTION_DIMENSIONS,
        (("Counts", "count"),),
    ),
    AnalyticsReport(
        "apple_purchases_detail", "purchases", "Date", 2,
        (("Purchase Type", "purchase_type"), ("Content Name", "product"),
         ("Content Apple Identifier", "product_id"), ("Item Name", "item"),
         ("Territory", "territory"), ("Source Type", "source"), ("Source Info", "referrer"),
         ("Campaign", "campaign"), ("Page Type", "page_type"), ("Page Title", "page"),
         ("Payment Method", "payment_method"), ("App Download Date", "download_date"),
         ("Device", "device"), ("Platform Version", "os_version")),
        (("Purchases", "purchases"), ("Paying Users", "paying_users_in_row")),
        (("Proceeds in USD", "proceeds_usd"), ("Sales in USD", "sales_usd")),
        detailed_only=True, detailed_periods=True,
    ),
    AnalyticsReport(
        "apple_retention_messaging", "retention messaging", "Date", 4,
        (("Retention Message Name", "message"), ("Retention Message Identifier", "message_id"),
         ("Retention Message Type", "message_type"), ("Retention Message Selection Type", "message_selection"),
         ("Event", "event"), ("Page", "page"), ("Save Type", "save_type"), ("Offer Name", "offer"),
         ("Suggested Subscription", "suggested_subscription"), ("Current Subscription", "subscription"),
         ("Current Subscription Group", "group"), ("Current Subscription Identifier", "product_id"),
         ("Territory", "territory"), ("Device", "device"), ("Platform Version", "os_version")),
        (("Counts", "count"),),
    ),
    AnalyticsReport(
        "apple_crashes_expanded", "app crashes expanded", "Date", 8,
        (("App Version", "version"), ("Platform", "os_version"), ("Device", "device"),
         ("Build", "os_build"), ("Territory", "territory"), ("Release Type", "release_type")),
        (("Count", "crashes"), ("Unique Devices", "devices_in_row")),
    ),
    AnalyticsReport(
        "apple_sessions_context", "app sessions context", "Date", 8,
        (("Short Version", "version"), ("App Version", "build"), ("Platform", "os_version"),
         ("Device", "device"), ("Territory", "territory"), ("Release Type", "release_type")),
        (("Count", "sessions"), ("Unique Devices", "devices_in_row"), ("Duration", "duration")),
    ),
)


def analytics_catalog(ctx: CollectContext) -> tuple[list[dict], list[tuple[str, str, str]]]:
    """Return disclosed report metadata and IDs without touching unknown segments."""
    app_id = quote(str(ctx.external_id), safe="")
    requests = paged(ctx, f"{API}/apps/{app_id}/analyticsReportRequests")
    catalogue: dict[tuple[str, str], dict] = {}
    available = []
    for request in requests:
        attrs = request.get("attributes") or {}
        access = attrs.get("accessType", "UNKNOWN")
        request_id = quote(str(request["id"]), safe="")
        for report in paged(ctx, f"{API}/analyticsReportRequests/{request_id}/reports"):
            report_attrs = report.get("attributes") or {}
            name = report_attrs.get("name")
            if not name:
                continue
            catalogue[name, access] = {
                "report": name, "category": report_attrs.get("category"), "access": access,
                "request_inactive": attrs.get("stoppedDueToInactivity") is True,
                "extended_supported": any(match_report(spec, name) is not None for spec in REPORTS),
            }
            available.append((name, str(report["id"]), access))
    return [catalogue[key] for key in sorted(catalogue)], available


def match_report(spec: AnalyticsReport, name: str) -> str | None:
    name = " ".join(name.lower().replace("-", " ").split()).removeprefix("app store ")
    variants = ("detailed",) if spec.detailed_only else ("detailed", "standard", "single")
    for variant in variants:
        suffix = "" if variant == "single" else f" {variant}"
        if name == f"{spec.stem}{suffix}":
            return variant
    return None


def business_day(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return None


def _number(value: str, *, integer: bool) -> int | str | None:
    try:
        parsed = Decimal(value.replace(",", ""))
        if not parsed.is_finite() or abs(parsed) > Decimal(2**53 - 1):
            return None
        if integer:
            return int(parsed) if parsed == parsed.to_integral_value() else None
        return str(parsed)
    except InvalidOperation:
        return None


def project_report(
    spec: AnalyticsReport, rows: list[dict], period: str, variant: str, *, app_id: str
) -> list[dict]:
    records = []
    for row in rows:
        row = {" ".join(key.split()): value for key, value in row.items() if key}
        if row.get("App Apple Identifier") and row["App Apple Identifier"] != app_id:
            continue
        day = business_day(row.get(spec.date_field))
        if not day:
            continue
        values = {}
        for field, key in spec.count_fields:
            if row.get(field) and (value := _number(row[field], integer=True)) is not None:
                values[key] = value
        for field, key in spec.decimal_fields:
            if row.get(field) and (value := _number(row[field], integer=False)) is not None:
                values[key] = value
        if not values:
            continue
        record = {"date": day, "period": period, "variant": variant, **values}
        processing = business_day(row.get("_processing_date"))
        if period == "daily" and processing and row.get("_access") == "ONGOING":
            record["provisional"] = (date.fromisoformat(processing) - date.fromisoformat(day)) < timedelta(
                days=spec.lag_days
            )
        record.update({key: row[field] for field, key in spec.text_fields if row.get(field)})
        records.append(record)
    return records


def collect_report(
    ctx: CollectContext, spec: AnalyticsReport, available_reports: list[tuple[str, str, str]]
) -> tuple[list[dict], int, int]:
    """Return the latest complete instances, replacing any repeated business date."""
    by_variant = defaultdict(list)
    for name, report_id, access in available_reports:
        if variant := match_report(spec, name):
            by_variant[variant].append((report_id, access))

    requested = max(1, min(int(ctx.options.get("expanded_max_instances", 35)), 35))
    fetched = failures = 0
    app_id = str(ctx.external_id)
    for variant in ("detailed", "standard", "single"):
        if not by_variant[variant]:
            continue
        periods = ("daily", "weekly", "monthly") if spec.detailed_periods and variant == "detailed" else ("daily",)
        combined = []
        for period in periods:
            prefix = f"analytics-expanded/{spec.key}/{variant}/{period}"
            for report_id, access in by_variant[variant]:
                report_path = quote(report_id, safe="")
                instances = paged(
                    ctx, f"{API}/analyticsReports/{report_path}/instances?filter[granularity]={period.upper()}"
                )
                instances.sort(key=lambda item: item.get("attributes", {}).get("processingDate", ""),
                               reverse=True)
                for instance in instances[:requested if period == "daily" else min(requested, 12)]:
                    try:
                        _, fresh = fetch_instance(ctx, prefix, instance, access,
                                                  date_fields=(spec.date_field,), validate_dates=True)
                        fetched += int(fresh)
                    except ReportSchemaError:
                        # A new schema often affects every instance in the report.
                        failures += 1
                        break
                    except PermissionDenied:
                        raise
                    except (RuntimeError, OSError, ValueError, KeyError):
                        failures += 1
            rows = read_report(ctx.raw, prefix, {}, date_fields=(spec.date_field,), include_processing=True)
            combined.extend(project_report(spec, rows, period, variant, app_id=app_id))
        if combined:
            # Alternate report variants overlap. Never combine their row-level totals.
            return combined, fetched, failures
    return [], fetched, failures
