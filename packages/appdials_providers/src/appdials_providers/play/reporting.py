"""Read Google Play Developer Reporting data without pooling unlike samples."""

from __future__ import annotations

import re
from datetime import date, timedelta
from urllib.parse import quote

from .._http import http_post_json, now_iso
from ..types import CollectContext, RunResult
from .client import google_token
from .datasets import get_json, paged_rows, record_dataset
from .parse import _vitals_metric_value, _vitals_row_date, _vitals_row_dimensions, parse_vitals

REPORTING_SCOPE = "https://www.googleapis.com/auth/playdeveloperreporting"
REPORTING_API = "https://playdeveloperreporting.googleapis.com/v1beta1"

AGGREGATES = {
    "crashRateMetricSet": (
        "crashRate", "userPerceivedCrashRate", "userPerceivedCrashRate7dUserWeighted",
        "userPerceivedCrashRate28dUserWeighted",
    ),
    "anrRateMetricSet": (
        "anrRate", "userPerceivedAnrRate", "userPerceivedAnrRate7dUserWeighted",
        "userPerceivedAnrRate28dUserWeighted",
    ),
    "slowStartRateMetricSet": ("slowStartRate",),
    "slowRenderingRateMetricSet": ("slowRenderingRate20Fps", "slowRenderingRate30Fps"),
    "excessiveWakeupRateMetricSet": ("excessiveWakeupRate",),
    "stuckBackgroundWakelockRateMetricSet": ("stuckBgWakelockRate",),
    "lmkRateMetricSet": ("userPerceivedLmkRate",),
    "anonRssAndSwapMemoryUsageMetricSet": (
        "anonRssAndSwapMemoryUsageP50", "anonRssAndSwapMemoryUsageP75", "anonRssAndSwapMemoryUsageP90",
    ),
    "bitmapMemoryUsageMetricSet": ("bitmapMemoryUsageP50", "bitmapMemoryUsageP75", "bitmapMemoryUsageP90"),
}
COUNTS = ("errorReportCount", "distinctUsers")
BREAKDOWNS = ("versionCode", "deviceModel", "apiLevel", "countryCode")
_STACK_FRAME = re.compile(r"^\s*(at [\w.$<>]+\([\w.$:-]+\))\s*$", re.MULTILINE)


def _latest_end(url: str, headers: dict, *, granularity: str = "DAILY") -> dict | None:
    response = get_json(url, headers)
    for entry in (response.get("freshnessInfo") or {}).get("freshnesses") or ():
        if entry.get("aggregationPeriod") == granularity:
            end = entry.get("latestEndTime") or {}
            if _vitals_row_date(end):
                return end
    return None


def _query(url: str, headers: dict, end: dict, days: int, metrics: tuple[str, ...],
           dimensions: tuple[str, ...] = ()) -> list[dict]:
    date_end = date(end["year"], end["month"], end["day"])
    start = date_end - timedelta(days=days)
    start_time = {"year": start.year, "month": start.month, "day": start.day}
    if end.get("timeZone"):
        start_time["timeZone"] = end["timeZone"]
    payload = {
        "timelineSpec": {"aggregationPeriod": "DAILY", "startTime": start_time, "endTime": end},
        "metrics": list(metrics),
    }
    if dimensions:
        payload["dimensions"] = list(dimensions)
    return paged_rows(
        lambda token: http_post_json(
            url + ":query", {**payload, **({"pageToken": token} if token else {})}, headers,
        ),
        "rows",
    )


def _preserve_rows(old: list[dict], new: list[dict], limit: int) -> list[dict]:
    def identity(row: dict) -> tuple:
        return (_vitals_row_date(row.get("startTime")) or "", tuple(sorted(_vitals_row_dimensions(row).items())))

    by_key = {identity(row): row for row in old + new}
    return [by_key[key] for key in sorted(by_key)[-limit:]]


def _metric_rows(rows: list[dict], metric_set: str) -> list[dict]:
    records: list[dict] = []
    for row in rows:
        day = _vitals_row_date(row.get("startTime"))
        if not day:
            continue
        result = {"date": day, "metric_set": metric_set, **_vitals_row_dimensions(row)}
        for metric in row.get("metrics") or ():
            value = _vitals_metric_value(metric) if isinstance(metric, dict) else None
            if value is not None and metric.get("metric"):
                result[metric["metric"]] = value
        records.append(result)
    return records


def _error_report_rows(base: str, headers: dict) -> list[dict]:
    # A bounded recent sample is enough to identify affected builds and devices.
    raw = get_json(f"{base}/errorReports:search", headers, {"pageSize": 30})
    results: list[dict] = []
    for item in raw.get("errorReports") or ():
        iso = str(item.get("eventTime") or "")
        day = _vitals_row_date(iso[:10])
        if not day:
            continue
        release = item.get("appVersion") or {}
        os_version = item.get("osVersion") or {}
        device = item.get("deviceModel") or {}
        code = device.get("deviceId") or {}
        results.append({
            "date": day,
            "issue": str(item.get("issue") or "").rsplit("/", 1)[-1],
            "type": item.get("type"),
            "version_code": release.get("versionCode"),
            "android_api": os_version.get("apiLevel"),
            "device": "/".join(str(code[key]) for key in ("buildBrand", "buildDevice") if code.get(key)),
            "device_name": device.get("marketingName"),
            "stack_frames": "\n".join(_STACK_FRAME.findall(str(item.get("reportText") or "")[:20_000])[:15]),
        })
    return results


def collect_vitals(ctx: CollectContext) -> RunResult:
    package = ctx.external_id or ctx.require("PLAY_PACKAGE")
    token = google_token(ctx, REPORTING_SCOPE)
    headers = {"Authorization": f"Bearer {token}"}
    base = f"{REPORTING_API}/apps/{quote(package, safe='')}"
    observed = now_iso()
    existing = ctx.state.load("vitals", {}) or {}
    out = {key: existing[key] for key in (*AGGREGATES, "errorIssues", "anomalies", "errorCountMetricSet") if key in existing}
    previous = ctx.state.load("vitals_extended", {}) or {}
    datasets = dict(previous.get("datasets") or {})
    fetched = 0

    for metric_set, metrics in {**AGGREGATES, "errorCountMetricSet": COUNTS}.items():
        dimensions = ("startType",) if metric_set == "slowStartRateMetricSet" else ()
        url = f"{base}/{metric_set}"
        end: dict | None = None
        new_rows: list[dict] = []

        def aggregate() -> list[dict]:
            nonlocal end, new_rows
            end = _latest_end(url, headers)
            if end is None:
                return []
            new_rows = _query(url, headers, end, 60, metrics + (("distinctUsers",) if "distinctUsers" not in metrics else ()), dimensions)
            if new_rows:
                prior = (out.get(metric_set) or {}).get("rows") or []
                out[metric_set] = {"rows": _preserve_rows(prior, new_rows, 1100 if dimensions else 370)}
            return _metric_rows(new_rows, metric_set)

        record_dataset(datasets, f"play_vitals_{metric_set}", aggregate, observed, retain_empty=True)
        fetched += len(new_rows)
        if not end or metric_set not in {"crashRateMetricSet", "anrRateMetricSet"}:
            continue
        for dim in BREAKDOWNS:
            def breakdown() -> list[dict]:
                rows = _query(url, headers, end, 1, (metrics[1], "distinctUsers"), (dim,))
                return _metric_rows(rows, metric_set)

            records = record_dataset(
                datasets, f"play_vitals_{metric_set}_{dim}", breakdown, observed,
                detail="Latest daily breakdown. Distinct users are rounded by Google.", retain_empty=True,
            )
            fetched += len(records or [])

    for key, route, field in (
        ("errorIssues", "errorIssues:search", "errorIssues"),
        ("anomalies", "anomalies", "anomalies"),
    ):
        def issues_or_anomalies() -> list[dict]:
            rows = paged_rows(
                lambda page: get_json(f"{base}/{route}", headers, {
                    "pageSize": 50,
                    **({"pageToken": page} if page else {}),
                }), field,
            )
            out[key] = {field: rows}
            if key == "errorIssues":
                return parse_vitals({key: out[key]})["error_issues"]
            parsed = parse_vitals({key: out[key]})["vitals_anomalies"]
            return [
                {
                    "date": item.get("start_date"),
                    "metric": item.get("metric"),
                    "metric_set": item.get("metric_set"),
                    "version_code": item.get("version_code"),
                }
                for item in parsed
            ]

        records = record_dataset(datasets, f"play_vitals_{key}", issues_or_anomalies, observed)
        fetched += len(records or [])

    error_records = record_dataset(
        datasets, "play_error_reports", lambda: _error_report_rows(base, headers), observed,
        detail="Recent sample of up to 30 reports. Includes recognized stack frames without raw diagnostic text.",
    )
    fetched += len(error_records or [])
    bad = sum(row.get("state") in {"denied", "error"} for row in datasets.values())
    parsed = parse_vitals(out)
    if not parsed["vitals_daily"] and existing.get("vitals_daily"):
        parsed["vitals_daily"] = existing["vitals_daily"]
    ctx.state.save("vitals", {"_updated_at": observed, **out, **parsed})
    ctx.state.save("vitals_extended", {"_updated_at": observed, "datasets": datasets})
    return RunResult(
        fetched=fetched, stats={"datasets": len(datasets), "partial_datasets": bad},
        partial_error=f"{bad} Play Vitals data lines could not be refreshed." if bad else None,
    )
