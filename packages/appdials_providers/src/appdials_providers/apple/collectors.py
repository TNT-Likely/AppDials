"""App Store Connect 的采集器。

作用域划分：
  connection 级：sales / sales_periodic / subscriptions / finance —— 一份 TSV 含账号下全部 App，
                 当成 App 级会把同一份报告拉 N 遍
  target 级   ：analytics / diagnostics / reviews / ratings / versions —— API 按 App 查
"""

from __future__ import annotations

import csv
import json
from datetime import date, timedelta
from urllib.parse import quote

from .._http import PermissionDenied, http_get, http_post_json, log, now_iso, today_utc
from ..ports import RawStore
from ..types import CollectContext, MissingCredential, RunResult
from .analytics_files import fetch_instance, read_report
from .client import API, asc_headers, paged
from .parse import (
    merge_aso_snapshot,
    parse_analytics_raw,
    parse_finance_tsv,
    parse_offer_code_tsv,
    parse_perf_power_metrics,
    parse_sales_tsv,
    parse_sessions_period,
    parse_subscriber_cohorts,
    parse_subscription_event_tsv,
    parse_subscription_tsv,
    pending_sales_days,
)

# 各国星级汇总的基础商店（主要市场 + 英语区），实际查询还会并入所有有下载记录的国家
LOOKUP_COUNTRIES = ["cn", "us", "hk", "tw", "jp", "sg", "my", "gb", "ca", "au", "de", "kr"]
# 单次最多查多少个商店——按下载量排序取前 N，避免为了个别零星国家多打几十个请求
LOOKUP_MAX = 45


def _app_name(ctx: CollectContext) -> str:
    """状态里给 App 用的键。迁移时保证 = 旧 ASC_APPS 里的名字（"Orbit"），
    看板聚合按它取数，换了字符串数字就对不上了。"""
    return ctx.options.get("app_name") or ctx.external_id or "?"


# ── 1. Sales Reports（connection 级）───────────────────────────────────

SALES_WINDOW_DAYS = 365


def _unavailable(exc: Exception) -> bool:
    """报告拿不到的两种正常情况。

    404 —— 那个周期没有销售数据。
    410 —— 超出苹果的保留期，永久拿不到了。苹果自己的说法是：
           日报告 365 天、周报告 52 周、月报告 12 个月、年报告永久。
           这正是本系统要把数据落到本地的原因。
    """
    text = str(exc)
    return "HTTP 404" in text or "HTTP 410" in text


def _fetch_sales(ctx: CollectContext, frequency: str, report_date: str) -> str | None:
    vendor = ctx.require(
        "ASC_VENDOR_NUMBER",
        "在「销售和趋势报告」页面上，形如「your name - 12345678」；"
        "不是右上角那串（那是 Team ID，填了会报 PARAMETER_ERROR）",
    )
    url = (
        f"{API}/salesReports"
        f"?filter[frequency]={frequency}"
        f"&filter[reportDate]={report_date}"
        f"&filter[reportSubType]=SUMMARY"
        f"&filter[reportType]=SALES"
        f"&filter[vendorNumber]={vendor}"
    )
    headers = {**asc_headers(ctx), "Accept": "application/a-gzip"}
    try:
        return http_get(url, headers).decode("utf-8", "replace")
    except RuntimeError as exc:
        if _unavailable(exc):
            return None
        raise


def collect_sales(ctx: CollectContext) -> RunResult:
    """回填每日销售数据。已有的日期不会重复请求，所以可以天天跑。

    苹果对 DAILY 报告只保留过去 365 天，超出的部分永久拿不到——这也是为什么要
    尽早把数据落到本地（趋势模块 2027 年就停止生成报告了）。
    """
    backfill_days = int(ctx.options.get("backfill_days", SALES_WINDOW_DAYS))
    store: dict = ctx.state.load("sales_daily", {})
    days = store.setdefault("days", {})

    end = today_utc() - timedelta(days=1)  # 当天数据尚未生成
    pending = pending_sales_days(days, end=end, backfill_days=backfill_days)

    fetched = 0
    if not pending:
        log("销售报告：已是最新，无需请求")
    else:
        log(f"销售报告：待拉取 {len(pending)} 天（{pending[-1]} … {pending[0]}）")
        for day in sorted(pending):
            tsv = _fetch_sales(ctx, "DAILY", day)
            if tsv is None:
                days[day] = {"_empty": True}
                continue
            ctx.raw.write(f"sales/{day}.tsv", tsv)
            days[day] = parse_sales_tsv(tsv)
            fetched += 1
            if fetched % 20 == 0:
                log(f"  …已拉 {fetched} 天")
                ctx.state.save("sales_daily", store)  # 中途落盘，断了也不用从头再来

        store["_updated_at"] = now_iso()
        ctx.state.save("sales_daily", store)
        with_data = sum(1 for v in days.values() if v and not v.get("_empty"))
        log(f"销售报告：本轮新增 {fetched} 天有数据，累计有数据 {with_data} 天 / "
            f"已请求 {len(days)} 天")

    coverage = _audit_coverage(ctx)
    return RunResult(
        fetched=fetched,
        skipped=len(days) - len(pending),
        stats={"days_with_data": coverage["daily_days_with_data"],
               "recoverable_gaps": len(coverage["daily_missing_still_recoverable"]),
               "lost_days": len(coverage["daily_missing_past_apple_window"])},
    )


def sales_day_status(day: date, today: date, days: dict, raw: RawStore) -> str:
    """A missing app in a delivered account report is not a missing report."""
    key = day.isoformat()
    entry = days.get(key)
    if entry and not entry.get("_empty"):
        return "ready"
    if day >= today:
        return "waiting"
    if raw.exists(f"sales/{key}.tsv"):
        return "local"
    if (today - day).days > SALES_WINDOW_DAYS:
        return "expired"
    # An explicit retry is allowed even after automatic retries of a 404 stop.
    return "download"


def repair_sales(ctx: CollectContext, *, selection: dict[date, str]) -> RunResult:
    """Fill only the reviewed gaps. A local restore may never fall back to the network."""
    store = ctx.state.load("sales_daily", {})
    days = store.setdefault("days", {})
    downloaded, restored, unavailable, skipped = [], [], [], []
    error = None
    for day, action in sorted(selection.items()):
        key = day.isoformat()
        if sales_day_status(day, today_utc(), days, ctx.raw) != action:
            skipped.append(key)
            continue
        path = f"sales/{key}.tsv"
        try:
            if action == "local":
                tsv = ctx.raw.read(path).decode("utf-8-sig")
            else:
                tsv = _fetch_sales(ctx, "DAILY", key)
            if tsv is None:
                days[key] = {"_empty": True}
                unavailable.append(key)
            else:
                report = parse_sales_tsv(tsv)
                if not report:
                    raise ValueError(f"No valid sales rows for {key}")
                if action == "download":
                    ctx.raw.write(path, tsv)
                    downloaded.append(key)
                else:
                    restored.append(key)
                days[key] = report
        except (OSError, ValueError, RuntimeError) as exc:
            if not (downloaded or restored or unavailable):
                raise
            # Preserve completed days and rebuild the affected dashboards after a
            # partial run. A later attempt can start at the first remaining gap.
            error = f"{key}: {exc}"
            break
        store["_updated_at"] = now_iso()
        ctx.state.save("sales_daily", store)
    _audit_coverage(ctx)
    return RunResult(fetched=len(downloaded) + len(restored),
                     skipped=len(unavailable) + len(skipped), partial_error=error,
                     stats={"downloaded": downloaded, "restored": restored,
                            "unavailable": unavailable, "skipped": skipped})


def _audit_coverage(ctx: CollectContext) -> dict:
    """体检本地历史的完整性：哪些日期还没抓、哪些即将过期。

    苹果 DAILY 只保留 365 天，所以「还没抓且已超过 365 天」的日期是永久丢失，
    必须让它显式暴露出来，而不是安静地缺一块。
    """
    daily = ctx.state.load("sales_daily", {}).get("days", {})
    periodic = ctx.state.load("sales_periodic", {})
    yesterday = today_utc() - timedelta(days=1)
    horizon = yesterday - timedelta(days=SALES_WINDOW_DAYS - 1)

    recorded = set(daily)
    missing_recoverable: list[str] = []
    for offset in range(SALES_WINDOW_DAYS):
        day = (yesterday - timedelta(days=offset)).isoformat()
        if day not in recorded:
            missing_recoverable.append(day)

    with_data = sorted(d for d, v in daily.items() if v and not v.get("_empty"))
    permanently_lost: list[str] = []
    if with_data:
        earliest = date.fromisoformat(with_data[0])
        cursor = earliest
        while cursor <= yesterday:
            key = cursor.isoformat()
            if key not in recorded and cursor < horizon:
                permanently_lost.append(key)
            cursor += timedelta(days=1)

    report = {
        "checked_at": now_iso(),
        "daily_days_recorded": len(recorded),
        "daily_days_with_data": len(with_data),
        "daily_earliest": with_data[0] if with_data else None,
        "daily_latest": with_data[-1] if with_data else None,
        "daily_missing_still_recoverable": missing_recoverable,
        "daily_missing_past_apple_window": permanently_lost,
        "monthly_recorded": len(periodic.get("monthly", {})),
        "weekly_recorded": len(periodic.get("weekly", {})),
    }
    ctx.state.save("coverage", report)

    log(f"完整性：daily 有数据 {len(with_data)} 天（{report['daily_earliest']} ~ "
        f"{report['daily_latest']}）")
    if missing_recoverable:
        log(f"完整性：{len(missing_recoverable)} 天还能补，下次采集会自动补上")
    if permanently_lost:
        log(f"⚠️  完整性：{len(permanently_lost)} 天已超出苹果 365 天窗口，无法再取回"
            f"（最早 {permanently_lost[0]}）——只能依赖月/周报告的汇总值")
    return report


def _month_keys(since: str, until: date) -> list[str]:
    year, month = (int(x) for x in since.split("-"))
    out: list[str] = []
    while (year, month) <= (until.year, until.month):
        out.append(f"{year:04d}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return out


def _sunday_keys(weeks: int, end: date) -> list[str]:
    """苹果的 WEEKLY 报告以周日为周结束日。"""
    latest_sunday = end - timedelta(days=(end.weekday() + 1) % 7)
    return [(latest_sunday - timedelta(days=7 * i)).isoformat() for i in range(weeks)]


def collect_sales_periodic(ctx: CollectContext) -> RunResult:
    """月度 / 周度报告双轨备份——这是防数据丢失的关键一环。

    苹果各粒度的保留期不一样（错误信息里的原话）：
        日报告 365 天 · 周报告 52 周 · 月报告 12 个月 · 年报告永久
    所以每一档都趁还在的时候抓下来存本地，过期之后本地这份就是唯一的历史。
    超出保留期的请求会收到 410，当作「不可用」跳过，不算失败。
    """
    since_month = ctx.options.get("since_month", "2025-10")
    weeks = int(ctx.options.get("weeks", 52))
    store: dict = ctx.state.load("sales_periodic", {"monthly": {}, "weekly": {}, "yearly": {}})
    yesterday = today_utc() - timedelta(days=1)
    fetched = skipped = 0

    # 月度：当月还没结束，只拉到上个月
    last_full_month = (yesterday.replace(day=1) - timedelta(days=1))
    for key in _month_keys(since_month, last_full_month):
        if key in store["monthly"]:
            skipped += 1
            continue
        tsv = _fetch_sales(ctx, "MONTHLY", key)
        if tsv is None:
            store["monthly"][key] = {"_empty": True}
            continue
        ctx.raw.write(f"sales_monthly/{key}.tsv", tsv)
        store["monthly"][key] = parse_sales_tsv(tsv)
        fetched += 1
        log(f"销售报告（月）：{key} 已入库")

    # 周度
    for key in _sunday_keys(weeks, yesterday):
        if key in store["weekly"]:
            skipped += 1
            continue
        tsv = _fetch_sales(ctx, "WEEKLY", key)
        if tsv is None:
            store["weekly"][key] = {"_empty": True}
            continue
        ctx.raw.write(f"sales_weekly/{key}.tsv", tsv)
        store["weekly"][key] = parse_sales_tsv(tsv)
        fetched += 1

    # 年度
    for year in range(2025, yesterday.year + 1):
        key = str(year)
        if key in store["yearly"]:
            skipped += 1
            continue
        tsv = _fetch_sales(ctx, "YEARLY", key)
        if tsv is None:
            continue  # 当年未结束时苹果不出年报，留空以便明年再试
        ctx.raw.write(f"sales_yearly/{key}.tsv", tsv)
        store["yearly"][key] = parse_sales_tsv(tsv)
        fetched += 1
        log(f"销售报告（年）：{key} 已入库")

    store["_updated_at"] = now_iso()
    ctx.state.save("sales_periodic", store)
    log(f"销售报告双轨：月 {len(store['monthly'])} 个 · 周 {len(store['weekly'])} 个 · "
        f"年 {len(store['yearly'])} 个")
    return RunResult(fetched=fetched, skipped=skipped,
                     stats={"monthly": len(store["monthly"]), "weekly": len(store["weekly"]),
                            "yearly": len(store["yearly"])})


# ── 1b. Subscriptions & Finance Reports（connection 级）─────────────────

SUBSCRIPTIONS_BACKFILL_DAYS = 90
SUBSCRIPTIONS_RETRY_EMPTY_DAYS = 10
SUBSCRIBER_BACKFILL_DAYS = 90
OFFER_CODE_BACKFILL_DAYS = 30
FINANCE_MONTHS = 12


def _fetch_subscription_report(
    ctx: CollectContext,
    report_type: str,
    report_date: str,
    *,
    sub_type: str = "SUMMARY",
) -> str | None:
    vendor = ctx.require(
        "ASC_VENDOR_NUMBER",
        "在「销售和趋势报告」页面上，形如「your name - 12345678」；"
        "不是右上角那串（那是 Team ID，填了会报 PARAMETER_ERROR）",
    )
    version = "1_0" if report_type in {"SUBSCRIPTION_OFFER_CODE_REDEMPTION", "WIN_BACK_ELIGIBILITY"} else "1_3"
    url = (
        f"{API}/salesReports"
        f"?filter[frequency]=DAILY"
        f"&filter[reportDate]={report_date}"
        f"&filter[reportSubType]={sub_type}"
        f"&filter[reportType]={report_type}"
        f"&filter[vendorNumber]={vendor}"
        f"&filter[version]={version}"
    )
    headers = {**asc_headers(ctx), "Accept": "application/a-gzip"}
    try:
        return http_get(url, headers).decode("utf-8", "replace")
    except PermissionDenied:
        raise
    except RuntimeError as exc:
        if _unavailable(exc):
            return None
        raise


def _replay_subscriber_cohorts(
    ctx: CollectContext,
    *,
    permission_denied: bool,
    empty_subscriber: set[str],
    empty_offer_codes: set[str],
) -> dict:
    """从本地原始件重放 SUBSCRIBER 与 SUBSCRIPTION_OFFER_CODE_REDEMPTION，保存隐私安全聚合结果。"""
    sub_files = [k for k in ctx.raw.list("subscriptions/subscriber") if k.endswith(".tsv")]
    cohorts_by_app = parse_subscriber_cohorts(
        ctx.raw.read(k).decode("utf-8-sig", "replace") for k in sub_files
    )

    oc_files = [k for k in ctx.raw.list("subscriptions/offer_codes") if k.endswith(".tsv")]
    # 按 (app_id, code, offer_name, subscription) 跨天汇总 offer code 兑换
    oc_agg: dict[str, dict[tuple[str, str, str], dict]] = {}
    for key in oc_files:
        parsed_day = parse_offer_code_tsv(ctx.raw.read(key).decode("utf-8-sig", "replace"))
        for app_id, items in parsed_day.items():
            app_map = oc_agg.setdefault(app_id, {})
            for item in items:
                k = (item["code"], item["offer_name"], item["subscription"])
                acc = app_map.setdefault(k, {"redemptions": 0, "countries": {}})
                red = int(item.get("redemptions") or 0)
                acc["redemptions"] += red
                tc = item.get("top_country")
                if tc:
                    acc["countries"][tc] = acc["countries"].get(tc, 0) + max(red, 1)

    offer_codes_by_app: dict[str, list[dict]] = {}
    for app_id, items_map in oc_agg.items():
        rows: list[dict] = []
        for (code, offer_name, subscription), acc in items_map.items():
            countries = acc["countries"]
            top_country = (
                min(countries.items(), key=lambda kv: (-kv[1], kv[0]))[0]
                if countries else None
            )
            rows.append({
                "code": code,
                "offer_name": offer_name,
                "subscription": subscription,
                "redemptions": acc["redemptions"],
                "top_country": top_country,
            })
        rows.sort(key=lambda r: (-r["redemptions"], r["code"], r["offer_name"], r["subscription"]))
        offer_codes_by_app[app_id] = rows

    apps_payload: dict[str, dict] = {}
    for app_id in sorted(set(cohorts_by_app) | set(offer_codes_by_app)):
        cohort_entry = cohorts_by_app.get(app_id) or {}
        apps_payload[app_id] = {
            "cohorts": cohort_entry.get("cohorts", []),
            "offer_codes": offer_codes_by_app.get(app_id, []),
            "total_subscribers": cohort_entry.get("total_subscribers", 0),
            "paid_subscribers": cohort_entry.get("paid_subscribers", 0),
        }

    payload = {
        "apps": apps_payload,
        "permission_denied": permission_denied,
        "_empty_subscriber": sorted(empty_subscriber),
        "_empty_offer_codes": sorted(empty_offer_codes),
        "_updated_at": now_iso(),
    }
    ctx.state.save("subscriber_cohorts", payload)
    return payload


def collect_subscriptions(ctx: CollectContext) -> RunResult:
    """每日订阅存量（SUBSCRIPTION）、订阅事件（SUBSCRIPTION_EVENT）、
    订阅者明细留存（SUBSCRIBER）与优惠码兑换（SUBSCRIPTION_OFFER_CODE_REDEMPTION），connection 级。

    404/410 记为 _empty（近 10 天自动重试）；403（PermissionDenied）静默落盘标记，不阻断整轮运行。
    """
    backfill_days = int(ctx.options.get("backfill_days", SUBSCRIPTIONS_BACKFILL_DAYS))
    retry_empty_days = int(ctx.options.get("retry_empty_days", SUBSCRIPTIONS_RETRY_EMPTY_DAYS))
    store: dict = ctx.state.load("subscriptions", {})
    days = store.setdefault("days", {})
    events = store.setdefault("events", {})

    end = today_utc() - timedelta(days=1)
    pending_subs = pending_sales_days(
        days, end=end, backfill_days=backfill_days, retry_empty_days=retry_empty_days
    )
    pending_events = pending_sales_days(
        events, end=end, backfill_days=backfill_days, retry_empty_days=retry_empty_days
    )
    skipped = max(0, backfill_days - len(pending_subs)) + max(0, backfill_days - len(pending_events))
    fetched = 0

    cohort_store: dict = ctx.state.load("subscriber_cohorts", {})
    empty_subscriber = set(cohort_store.get("_empty_subscriber") or [])
    empty_offer_codes = set(cohort_store.get("_empty_offer_codes") or [])

    try:
        for day in sorted(pending_subs):
            tsv = _fetch_subscription_report(ctx, "SUBSCRIPTION", day)
            if tsv is None:
                days[day] = {"_empty": True}
                continue
            ctx.raw.write(f"subscriptions/{day}.tsv", tsv)
            days[day] = parse_subscription_tsv(tsv)
            fetched += 1
            if fetched % 20 == 0:
                store["permission_denied"] = False
                store["_updated_at"] = now_iso()
                ctx.state.save("subscriptions", store)

        for day in sorted(pending_events):
            tsv = _fetch_subscription_report(ctx, "SUBSCRIPTION_EVENT", day)
            if tsv is None:
                events[day] = {"_empty": True}
                continue
            ctx.raw.write(f"subscription_events/{day}.tsv", tsv)
            events[day] = parse_subscription_event_tsv(tsv)
            fetched += 1
            if fetched % 20 == 0:
                store["permission_denied"] = False
                store["_updated_at"] = now_iso()
                ctx.state.save("subscriptions", store)
    except PermissionDenied:
        store["permission_denied"] = True
        store["_updated_at"] = now_iso()
        ctx.state.save("subscriptions", store)
        _replay_subscriber_cohorts(
            ctx,
            permission_denied=True,
            empty_subscriber=empty_subscriber,
            empty_offer_codes=empty_offer_codes,
        )
        log("订阅报告：API 密钥无权读取订阅报告（HTTP 403），已跳过")
        return RunResult(fetched=fetched, skipped=skipped, stats={"permission_denied": True})

    store["permission_denied"] = False
    store["_updated_at"] = now_iso()
    ctx.state.save("subscriptions", store)

    # 额外拉取 SUBSCRIBER DETAILED（近 90 天）与 OFFER CODE REDEMPTION（近 30 天）；403 优雅跳过
    retry_cutoff = (end - timedelta(days=max(retry_empty_days, 1) - 1)).isoformat()
    sub_backfill = int(ctx.options.get("subscriber_backfill_days", SUBSCRIBER_BACKFILL_DAYS))
    oc_backfill = int(ctx.options.get("offer_code_backfill_days", OFFER_CODE_BACKFILL_DAYS))
    cohorts_permission_denied = False
    subscriber_fetched = 0
    offer_code_fetched = 0

    sub_days = sorted((end - timedelta(days=offset)).isoformat() for offset in range(sub_backfill))
    try:
        for day in sub_days:
            raw_key = f"subscriptions/subscriber/{day}.tsv"
            if ctx.raw.exists(raw_key):
                skipped += 1
                continue
            if day in empty_subscriber and day < retry_cutoff:
                skipped += 1
                continue
            tsv = _fetch_subscription_report(ctx, "SUBSCRIBER", day, sub_type="DETAILED")
            if tsv is None:
                empty_subscriber.add(day)
                continue
            ctx.raw.write(raw_key, tsv)
            empty_subscriber.discard(day)
            fetched += 1
            subscriber_fetched += 1
    except PermissionDenied:
        cohorts_permission_denied = True
        log("订阅者明细报告（SUBSCRIBER）：API 密钥无权读取（HTTP 403），已跳过")
    except RuntimeError as exc:
        if "HTTP 400" in str(exc):
            log(f"订阅者明细报告（SUBSCRIBER）：接口返回 400，已跳过（{str(exc).splitlines()[0]}）")
        else:
            log(f"订阅者明细报告（SUBSCRIBER）：拉取中断，保留已落盘文件（{str(exc).splitlines()[0]}）")

    oc_days = sorted((end - timedelta(days=offset)).isoformat() for offset in range(oc_backfill))
    try:
        for day in oc_days:
            raw_key = f"subscriptions/offer_codes/{day}.tsv"
            if ctx.raw.exists(raw_key):
                skipped += 1
                continue
            if day in empty_offer_codes and day < retry_cutoff:
                skipped += 1
                continue
            tsv = _fetch_subscription_report(
                ctx, "SUBSCRIPTION_OFFER_CODE_REDEMPTION", day, sub_type="SUMMARY"
            )
            if tsv is None:
                empty_offer_codes.add(day)
                continue
            ctx.raw.write(raw_key, tsv)
            empty_offer_codes.discard(day)
            fetched += 1
            offer_code_fetched += 1
    except PermissionDenied:
        cohorts_permission_denied = True
        log("订阅优惠码报告（OFFER_CODE）：API 密钥无权读取（HTTP 403），已跳过")
    except RuntimeError as exc:
        if "HTTP 400" in str(exc):
            log(f"订阅优惠码报告（OFFER_CODE）：接口返回 400，已跳过（{str(exc).splitlines()[0]}）")
        else:
            log(f"订阅优惠码报告（OFFER_CODE）：拉取中断，保留已落盘文件（{str(exc).splitlines()[0]}）")

    cohorts_payload = _replay_subscriber_cohorts(
        ctx,
        permission_denied=cohorts_permission_denied,
        empty_subscriber=empty_subscriber,
        empty_offer_codes=empty_offer_codes,
    )

    days_with_data = sum(1 for v in days.values() if isinstance(v, dict) and not v.get("_empty"))
    events_with_data = sum(1 for v in events.values() if isinstance(v, dict) and not v.get("_empty"))
    log(
        f"订阅报告：本轮新增 {fetched} 份（含明细 {subscriber_fetched} · 优惠码 {offer_code_fetched}），"
        f"累计存量 {days_with_data} 天 · 事件 {events_with_data} 天 · 留存队列 {len(cohorts_payload['apps'])} 个 App"
    )
    return RunResult(
        fetched=fetched,
        skipped=skipped,
        stats={
            "permission_denied": False,
            "days_with_data": days_with_data,
            "event_days_with_data": events_with_data,
            "subscriber_fetched": subscriber_fetched,
            "offer_code_fetched": offer_code_fetched,
            "cohort_apps": len(cohorts_payload["apps"]),
            "cohorts_permission_denied": cohorts_permission_denied,
        },
    )


def _past_completed_months(reference: date, count: int = FINANCE_MONTHS) -> list[str]:
    """返回 reference 之前最近的 count 个完整自然月（升序 YYYY-MM）。"""
    last_full = reference.replace(day=1) - timedelta(days=1)
    y, m = last_full.year, last_full.month
    out: list[str] = []
    for _ in range(count):
        out.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    out.reverse()
    return out


def _fetch_finance(ctx: CollectContext, report_date: str) -> str | None:
    vendor = ctx.require(
        "ASC_VENDOR_NUMBER",
        "在「销售和趋势报告」页面上，形如「your name - 12345678」；"
        "不是右上角那串（那是 Team ID，填了会报 PARAMETER_ERROR）",
    )
    headers = {**asc_headers(ctx), "Accept": "application/a-gzip"}
    for region in ("ZZ", "Z1"):
        url = (
            f"{API}/financeReports"
            f"?filter[reportType]=FINANCIAL"
            f"&filter[regionCode]={region}"
            f"&filter[vendorNumber]={vendor}"
            f"&filter[reportDate]={report_date}"
        )
        try:
            return http_get(url, headers).decode("utf-8", "replace")
        except PermissionDenied:
            raise
        except RuntimeError as exc:
            text = str(exc)
            if "HTTP 404" in text or "HTTP 400" in text:
                continue
            if "HTTP 410" in text:
                return None
            raise
    return None


def _restore_fiscal_bounds(ctx: CollectContext, month: str, existing: dict) -> None:
    """Fill old fiscal dates only when the archived and saved amounts agree."""
    needs_bounds = [(app, item) for app, items in existing.items() if isinstance(items, list)
                    for item in items
                    if isinstance(item, dict) and not (item.get("period_start") and item.get("period_end"))]
    path = f"finance/{month}.tsv"
    if not needs_bounds or not ctx.raw.exists(path):
        return
    try:
        restored = parse_finance_tsv(ctx.raw.read(path).decode("utf-8-sig"))
    except (OSError, ValueError, ArithmeticError, csv.Error):
        log(f"财务报告：保留 {month} 已入库结算，无法从本地报告恢复财务账期")
        return
    by_currency = {(app, item["currency"]): item for app, items in restored.items() for item in items}
    for app, item in needs_bounds:
        report_item = by_currency.get((app, item.get("currency")), {})
        if (report_item.get("period_start") and report_item.get("period_end")
                and item.get("units") == report_item["units"]
                and item.get("proceeds") == report_item["proceeds"]):
            item["period_start"] = report_item["period_start"]
            item["period_end"] = report_item["period_end"]


def collect_finance(ctx: CollectContext) -> RunResult:
    """拉取过去 12 个完整月的财务结算报告（FINANCIAL），connection 级。

    按 ZZ → Z1 顺序回退；404/410 记 _empty；403（PermissionDenied）静默落盘标记。
    """
    months_count = int(ctx.options.get("months", FINANCE_MONTHS))
    store: dict = ctx.state.load("finance_monthly", {})
    months = store.setdefault("months", {})
    target_months = _past_completed_months(today_utc(), months_count)

    fetched = skipped = 0
    try:
        for idx, month_key in enumerate(target_months):
            if month_key in months:
                existing = months[month_key]
                is_empty = isinstance(existing, dict) and existing.get("_empty")
                # 最近 2 个月若之前尚无结算单（_empty），后续运行再试一次
                if not (is_empty and idx >= len(target_months) - 2):
                    if isinstance(existing, dict) and not is_empty:
                        _restore_fiscal_bounds(ctx, month_key, existing)
                    skipped += 1
                    continue
            tsv = _fetch_finance(ctx, month_key)
            if tsv is None:
                months[month_key] = {"_empty": True}
                continue
            ctx.raw.write(f"finance/{month_key}.tsv", tsv)
            months[month_key] = parse_finance_tsv(tsv)
            fetched += 1
            log(f"财务报告：{month_key} 已入库")
    except PermissionDenied:
        store["permission_denied"] = True
        store["_updated_at"] = now_iso()
        ctx.state.save("finance_monthly", store)
        log("财务报告：API 密钥无权读取财务报告（HTTP 403），已跳过")
        return RunResult(fetched=fetched, skipped=skipped, stats={"permission_denied": True})

    store["permission_denied"] = False
    store["_updated_at"] = now_iso()
    ctx.state.save("finance_monthly", store)
    months_with_data = sum(
        1 for v in months.values() if isinstance(v, dict) and not v.get("_empty")
    )
    log(f"财务报告：本轮新增 {fetched} 个月，累计有数据 {months_with_data} 个月")
    return RunResult(
        fetched=fetched,
        skipped=skipped,
        stats={"permission_denied": False, "months_with_data": months_with_data},
    )


# ── 2. Analytics Reports（target 级）────────────────────────────────────


def _ensure_analytics_requests(ctx: CollectContext) -> list[dict]:
    """确保该 App 有 ONGOING + ONE_TIME_SNAPSHOT 两种报告请求。

    ONGOING：从创建那天起每天生成增量。
    ONE_TIME_SNAPSHOT：一次性给出过去 365 天的历史。
    两者都不是即时的——首次创建后通常要等 1~2 天苹果才产出第一批实例。
    """
    app_id = ctx.external_id
    name = _app_name(ctx)
    existing = paged(ctx, f"{API}/apps/{app_id}/analyticsReportRequests")
    have = {r["attributes"].get("accessType") for r in existing}
    for access in ("ONGOING", "ONE_TIME_SNAPSHOT"):
        if access in have or not ctx.options.get("create_analytics_requests", True):
            continue
        log(f"Analytics：为 {name} 创建 {access} 报告请求")
        http_post_json(
            f"{API}/analyticsReportRequests",
            {
                "data": {
                    "type": "analyticsReportRequests",
                    "attributes": {"accessType": access},
                    "relationships": {"app": {"data": {"type": "apps", "id": app_id}}},
                }
            },
            asc_headers(ctx),
        )
        existing = paged(ctx, f"{API}/apps/{app_id}/analyticsReportRequests")
    stalled = [r for r in existing if r["attributes"].get("stoppedDueToInactivity")]
    if stalled:
        log(f"⚠️  {name} 有报告请求因长期未下载被苹果暂停，需重新创建")
    ctx.state.save("analytics_requests",
                   {"_updated_at": now_iso(), "apps": {name: existing}})
    return existing


# 每类报告都要单独查询 instances，只请求看板需要的类型。
# 想看全部报告名单：把 REPORT_ALLOWLIST 设成 None 跑一次，analytics_index 里会列全。
REPORT_ALLOWLIST = (
    "App Downloads",                              # 下载（首次/重新/更新）
    "App Store Discovery and Engagement",         # 展示次数、产品页浏览、来源
    "App Store Discovery and Engagement Detailed",# 展示明细（Campaign / CPP / PPO）
    "App Store Installation and Deletion",        # 安装与删除
    "App Store Pre-Order",                        # 预订（Ordered / Canceled / Fulfilled）
    "App Sessions Standard",                      # 会话 → DAU（排除无 Date 列的 App Sessions Context）
    "App Sessions Detailed",                      # 会话明细
    "App Crashes",                                # 崩溃
    "App Store Purchases",                        # 内购 / 打赏
    "App Opt In",                                 # 分享数据同意率 → opt-in 口径的换算系数
    "App Install Performance",                    # 安装成功率与耗时 → 看不见的流失
    "App Store Web Preview Engagement",           # 网页版商店页 → 官网/搜索导流
    "Platform App Installs",                      # 渠道拆分（App Store / TestFlight）
)
# 以 App Sessions 的 App Download Date 计算留存 Cohort。


def _wanted(report_name: str) -> bool:
    if not REPORT_ALLOWLIST:
        return True
    if report_name in {"App Crashes Expanded", "App Store Purchases Detailed"}:
        # These use the expanded catalogue's report schema and separate grain.
        return False
    return any(report_name.startswith(prefix) for prefix in REPORT_ALLOWLIST)


def _refresh_instances(ctx, prefix, instances, access, index_entry) -> tuple[int, int, int]:
    fetched = skipped = failed = 0
    for instance in instances:
        day = instance.get("attributes", {}).get("processingDate")
        try:
            manifest, fresh = fetch_instance(ctx, prefix, instance, access)
        except (RuntimeError, OSError, ValueError) as exc:
            failed += 1
            # fetch_instance redacts the signed download URL.
            log(f"Analytics: {prefix} {day} incomplete: {exc}")
            continue
        index_entry.setdefault("instances", {})[instance["id"]] = {
            "processing_date": manifest["processing_date"], "segments": manifest["segments"],
            "access": access, "rows": manifest["rows"],
        }
        index_entry["columns"] = manifest["columns"]
        if fresh:
            fetched += 1
            log(f"Analytics: {prefix} {day}: {manifest['rows']} rows")
        else:
            skipped += 1
    return fetched, skipped, failed


def _fetch_period_instances(ctx: CollectContext, report: dict, slug: str,
                            index: dict, access: str) -> tuple[int, int, int]:
    fetched = skipped = failed = 0
    for granularity in ("WEEKLY", "MONTHLY"):
        instances = paged(
            ctx, f"{API}/analyticsReports/{report['id']}/instances?filter[granularity]={granularity}")
        instances.sort(key=lambda item: item["attributes"].get("processingDate", ""), reverse=True)
        suffix = granularity.lower()
        entry = index["reports"].setdefault(f"{slug}__{suffix}", {"dates": {}})
        got, cached, broken = _refresh_instances(
            ctx, f"analytics-{suffix}/{slug}", instances[:12], access, entry)
        fetched += got
        skipped += cached
        failed += broken
    return fetched, skipped, failed


def collect_analytics(ctx: CollectContext) -> RunResult:
    """报告请求 → 下载实例 → 解析成序列，一个 Run 走完。

    报告有几十种（下载、展示、来源、留存、崩溃、删除…），列结构各不相同，
    先原样落盘 + 记录每个报告的列名，再统一解析。
    """
    max_instances = int(ctx.options.get("max_instances", 30))
    name = _app_name(ctx)
    requests = _ensure_analytics_requests(ctx)
    index: dict = ctx.state.load("analytics_index", {"reports": {}})
    fetched = skipped = failed = 0

    for request in requests:
        access = request["attributes"].get("accessType", "?")
        reports = paged(ctx, f"{API}/analyticsReportRequests/{request['id']}/reports")
        for report in reports:
            report_name = report["attributes"].get("name", report["id"])
            if not _wanted(report_name):
                continue
            instances = paged(
                ctx, f"{API}/analyticsReports/{report['id']}/instances?filter[granularity]=DAILY")
            instances.sort(key=lambda item: item["attributes"].get("processingDate", ""), reverse=True)
            slug = report_name.replace(" ", "_").replace("/", "-")
            entry = index["reports"].setdefault(
                slug, {"name": report_name, "app": name, "dates": {}})
            got, cached, broken = _refresh_instances(
                ctx, f"analytics/{slug}", instances[:max_instances], access, entry)
            fetched += got
            skipped += cached
            failed += broken

            if report_name == "App Sessions Standard":
                got, cached, broken = _fetch_period_instances(ctx, report, slug, index, access)
                fetched += got
                skipped += cached
                failed += broken

    if failed and not (fetched or skipped):
        raise RuntimeError(f"Could not download any complete Apple report instance ({failed} failed)")
    if not (fetched or skipped):
        log("Analytics: waiting for reports from Apple")
    index["_updated_at"] = now_iso()
    ctx.state.save("analytics_index", index)
    _parse_analytics(ctx)
    error = f"Could not download {failed} complete Apple report instance(s)" if failed else None
    return RunResult(fetched=fetched, skipped=skipped, partial_error=error,
                     stats={"reports": len(index["reports"]), "failed_instances": failed,
                            "requests_missing": not requests, "awaiting": bool(requests) and not (fetched or skipped)})


def _check_replay_coverage(previous: dict, parsed: dict, key: str, date_field: str) -> None:
    """A partially restored raw directory must not erase known historical days."""
    old_dates = {row[date_field] for row in previous.get(key) or [] if row.get(date_field)}
    new_dates = {row[date_field] for row in parsed.get(key) or [] if row.get(date_field)}
    if missing := old_dates - new_dates:
        raise RuntimeError(f"Saved files do not cover {key} on {min(missing)}. Existing data kept.")


def _parse_analytics(ctx: CollectContext, *, offline: bool = False) -> bool:
    """Replay complete report instances from raw files without contacting Apple."""
    reports = ctx.state.load("analytics_index", {}).get("reports", {})
    purchase_days: set[str] = set()
    has_complete_rows = False

    def read_rows(report: str):
        nonlocal has_complete_rows
        legacy = reports.get(report, {}).get("dates") or {}
        rows = read_report(ctx.raw, f"analytics/{report}", legacy,
                           purchase_days=purchase_days if report == "App_Store_Purchases_Standard" else None)
        has_complete_rows |= bool(rows)
        return rows

    out = parse_analytics_raw(read_rows)

    def read_rows_period(granularity: str):
        legacy = reports.get(f"App_Sessions_Standard__{granularity}", {}).get("dates") or {}
        return read_report(ctx.raw, f"analytics-{granularity}/App_Sessions_Standard", legacy)

    period = {"weekly": parse_sessions_period(read_rows_period("weekly")),
              "monthly": parse_sessions_period(read_rows_period("monthly"))}
    if offline:
        if has_complete_rows:
            previous = ctx.state.load("analytics_series", {})
            if missing := set(previous.get("purchases_complete_days") or []) - purchase_days:
                raise RuntimeError(f"Saved files do not confirm purchases on {min(missing)}. Existing data kept.")
            for key in out:
                if key.endswith("_daily"):
                    _check_replay_coverage(previous, out, key, "date")
        if period["weekly"] or period["monthly"]:
            previous = ctx.state.load("sessions_period", {})
            for key in period:
                _check_replay_coverage(previous, period, key, "period_start")
    if has_complete_rows:
        out["purchases_complete_days"] = sorted(purchase_days)
        out["_updated_at"] = now_iso()
        ctx.state.save("analytics_series", out)
    if period["weekly"] or period["monthly"]:
        period["_updated_at"] = now_iso()
        ctx.state.save("sessions_period", period)
        return True
    if not has_complete_rows:
        log("Apple Analytics: no complete data in the saved report instances")
    return has_complete_rows


def replay_analytics(ctx: CollectContext) -> RunResult:
    replayed = _parse_analytics(ctx, offline=True)
    return RunResult(skipped=int(not replayed), stats={"replayed": replayed})


# ── 3. 评论 / 星级 / 版本（target 级）───────────────────────────────────


def _match_review_versions(ctx: CollectContext, reviews: dict, previous: dict) -> int:
    """Attach only confirmed review IDs from Apple's version-scoped endpoint."""
    low = {key for key, review in reviews.items() if 0 < (review["rating"] or 0) <= 2}
    if not low:
        return 0
    versions = ctx.state.load("versions", {}).get("apps", {})
    recent = sorted(
        (row for rows in versions.values() for row in rows if row.get("id") and row.get("version")),
        key=lambda row: row.get("created") or "", reverse=True,
    )[:6]
    matches: dict[str, set[str]] = {}
    if recent and any(not (previous.get(key) or {}).get("app_version") for key in low):
        headers = asc_headers(ctx)
        for row in recent:
            resource = quote(row["id"], safe="")
            url = f"{API}/appStoreVersions/{resource}/customerReviews?filter[rating]=1,2&limit=200"
            try:
                # Unmatched comments stay visible as concurrent feedback. Bound
                # enrichment cost separately from collecting the full inbox.
                for _ in range(2):
                    payload = json.loads(http_get(url, headers, retries=1, timeout=15))
                    for item in payload.get("data") or []:
                        if item["id"] in low:
                            matches.setdefault(item["id"], set()).add(row["version"])
                    url = (payload.get("links") or {}).get("next")
                    if not url:
                        break
            except (RuntimeError, ValueError):
                log("Apple review version matching is temporarily unavailable.")
                break
    for key in low:
        found = matches.get(key)
        exact = next(iter(found)) if found and len(found) == 1 else None
        if found is None:
            exact = (previous.get(key) or {}).get("app_version")
        if exact:
            reviews[key]["app_version"] = exact
    return sum(bool(reviews[key].get("app_version")) for key in low)


def collect_reviews(ctx: CollectContext) -> RunResult:
    """拉全部评论，标出哪些还没回复——这份清单直接就是待办。"""
    name = _app_name(ctx)
    store = ctx.state.load("reviews", {})
    known = set(store.get("reviews") or {})

    all_reviews: dict[str, dict] = {}
    url = (
        f"{API}/apps/{ctx.external_id}/customerReviews"
        f"?sort=-createdDate&include=response&limit=200"
    )
    headers = asc_headers(ctx)
    responses: dict[str, dict] = {}
    items: list[dict] = []
    while url:
        payload = json.loads(http_get(url, headers))
        items.extend(payload.get("data", []))
        for inc in payload.get("included", []):
            if inc.get("type") == "customerReviewResponses":
                responses[inc["id"]] = inc.get("attributes", {})
        url = payload.get("links", {}).get("next")

    for item in items:
        attrs = item.get("attributes", {})
        rel = (item.get("relationships") or {}).get("response", {}).get("data")
        response_id = rel.get("id") if isinstance(rel, dict) else None
        response = responses.get(response_id) if response_id else None
        all_reviews[item["id"]] = {
            "app": name,
            "rating": attrs.get("rating"),
            "title": attrs.get("title"),
            "body": attrs.get("body"),
            "nickname": attrs.get("reviewerNickname"),
            "created": attrs.get("createdDate"),
            "territory": attrs.get("territory"),
            "responded": response is not None,
            "response_id": response_id,
            "response_body": (response or {}).get("responseBody"),
            "response_date": (response or {}).get("lastModifiedDate"),
        }
    log(f"评论：{name} 共 {len(items)} 条")

    matched = _match_review_versions(ctx, all_reviews, store.get("reviews") or {})
    unanswered = [r for r in all_reviews.values() if not r["responded"] and (r["rating"] or 5) <= 3]
    ctx.state.save("reviews", {"_updated_at": now_iso(), "reviews": all_reviews})
    log(f"评论：其中 3 星及以下且未回复 {len(unanswered)} 条")
    return RunResult(fetched=len(set(all_reviews) - known), skipped=len(known),
                     stats={"total": len(all_reviews), "unanswered_low": len(unanswered),
                            "matched_versions": matched})


def _lookup_countries(ctx: CollectContext) -> list[str]:
    """要查评分的商店列表：基础市场 + 所有有下载记录的国家（按下载量降序）。

    固定市场清单可能漏掉有下载的地区，进而低估全球评分总数。
    销售数据是账号级状态，从 conn_state 跨读。
    """
    conn = ctx.conn_state or ctx.state
    days = conn.load("sales_daily", {}).get("days", {})
    app_ids = {ctx.external_id}
    agg: dict[str, int] = {}
    for entry in days.values():
        if not isinstance(entry, dict):
            continue
        for app_id in app_ids:
            app = entry.get(app_id)
            if isinstance(app, dict):
                for code, units in (app.get("by_country") or {}).items():
                    agg[code.lower()] = agg.get(code.lower(), 0) + units

    ranked = [c for c, _ in sorted(agg.items(), key=lambda kv: -kv[1])]
    out = list(LOOKUP_COUNTRIES)
    for code in ranked:
        if code not in out:
            out.append(code)
    return out[:LOOKUP_MAX]


def collect_ratings_summary(ctx: CollectContext) -> RunResult:
    """各国星级汇总。走公开的 iTunes lookup 接口，不需要密钥。"""
    name = _app_name(ctx)
    countries = _lookup_countries(ctx)
    per_country: dict[str, dict] = {}
    for country in countries:
        try:
            payload = json.loads(
                http_get(f"https://itunes.apple.com/lookup?id={ctx.external_id}&country={country}")
            )
        except RuntimeError:
            continue
        results = payload.get("results") or []
        if not results:
            continue
        item = results[0]
        per_country[country] = {
            "avg": item.get("averageUserRating"),
            "count": item.get("userRatingCount"),
            "avg_current_version": item.get("averageUserRatingForCurrentVersion"),
            "count_current_version": item.get("userRatingCountForCurrentVersion"),
            "version": item.get("version"),
            "released": item.get("currentVersionReleaseDate"),
        }
    out = {name: per_country}
    cn = per_country.get("cn", {})
    rated = {k: v for k, v in per_country.items() if v.get("count")}
    total = sum(v["count"] for v in rated.values())
    weighted = (sum((v.get("avg") or 0) * v["count"] for v in rated.values()) / total
                if total else None)
    log(f"星级：{name} 全球 {total} 个评分、加权 {weighted:.3f} 分"
        f"（{len(rated)}/{len(countries)} 个商店有评分；中国区 {cn.get('count')} 个）"
        if weighted else f"星级：{name} 暂无评分")

    store = ctx.state.load("ratings_summary", {"history": {}})
    store["latest"] = out
    store["history"][today_utc().isoformat()] = out
    store["_updated_at"] = now_iso()
    ctx.state.save("ratings_summary", store)
    return RunResult(fetched=len(per_country), skipped=len(countries) - len(per_country),
                     stats={"total_ratings": total, "stores_rated": len(rated)})


def collect_versions(ctx: CollectContext) -> RunResult:
    """记录各版本上架时间与分阶段发布状态，用于在看板上把下载曲线和发版对齐。"""
    name = _app_name(ctx)
    headers = asc_headers(ctx)
    base_url = (
        f"{API}/apps/{ctx.external_id}/appStoreVersions"
        f"?fields[appStoreVersions]=versionString,appVersionState,appStoreState,createdDate,platform"
    )
    include_url = (
        f"{base_url},appStoreVersionPhasedRelease"
        f"&include=appStoreVersionPhasedRelease&limit=200"
    )
    try:
        payload = json.loads(http_get(include_url, headers))
    except PermissionDenied:
        log("版本：include=appStoreVersionPhasedRelease 返回 403，回退基础版本查询")
        payload = json.loads(http_get(f"{base_url}&limit=200", headers))
    except RuntimeError as exc:
        if "HTTP 400" in str(exc):
            log("版本：include=appStoreVersionPhasedRelease 返回 400，回退基础版本查询")
            payload = json.loads(http_get(f"{base_url}&limit=200", headers))
        else:
            raise

    phased_by_id: dict[str, dict] = {}
    for inc in payload.get("included") or []:
        if inc.get("type") == "appStoreVersionPhasedReleases":
            inc_attrs = inc.get("attributes") or {}
            phased_by_id[inc["id"]] = {
                "id": inc["id"],
                "state": inc_attrs.get("phasedReleaseState"),
                "start_date": inc_attrs.get("startDate"),
                "current_day": inc_attrs.get("currentDayNumber"),
                "pause_duration": inc_attrs.get("totalPauseDuration"),
            }

    versions = []
    for v in payload.get("data", []):
        attrs = v.get("attributes") or {}
        rel = ((v.get("relationships") or {})
               .get("appStoreVersionPhasedRelease") or {}).get("data")
        pr_id = rel.get("id") if isinstance(rel, dict) else None
        versions.append({
            "id": v.get("id"),
            "version": attrs.get("versionString"),
            "state": attrs.get("appVersionState") or attrs.get("appStoreState"),
            "platform": attrs.get("platform"),
            "created": attrs.get("createdDate"),
            "phased_release": phased_by_id.get(pr_id) if pr_id else None,
        })
    log(f"版本：{name} {len(versions)} 个版本记录")
    ctx.state.save("versions", {"_updated_at": now_iso(), "apps": {name: versions}})
    return RunResult(fetched=len(versions), stats={"versions": len(versions)})


# ── 4. Performance & Diagnostics（target 级）───────────────────────────

_LIVE_VERSION_STATES = {
    "READY_FOR_SALE",
    "READY_FOR_DISTRIBUTION",
    "REPLACED_WITH_NEW_VERSION",
}


def collect_diagnostics(ctx: CollectContext) -> RunResult:
    """采集 Xcode 性能/功耗指标（perfPowerMetrics）与最新 2 个上线版本的诊断签名。"""
    name = _app_name(ctx)
    headers = asc_headers(ctx)
    metrics: list[dict] = []
    signatures: list[dict] = []
    permission_denied = False

    # ① App 级性能与功耗指标
    metrics_headers = {**headers, "Accept": "application/vnd.apple.xcode-metrics+json"}
    try:
        raw_body = http_get(f"{API}/apps/{ctx.external_id}/perfPowerMetrics", metrics_headers)
        if raw_body:
            ctx.raw.write("diagnostics/perf_power_metrics.json", raw_body)
            payload = json.loads(raw_body)
            metrics = parse_perf_power_metrics(payload)
    except PermissionDenied:
        permission_denied = True
        log(f"诊断：{name} perfPowerMetrics 无权限（HTTP 403），已跳过")
    except RuntimeError as exc:
        text = str(exc)
        if any(code in text for code in ("HTTP 404", "HTTP 400", "HTTP 406")):
            log(f"诊断：{name} perfPowerMetrics 暂不可用（{text.splitlines()[0]}）")
        else:
            raise
    except ValueError:
        log(f"诊断：{name} perfPowerMetrics 响应非合法 JSON，已跳过")

    # ② 最新 2 个已上线版本的诊断签名
    versions_by_app = (ctx.state.load("versions", {}) or {}).get("apps") or {}
    live_versions = sorted(
        (
            row
            for rows in versions_by_app.values()
            for row in rows
            if row.get("id") and row.get("version") and row.get("state") in _LIVE_VERSION_STATES
        ),
        key=lambda row: row.get("created") or "",
        reverse=True,
    )[:2]

    for ver in live_versions:
        vid = quote(str(ver["id"]), safe="")
        try:
            body = http_get(
                f"{API}/appStoreVersions/{vid}/diagnosticSignatures?limit=20",
                headers,
            )
            payload = json.loads(body or b"{}")
        except PermissionDenied:
            permission_denied = True
            log(f"诊断：{name} diagnosticSignatures 无权限（HTTP 403），已跳过")
            break
        except RuntimeError as exc:
            text = str(exc)
            if "HTTP 404" in text or "HTTP 400" in text:
                continue
            raise
        except ValueError:
            continue

        for item in payload.get("data") or []:
            attrs = item.get("attributes") or {}
            signatures.append({
                "id": item.get("id"),
                "version": ver.get("version"),
                "type": attrs.get("diagnosticType"),
                "signature": attrs.get("signature"),
                "weight": attrs.get("weight"),
                "insight": attrs.get("insight"),
            })

    ctx.state.save(
        "diagnostics",
        {
            "_updated_at": now_iso(),
            "metrics": metrics,
            "signatures": signatures,
            "permission_denied": permission_denied,
        },
    )
    log(f"诊断：{name} 指标 {len(metrics)} 条 · 诊断签名 {len(signatures)} 条")
    return RunResult(
        fetched=len(metrics) + len(signatures),
        stats={
            "metrics": len(metrics),
            "signatures": len(signatures),
            "versions_checked": len(live_versions),
            "permission_denied": permission_denied,
        },
    )


# ── 5. ASO 与商店实验（target 级）──────────────────────────────────────

ASO_DEFAULT_COUNTRIES = ("cn", "us")
ASO_MAX_COUNTRIES = 5
ASO_MAX_KEYWORDS = 20


def _aso_config(ctx: CollectContext) -> tuple[list[str], list[str]]:
    aso_opt = ctx.options.get("aso") if isinstance(ctx.options.get("aso"), dict) else {}
    countries: list[str] = []
    raw_countries = aso_opt.get("countries")
    if isinstance(raw_countries, (list, tuple)):
        for item in raw_countries:
            if isinstance(item, str):
                cc = item.strip().lower()
                if len(cc) == 2 and cc.isalpha() and cc not in countries:
                    countries.append(cc)
    if not countries:
        countries = list(ASO_DEFAULT_COUNTRIES)
    countries = countries[:ASO_MAX_COUNTRIES]

    keywords: list[str] = []
    raw_keywords = aso_opt.get("keywords")
    if isinstance(raw_keywords, (list, tuple)):
        for item in raw_keywords:
            if isinstance(item, str):
                kw = item.strip()
                if kw and kw not in keywords:
                    keywords.append(kw)
    keywords = keywords[:ASO_MAX_KEYWORDS]
    return countries, keywords


def _collect_storefront_experiments(ctx: CollectContext, app_id: str, name: str) -> dict:
    """拉取 ASC 商店实验元数据（CPP / PPO / App Events），缺凭据/403/404 均容错跳过。"""
    custom_pages: list[dict] = []
    experiments: list[dict] = []
    app_events: list[dict] = []
    permission_denied = False

    try:
        headers = asc_headers(ctx)
    except MissingCredential:
        log(f"ASO：{name} 未配置 ASC 凭据，跳过商店实验元数据采集")
        headers = None

    if headers is not None and app_id:
        quoted_id = quote(app_id, safe="")

        # 1) Custom Product Pages (CPP)
        try:
            body = http_get(
                f"{API}/apps/{quoted_id}/appCustomProductPages?limit=50",
                headers,
                retries=1,
                timeout=15,
            )
            payload = json.loads(body or b"{}")
            for item in payload.get("data") or []:
                if not isinstance(item, dict):
                    continue
                attrs = item.get("attributes") or {}
                custom_pages.append({
                    "id": item.get("id"),
                    "name": attrs.get("name"),
                    "url": attrs.get("url"),
                    "visible": attrs.get("visible"),
                })
        except PermissionDenied:
            permission_denied = True
            log(f"ASO：{name} appCustomProductPages 无权限（HTTP 403），已跳过")
        except (RuntimeError, ValueError) as exc:
            log(f"ASO：{name} appCustomProductPages 暂不可用（{str(exc).splitlines()[0]}）")

        # 2) Product Page Optimization (PPO v2)
        try:
            body = http_get(
                f"{API}/apps/{quoted_id}/appStoreVersionExperimentsV2?limit=20",
                headers,
                retries=1,
                timeout=15,
            )
            payload = json.loads(body or b"{}")
            for item in payload.get("data") or []:
                if not isinstance(item, dict):
                    continue
                attrs = item.get("attributes") or {}
                experiments.append({
                    "id": item.get("id"),
                    "name": attrs.get("name"),
                    "state": attrs.get("state"),
                    "traffic_proportion": attrs.get("trafficProportion"),
                    "start_date": attrs.get("startDate"),
                    "end_date": attrs.get("endDate"),
                })
        except PermissionDenied:
            permission_denied = True
            log(f"ASO：{name} appStoreVersionExperimentsV2 无权限（HTTP 403），已跳过")
        except (RuntimeError, ValueError) as exc:
            log(f"ASO：{name} appStoreVersionExperimentsV2 暂不可用（{str(exc).splitlines()[0]}）")

        # 3) In-App Events
        try:
            body = http_get(
                f"{API}/apps/{quoted_id}/appEvents?limit=20",
                headers,
                retries=1,
                timeout=15,
            )
            payload = json.loads(body or b"{}")
            for item in payload.get("data") or []:
                if not isinstance(item, dict):
                    continue
                attrs = item.get("attributes") or {}
                schedules = [
                    s for s in (attrs.get("territorySchedules") or []) if isinstance(s, dict)
                ]
                start_date = attrs.get("startDate")
                if not start_date and schedules:
                    starts = [
                        s.get("eventStart") or s.get("publishStart")
                        for s in schedules
                        if s.get("eventStart") or s.get("publishStart")
                    ]
                    start_date = min(starts) if starts else None
                end_date = attrs.get("endDate")
                if not end_date and schedules:
                    ends = [s.get("eventEnd") for s in schedules if s.get("eventEnd")]
                    end_date = max(ends) if ends else None
                app_events.append({
                    "id": item.get("id"),
                    "reference_name": attrs.get("referenceName"),
                    "badge": attrs.get("badge"),
                    "state": attrs.get("eventState") or attrs.get("state"),
                    "start_date": start_date,
                    "end_date": end_date,
                })
        except PermissionDenied:
            permission_denied = True
            log(f"ASO：{name} appEvents 无权限（HTTP 403），已跳过")
        except (RuntimeError, ValueError) as exc:
            log(f"ASO：{name} appEvents 暂不可用（{str(exc).splitlines()[0]}）")

    return {
        "custom_pages": custom_pages,
        "experiments": experiments,
        "app_events": app_events,
        "permission_denied": permission_denied,
        "_updated_at": now_iso(),
    }


def _find_rss_chart_rank(cc: str, chart_kind: str, app_id: str) -> tuple[int | None, bool]:
    """查询 Apple Marketing Tools 公开 Top 100 榜单排名；返回 (1-indexed rank or None, fetched_ok)。"""
    url = f"https://rss.applemarketingtools.com/api/v2/{cc}/apps/{chart_kind}/100/apps.json"
    try:
        payload = json.loads(http_get(url, retries=1, timeout=15) or b"{}")
    except (RuntimeError, ValueError):
        return None, False
    results = (payload.get("feed") or {}).get("results") or []
    for idx, item in enumerate(results, start=1):
        if isinstance(item, dict) and item.get("id") is not None and str(item.get("id")) == app_id:
            return idx, True
    return None, True


def _find_itunes_keyword_rank(cc: str, keyword: str, app_id: str) -> tuple[int | None, bool]:
    """查询 iTunes Search 公开接口关键词 Top 100 排名；返回 (1-indexed rank or None, fetched_ok)。"""
    url = (
        f"https://itunes.apple.com/search"
        f"?term={quote(keyword, safe='')}&country={cc}&entity=software&limit=100"
    )
    try:
        payload = json.loads(http_get(url, retries=1, timeout=15) or b"{}")
    except (RuntimeError, ValueError):
        return None, False
    results = payload.get("results") or []
    app_id_int = int(app_id) if app_id.isdigit() else None
    for idx, item in enumerate(results, start=1):
        if not isinstance(item, dict):
            continue
        track_id = item.get("trackId")
        if track_id is None:
            continue
        if (app_id_int is not None and track_id == app_id_int) or str(track_id) == app_id:
            return idx, True
    return None, True


def collect_aso(ctx: CollectContext) -> RunResult:
    """采集 ASC 商店实验元数据（CPP / PPO / App Events）以及零鉴权公开榜单/关键词排名。"""
    name = _app_name(ctx)
    app_id = str(ctx.external_id or "").strip()

    # 1) ASC Storefront Experiments Metadata
    sf_payload = _collect_storefront_experiments(ctx, app_id, name)
    ctx.state.save("storefront_experiments", sf_payload)

    # 2) Zero-Auth Public ASO Keyword & Chart Ranking Tracker
    countries, keywords_config = _aso_config(ctx)
    chart_hits: dict[str, dict[str, int | None]] = {}
    keyword_hits: dict[str, dict[str, int | None]] = {}
    charts_ok = 0
    keywords_ok = 0

    for cc in countries:
        free_rank, free_ok = _find_rss_chart_rank(cc, "top-free", app_id)
        paid_rank, paid_ok = _find_rss_chart_rank(cc, "top-paid", app_id)
        charts_ok += int(free_ok) + int(paid_ok)
        chart_hits[cc] = {"free_rank": free_rank, "paid_rank": paid_rank}

        if keywords_config:
            cc_kw_hits: dict[str, int | None] = {}
            for kw in keywords_config:
                rank, ok = _find_itunes_keyword_rank(cc, kw, app_id)
                if ok:
                    keywords_ok += 1
                cc_kw_hits[kw] = rank
            keyword_hits[cc] = cc_kw_hits

    existing_ranks = ctx.state.load("aso_ranks", {})
    today_str = today_utc().isoformat()
    merged = merge_aso_snapshot(
        existing_ranks,
        today_str,
        chart_hits,
        keyword_hits,
        countries=countries,
        keywords_config=keywords_config,
        updated_at=now_iso(),
    )
    ctx.state.save("aso_ranks", merged)

    fetched = (
        len(sf_payload["custom_pages"])
        + len(sf_payload["experiments"])
        + len(sf_payload["app_events"])
        + charts_ok
        + keywords_ok
    )
    log(
        f"ASO：{name} CPP {len(sf_payload['custom_pages'])} · PPO {len(sf_payload['experiments'])} · "
        f"活动 {len(sf_payload['app_events'])} · 榜单查询 {charts_ok}/{len(countries) * 2} · "
        f"关键词查询 {keywords_ok}/{len(countries) * len(keywords_config)}"
    )
    return RunResult(
        fetched=fetched,
        stats={
            "custom_pages": len(sf_payload["custom_pages"]),
            "experiments": len(sf_payload["experiments"]),
            "app_events": len(sf_payload["app_events"]),
            "permission_denied": sf_payload["permission_denied"],
            "countries": countries,
            "keywords_count": len(keywords_config),
            "charts_checked": charts_ok,
            "keywords_checked": keywords_ok,
        },
    )
