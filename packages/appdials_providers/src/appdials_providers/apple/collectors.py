"""App Store Connect 的六个采集器。

由旧 metrics/apple.py 迁入。**迁移原则：逻辑不动，只换三样**——配置从 ctx.cred 来、
读写走 ctx.state / ctx.raw、返回 RunResult。任何口径改动都不属于这次迁移。

作用域划分：
  connection 级：sales / sales_periodic —— 一份 TSV 含账号下全部 App，
                 当成 App 级会把同一份报告拉 N 遍
  target 级   ：analytics / reviews / ratings / versions —— API 按 App 查
"""

from __future__ import annotations

import csv
import io
import json
from datetime import date, timedelta

from .._http import http_get, http_post_json, log, now_iso, today_utc
from ..types import CollectContext, RunResult
from .client import API, asc_headers, paged
from .parse import (
    newest_rows_per_date,
    parse_analytics_raw,
    parse_sales_tsv,
    parse_sessions_period,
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
    backfill_days = int(ctx.options.get("backfill_days", 365))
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
        with_data = sum(1 for v in days.values() if not v.get("_empty"))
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


def _audit_coverage(ctx: CollectContext) -> dict:
    """体检本地历史的完整性：哪些日期还没抓、哪些即将过期。

    苹果 DAILY 只保留 365 天，所以「还没抓且已超过 365 天」的日期是永久丢失，
    必须让它显式暴露出来，而不是安静地缺一块。
    """
    daily = ctx.state.load("sales_daily", {}).get("days", {})
    periodic = ctx.state.load("sales_periodic", {})
    yesterday = today_utc() - timedelta(days=1)
    horizon = yesterday - timedelta(days=364)  # 苹果 daily 的可取窗口下界

    recorded = set(daily)
    missing_recoverable: list[str] = []
    for offset in range(365):
        day = (yesterday - timedelta(days=offset)).isoformat()
        if day not in recorded:
            missing_recoverable.append(day)

    with_data = sorted(d for d, v in daily.items() if not v.get("_empty"))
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
        if access in have:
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
    "App Downloads",                      # 下载（首次/重新/更新）
    "App Store Discovery and Engagement", # 展示次数、产品页浏览、来源
    "App Store Installation and Deletion",# 安装与删除
    "App Sessions",                       # 会话 → DAU
    "App Crashes",                        # 崩溃
    "App Store Purchases",                # 内购 / 打赏
    "App Opt In",                         # 分享数据同意率 → opt-in 口径的换算系数
    "App Install Performance",            # 安装成功率与耗时 → 看不见的流失
    "App Store Web Preview Engagement",   # 网页版商店页 → 官网/搜索导流
    "Platform App Installs",              # 渠道拆分（App Store / TestFlight）
)
# 以 App Sessions 的 App Download Date 计算留存 Cohort。


def _wanted(report_name: str) -> bool:
    if not REPORT_ALLOWLIST:
        return True
    return any(report_name.startswith(prefix) for prefix in REPORT_ALLOWLIST)


def _fetch_period_instances(ctx: CollectContext, report: dict, slug: str,
                            index: dict) -> tuple[int, int]:
    """周/月粒度实例：Unique Devices 在周期内是真·去重（日序列跨天没法去重），
    「累积活跃设备」只能从这里来。只对 Sessions Standard 抓，别的报告用不上。
    落盘目录按粒度隔离（analytics-weekly/…）——混进日粒度目录会被当日数据重复计算。"""
    fetched = skipped = 0
    for gran in ("WEEKLY", "MONTHLY"):
        instances = paged(
            ctx,
            f"{API}/analyticsReports/{report['id']}/instances"
            f"?filter[granularity]={gran}")
        instances.sort(key=lambda i: i["attributes"].get("processingDate", ""),
                       reverse=True)
        entry = index["reports"].setdefault(
            f"{slug}__{gran.lower()}",
            {"name": f"{report['attributes'].get('name', slug)}（{gran}）", "dates": {}})
        for instance in instances[:12]:
            processing_date = instance["attributes"].get("processingDate", "?")
            if processing_date in entry["dates"]:
                skipped += 1
                continue
            segments = paged(
                ctx, f"{API}/analyticsReportInstances/{instance['id']}/segments")
            rows_total = 0
            for n, segment in enumerate(segments):
                body = http_get(segment["attributes"]["url"]).decode("utf-8", "replace")
                ctx.raw.write(f"analytics-{gran.lower()}/{slug}/{processing_date}_{n}.csv",
                              body)
                rows_total += max(0, body.count("\n") - 1)
            entry["dates"][processing_date] = {"rows": rows_total,
                                               "segments": len(segments)}
            fetched += 1
            log(f"  {slug}[{gran}] {processing_date}: {rows_total} 行")
    return fetched, skipped


def collect_analytics(ctx: CollectContext) -> RunResult:
    """报告请求 → 下载实例 → 解析成序列，一个 Run 走完。

    报告有几十种（下载、展示、来源、留存、崩溃、删除…），列结构各不相同，
    先原样落盘 + 记录每个报告的列名，再统一解析。
    """
    granularity = ctx.options.get("granularity", "DAILY")
    max_instances = int(ctx.options.get("max_instances", 30))
    name = _app_name(ctx)
    requests = _ensure_analytics_requests(ctx)
    index: dict = ctx.state.load("analytics_index", {"reports": {}})
    fetched = skipped = 0

    if not requests:
        log(f"Analytics：{name} 还没有报告请求（已自动创建，等苹果 1~2 天产出）")
    for request in requests:
        access = request["attributes"].get("accessType", "?")
        reports = paged(ctx, f"{API}/analyticsReportRequests/{request['id']}/reports")
        if not reports:
            log(f"Analytics：{name}/{access} 苹果尚未产出报告（新建后通常等 1~2 天）")
            continue
        picked = [r for r in reports if _wanted(r["attributes"].get("name", ""))]
        log(f"Analytics：{name}/{access} 可用报告 {len(reports)} 种，"
            f"其中关心的 {len(picked)} 种")

        found_any = False
        for report in picked:
            report_name = report["attributes"].get("name", report["id"])
            instances = paged(
                ctx,
                f"{API}/analyticsReports/{report['id']}/instances"
                f"?filter[granularity]={granularity}"
            )
            if not instances:
                continue
            found_any = True
            instances.sort(key=lambda i: i["attributes"].get("processingDate", ""), reverse=True)
            slug = report_name.replace(" ", "_").replace("/", "-")
            entry = index["reports"].setdefault(
                slug, {"name": report_name, "app": name, "access": access, "dates": {}}
            )

            for instance in instances[:max_instances]:
                processing_date = instance["attributes"].get("processingDate", "?")
                if processing_date in entry["dates"]:
                    skipped += 1
                    continue
                segments = paged(ctx, f"{API}/analyticsReportInstances/{instance['id']}/segments")
                rows_total = 0
                columns: list[str] = []
                for n, segment in enumerate(segments):
                    url = segment["attributes"]["url"]
                    # segment 的 url 是预签名链接，带 Authorization 反而会被拒
                    body = http_get(url).decode("utf-8", "replace")
                    ctx.raw.write(f"analytics/{slug}/{processing_date}_{n}.csv", body)
                    reader = csv.reader(io.StringIO(body), delimiter="\t")
                    header = next(reader, [])
                    columns = columns or header
                    rows_total += sum(1 for _ in reader)
                entry["dates"][processing_date] = {"rows": rows_total, "segments": len(segments)}
                entry["columns"] = columns
                fetched += 1
                log(f"  {slug} {processing_date}: {rows_total} 行")

            if report_name == "App Sessions Standard":
                pf, ps = _fetch_period_instances(ctx, report, slug, index)
                fetched += pf
                skipped += ps

        if not found_any:
            log(f"Analytics：{name}/{access} 报告已列出但苹果还没产出数据实例，"
                f"明天这个点再跑")

    index["_updated_at"] = now_iso()
    ctx.state.save("analytics_index", index)

    _parse_analytics(ctx)
    return RunResult(fetched=fetched, skipped=skipped,
                     stats={"reports": len(index["reports"])})


def _parse_analytics(ctx: CollectContext) -> None:
    """RawStore 里的 CSV → analytics_series 状态。"""
    keys = ctx.raw.list("analytics/")
    if not keys:
        log("Analytics：还没有下载到原始报告")
        return

    def read_rows(report: str):
        prefix = f"analytics/{report}/"
        # 同一数据日可能出现在多份实例里（快照重复投递），必须按日取最新，
        # 直接拼接会重复计数——见 parse.newest_rows_per_date 的注释
        files = ((key, csv.DictReader(
                    io.StringIO(ctx.raw.read(key).decode("utf-8", "replace")),
                    delimiter="\t"))
                 for key in sorted(k for k in keys if k.startswith(prefix)))
        yield from newest_rows_per_date(files)

    out = parse_analytics_raw(read_rows)
    out["_updated_at"] = now_iso()
    ctx.state.save("analytics_series", out)
    log(f"Analytics 解析：会话 {len(out['sessions_daily'])} 天 · "
        f"安装删除 {len(out['install_delete_daily'])} 天 · "
        f"展示互动 {len(out['discovery_daily'])} 天 · "
        f"下载维度 {len(out['download_type_daily'])} 天 · "
        f"cohort {len(out['cohorts'])} 个下载日 · "
        f"同意率 {len(out['opt_in_daily'])} 天")

    # 周/月粒度 → 累积（去重）活跃设备
    def read_rows_period(gran: str):
        pkeys = ctx.raw.list(f"analytics-{gran}/")
        prefix = f"analytics-{gran}/App_Sessions_Standard/"
        files = ((key, csv.DictReader(
                    io.StringIO(ctx.raw.read(key).decode("utf-8", "replace")),
                    delimiter="\t"))
                 for key in sorted(k for k in pkeys if k.startswith(prefix)))
        return newest_rows_per_date(files)

    period = {"weekly": parse_sessions_period(read_rows_period("weekly")),
              "monthly": parse_sessions_period(read_rows_period("monthly"))}
    if period["weekly"] or period["monthly"]:
        period["_updated_at"] = now_iso()
        ctx.state.save("sessions_period", period)
        log(f"Analytics 周期粒度：周 {len(period['weekly'])} 期 · "
            f"月 {len(period['monthly'])} 期")


# ── 3. 评论 / 星级 / 版本（target 级）───────────────────────────────────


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
        rel = item.get("relationships", {}).get("response", {}).get("data")
        response = responses.get(rel["id"]) if rel else None
        all_reviews[item["id"]] = {
            "app": name,
            "rating": attrs.get("rating"),
            "title": attrs.get("title"),
            "body": attrs.get("body"),
            "nickname": attrs.get("reviewerNickname"),
            "created": attrs.get("createdDate"),
            "territory": attrs.get("territory"),
            "responded": response is not None,
            "response_body": (response or {}).get("responseBody"),
            "response_date": (response or {}).get("lastModifiedDate"),
        }
    log(f"评论：{name} 共 {len(items)} 条")

    unanswered = [r for r in all_reviews.values() if not r["responded"] and (r["rating"] or 5) <= 3]
    ctx.state.save("reviews", {"_updated_at": now_iso(), "reviews": all_reviews})
    log(f"评论：其中 3 星及以下且未回复 {len(unanswered)} 条")
    return RunResult(fetched=len(set(all_reviews) - known), skipped=len(known),
                     stats={"total": len(all_reviews), "unanswered_low": len(unanswered)})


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
    """记录各版本上架时间，用于在看板上把下载曲线和发版对齐。"""
    name = _app_name(ctx)
    payload = json.loads(
        http_get(
            f"{API}/apps/{ctx.external_id}/appStoreVersions"
            f"?fields[appStoreVersions]=versionString,appStoreState,createdDate,releaseType"
            f"&limit=200",
            asc_headers(ctx),
        )
    )
    versions = [
        {"version": v["attributes"].get("versionString"),
         "state": v["attributes"].get("appStoreState"),
         "created": v["attributes"].get("createdDate")}
        for v in payload.get("data", [])
    ]
    log(f"版本：{name} {len(versions)} 个版本记录")
    ctx.state.save("versions", {"_updated_at": now_iso(), "apps": {name: versions}})
    return RunResult(fetched=len(versions), stats={"versions": len(versions)})
