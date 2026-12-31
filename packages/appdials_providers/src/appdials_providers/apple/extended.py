"""Run independent expanded Apple data sources and retain their last good records."""

from __future__ import annotations

import csv
import io
from datetime import timedelta

from .._http import PermissionDenied, now_iso, today_utc
from ..types import CollectContext, MissingCredential, RunResult
from .analytics_extended import REPORTS, analytics_catalog, collect_report
from .collectors import _fetch_subscription_report
from .extended_resources import (
    app_availability,
    app_metadata,
    in_app_purchases,
    performance_overview,
    product_availability,
    purchase_prices,
    review_submissions,
    subscription_offers,
    subscription_prices,
    subscriptions,
    testflight_builds,
    testflight_feedback,
    testflight_groups,
)

RECORD_LIMIT = 3000

DATA_LINES = (
    ("apple_app_metadata", "App Store 应用资料", 1),
    ("apple_analytics_catalog", "App Store Analytics 报表目录", 1),
    ("apple_subscription_event", "订阅生命周期与获客来源", 3),
    ("apple_subscription_state", "订阅状态与获客来源", 3),
    ("apple_purchases_detail", "App Store 购买及来源明细", 2),
    ("apple_retention_messaging", "取消挽留消息", 4),
    ("apple_crashes_expanded", "设备崩溃样本明细", 8),
    ("apple_sessions_context", "设备会话样本明细", 8),
    ("apple_testflight", "TestFlight 构建状态", 1),
    ("apple_testflight_groups", "TestFlight 测试组", 1),
    ("apple_testflight_crash_feedback", "TestFlight 崩溃反馈", 1),
    ("apple_testflight_screenshot_feedback", "TestFlight 截图反馈", 1),
    ("apple_review_submissions", "App Store 审核状态", 1),
    ("apple_performance_overviews", "App Store 性能概况", 3),
    ("apple_products", "App Store 内购商品", 1),
    ("apple_purchase_prices", "App Store 各地区内购价格", 1),
    ("apple_subscription_products", "App Store 订阅商品", 1),
    ("apple_subscription_prices", "App Store 各地区订阅价格", 1),
    ("apple_subscription_offers", "App Store 订阅优惠", 1),
    ("apple_product_availability", "App Store 商品可售地区", 1),
    ("apple_availability", "App Store 上架地区", 1),
)

SOURCE_ERRORS = (PermissionDenied, MissingCredential, RuntimeError, OSError, ValueError, KeyError)


def _failure(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, (PermissionDenied, MissingCredential)):
        return "denied", "App Store Connect credentials lack access to this dataset"
    if "HTTP 404" in str(exc):
        return "unsupported", "App Store Connect did not expose this resource for the app"
    if "HTTP 429" in str(exc):
        return "error", "App Store Connect rate limited this dataset"
    return "error", "App Store Connect data could not be read or validated"


def collect_extended(ctx: CollectContext) -> RunResult:
    old = ctx.state.load("extended", {}).get("datasets") or {}
    datasets = {}
    checked_at = now_iso()
    changed = 0

    def update(key: str, rows: list[dict], *,
               state: str | None = None, detail: str = "", snapshot: bool = False):
        nonlocal changed
        previous = old.get(key, {})
        payload = {
            **previous,
            "state": state or ("ok" if rows else "waiting"),
            "detail": detail or ("" if rows else "App Store Connect returned no rows"),
            "observed_at": checked_at,
        }
        if rows:
            preview = sorted(rows, key=lambda row: row.get("date") or "", reverse=True)[:RECORD_LIMIT]
            latest = max((row["date"] for row in rows if row.get("date")), default=None)
            payload.update({
                "records": preview, "record_count": len(rows), "truncated": len(rows) > RECORD_LIMIT,
                "latest": latest or (checked_at[:10] if snapshot else None),
            })
            if payload["state"] == "ok":
                payload["last_success"] = checked_at
            if payload["truncated"]:
                limit_note = f"Showing the latest {RECORD_LIMIT} of {len(rows)} archived rows."
                payload["detail"] = " ".join(filter(None, (payload["detail"], limit_note)))
        if payload["state"] != previous.get("state") or payload.get("records") != previous.get("records"):
            changed += 1
        datasets[key] = payload

    def collect(key, callback, *, snapshot=True, detail=""):
        try:
            rows = callback()
            update(key, rows, snapshot=snapshot, detail=detail if rows else "")
            return rows
        except SOURCE_ERRORS as exc:
            state, message = _failure(exc)
            update(key, [], state=state, detail=message)
            return None

    try:
        catalogue, available_reports = analytics_catalog(ctx)
        update("apple_analytics_catalog", catalogue, snapshot=True)
        for spec in REPORTS:
            try:
                rows, _, incomplete = collect_report(ctx, spec, available_reports)
                details = ""
                if spec.key == "apple_purchases_detail":
                    details = "Paying users are unique within a report row; counts do not add across rows."
                if incomplete:
                    details = f"{incomplete} report instance(s) could not be completed; prior records kept where available."
                update(spec.key, rows, state="error" if incomplete else None, detail=details if rows or incomplete else "")
            except SOURCE_ERRORS as exc:
                state, detail = _failure(exc)
                update(spec.key, [], state=state, detail=detail)
    except SOURCE_ERRORS as exc:
        state, detail = _failure(exc)
        update("apple_analytics_catalog", [], state=state, detail=detail)
        for spec in REPORTS:
            update(spec.key, [], state=state, detail=detail)

    collect("apple_app_metadata", lambda: app_metadata(ctx))
    builds = collect("apple_testflight", lambda: testflight_builds(ctx), snapshot=False)
    collect("apple_testflight_groups", lambda: testflight_groups(ctx))
    build_refs = {row["build_id"]: row for row in builds or old.get("apple_testflight", {}).get("records") or []}

    def join_feedback(kind):
        rows = testflight_feedback(ctx, kind)
        for row in rows:
            build = build_refs.get(row.get("build_id"), {})
            row.update({"version": build.get("version"), "build": build.get("build")})
        return rows

    collect("apple_testflight_crash_feedback", lambda: join_feedback("crash"), snapshot=False)
    collect("apple_testflight_screenshot_feedback", lambda: join_feedback("screenshot"), snapshot=False)
    collect("apple_review_submissions", lambda: review_submissions(ctx), snapshot=False)
    collect("apple_performance_overviews", lambda: performance_overview(ctx),
            detail="Snapshot of Apple's version-level insights; the latest date is the collection date.")
    purchases = collect("apple_products", lambda: in_app_purchases(ctx))
    if purchases is None:
        source = datasets["apple_products"]
        update("apple_purchase_prices", [], state=source["state"], detail=source["detail"])
    else:
        collect("apple_purchase_prices", lambda: purchase_prices(ctx, purchases))
    products = collect("apple_subscription_products", lambda: subscriptions(ctx))
    if products is None:
        for key in ("apple_subscription_prices", "apple_subscription_offers"):
            source = datasets["apple_subscription_products"]
            update(key, [], state=source["state"], detail=source["detail"])
    else:
        collect("apple_subscription_prices", lambda: subscription_prices(ctx, products))
        collect("apple_subscription_offers", lambda: subscription_offers(ctx, products))
    if purchases is not None and products is not None:
        collect("apple_product_availability", lambda: product_availability(ctx, purchases + products))
    else:
        source = datasets["apple_products" if purchases is None else "apple_subscription_products"]
        update("apple_product_availability", [], state=source["state"], detail=source["detail"])
    collect("apple_availability", lambda: app_availability(ctx))

    ctx.state.save("extended", {"_updated_at": checked_at, "datasets": datasets})
    issues = [key for key, item in datasets.items() if item["state"] in {"error", "denied"}]
    return RunResult(fetched=changed, skipped=len(datasets) - changed,
                     partial_error=f"{len(issues)} Apple dataset(s) require attention." if issues else None,
                     stats={"datasets": {key: item["state"] for key, item in datasets.items()}})


def parse_win_back(tsv: str, day: str) -> dict[str, list[dict]]:
    columns = {
        "Subscription Name": "subscription", "Subscription Apple ID": "product_id",
        "Subscription Group ID": "group_id", "Territory": "territory",
        "Standard Subscription Duration": "duration", "Paid Subscription Tenure": "paid_tenure_months",
        "Time Since Last Subscribed": "months_since_churn",
        "Has Previously Redeemed Win-Back Offer": "had_win_back",
        "Time Since Last Win-Back Offer": "months_since_win_back",
    }
    reader = csv.DictReader(io.StringIO(tsv.removeprefix("\ufeff")), delimiter="\t", strict=True)
    if not {"App Apple ID", "Churned Subscription Count"}.issubset(reader.fieldnames or []):
        raise ValueError("Unexpected Win-back eligibility report columns")
    apps: dict[str, list[dict]] = {}
    for row in reader:
        app = row.get("App Apple ID")
        if not app or not app.isdigit():
            continue
        value = row.get("Churned Subscription Count") or ""
        try:
            count = int(value)
        except ValueError:
            continue
        if count >= 0:
            apps.setdefault(app, []).append({"date": day, "churned_subscriptions": count,
                                             **{key: row[field] for field, key in columns.items() if row.get(field)}})
    return apps


def collect_win_back(ctx: CollectContext) -> RunResult:
    """The vendor report covers all apps, so fetch it once per connection."""
    state = ctx.state.load("win_back", {})
    apps = state.get("apps") or {}
    progress = set(state.get("received") or [])
    fetched = 0
    latest = today_utc() - timedelta(days=1)
    window = max(1, min(int(ctx.options.get("win_back_days", 14)), 90))
    try:
        for offset in reversed(range(window)):
            day = (latest - timedelta(days=offset)).isoformat()
            if day in progress:
                continue
            path = f"subscriptions/win_back/{day}.tsv"
            if ctx.raw.exists(path):
                tsv = ctx.raw.read(path).decode("utf-8-sig")
            else:
                tsv = _fetch_subscription_report(ctx, "WIN_BACK_ELIGIBILITY", day)
            if tsv is None:
                continue
            parsed = parse_win_back(tsv, day)
            if not ctx.raw.exists(path):
                ctx.raw.write(path, tsv)
            for app, rows in parsed.items():
                apps[app] = [*apps.get(app, []), *rows]
                apps[app].sort(key=lambda row: row["date"], reverse=True)
                apps[app] = apps[app][:RECORD_LIMIT]
            progress.add(day)
            fetched += 1
        status, detail = ("ok", "") if apps else ("waiting", "No Win-back eligibility rows returned")
    except (*SOURCE_ERRORS, csv.Error) as exc:
        status, detail = _failure(exc)
    checked_at = now_iso()
    ctx.state.save("win_back", {
        **state, "apps": apps, "received": sorted(progress), "state": status, "detail": detail,
        "checked_at": checked_at,
        "last_success": checked_at if status == "ok" else state.get("last_success"),
    })
    return RunResult(fetched=fetched, stats={"win_back": status, "apps": len(apps)},
                     partial_error=detail if status in {"denied", "error"} else None)
