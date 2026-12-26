"""Google Play 的四个采集器（全部 target 级，external_id = 包名）。

由旧 metrics/play.py 迁入。迁移原则同 apple：逻辑不动，只换配置来源与读写目标。
"""

from __future__ import annotations

import json
import re
import urllib.parse
from datetime import date, datetime, timedelta, timezone

from .._http import PermissionDenied, http_get, http_post_json, log, now_iso, today_utc
from ..types import CollectContext, RunResult
from .client import explain_denied, google_token
from .parse import parse_gcs_reports, parse_review_csvs, rows_from_csv_text


def _package(ctx: CollectContext) -> str:
    return ctx.external_id or ctx.require("PLAY_PACKAGE")


# ── 1. 商店页面公开信息（零配置）─────────────────────────────────────────


# Play 页面把评分放在 aria-label 里，中英文措辞不同，两种都试
RATING_PATTERNS = (
    r'aria-label="获评\s*([0-9.]+)\s*颗星',
    r'aria-label="Rated\s*([0-9.]+)\s*stars?',
    r'aria-label="[^"]*?([0-9]\.[0-9])[^"]*?(?:stars?|颗星)',
)
# 星级分布：'12 条 5 星评价' / '12 reviews for 5 stars'
STAR_DIST_PATTERNS = (
    r'aria-label="(\d[\d,]*)\s*条\s*(\d)\s*星评价"',
    r'aria-label="(\d[\d,]*)\s*reviews?\s*for\s*(\d)\s*stars?"',
)
INSTALL_PATTERNS = (
    r'>(\d[\d,]*\+)</div><div[^>]*>次下载',
    r'>(\d[\d,]*\+)</div><div[^>]*>Downloads',
    r'"(\d[\d,]*\+)"\s*,\s*"?(?:次下载|Downloads)',
)


def _first_match(patterns: tuple[str, ...], html: str) -> str | None:
    for pattern in patterns:
        m = re.search(pattern, html)
        if m:
            return m.group(1)
    return None


def collect_public_listing(ctx: CollectContext) -> RunResult:
    package = _package(ctx)
    out: dict[str, dict] = {}
    fetched = 0
    for locale, country in (("zh-CN", "CN"), ("en-US", "US")):
        url = (
            f"https://play.google.com/store/apps/details"
            f"?id={package}&hl={locale}&gl={country}"
        )
        try:
            html = http_get(url).decode("utf-8", "replace")
        except RuntimeError as exc:
            log(f"⚠️  Play 页面抓取失败（{locale}）：{exc}")
            continue

        # 页面结构随时会变，抓不到就留 None，不要猜一个值出来
        rating = _first_match(RATING_PATTERNS, html)
        reviews = re.search(r'(\d[\d,]*)\s*(?:reviews|条评价|則評論)', html)

        star_dist: dict[str, int] = {}
        for pattern in STAR_DIST_PATTERNS:
            for count, star in re.findall(pattern, html):
                star_dist[star] = int(count.replace(",", ""))
            if star_dist:
                break

        out[locale] = {
            "rating": float(rating) if rating else None,
            "reviews_text": reviews.group(1) if reviews else None,
            "installs_text": _first_match(INSTALL_PATTERNS, html),
            "star_distribution": star_dist or None,
            "ratings_total": sum(star_dist.values()) if star_dist else None,
            "url": url,
        }
        fetched += 1
        log(f"Play 页面（{locale}）：评分 {out[locale]['rating']} · "
            f"评价 {out[locale]['reviews_text']} · "
            f"星级分布 {star_dist or '未取到'} · 安装 {out[locale]['installs_text']}")

    store = ctx.state.load("public_listing", {"history": {}})
    store["latest"] = out
    store["history"][today_utc().isoformat()] = out
    store["_updated_at"] = now_iso()
    ctx.state.save("public_listing", store)
    return RunResult(fetched=fetched, stats={k: v.get("rating") for k, v in out.items()})


# ── 2. GCS 批量报告 ─────────────────────────────────────────────────────


def collect_gcs_reports(ctx: CollectContext) -> RunResult:
    """下载 Play 批量报告的全部维度，然后解析成序列。

    对象路径形如 stats/installs/installs_<package>_202607_country.csv，
    内容是 UTF-16 编码的 CSV（Google 的老习惯）。

    先列桶再按需下载，而不是照月份表逐个盲试：
      · **月度文件是每天追加的**。按「本地存在就跳过」的老做法，一个月的文件只会在
        第一次见到时抓一份，之后 Google 每天往里追加的数据永远看不到——07 月的文件
        07-23 抓完就停在那儿。只有比对远端的 updated 时间戳才能发现这种
        「文件还在但内容变了」。
      · 顺带把 20 维 × 18 月 = 360 次盲试 GET（绝大多数 404）压成 1 次列举。
      · 不需要写死的维度清单——Google 新增维度会被自动带进来。

    months 只用来限制回溯范围，避免把几年前的历史每天重新比对一遍。
    """
    months = int(ctx.options.get("months", 18))
    bucket = ctx.require(
        "PLAY_GCS_BUCKET",
        "Play Console →「下载报告」页面可见，形如 pubsite_prod_<数字>")
    package = _package(ctx)
    token = google_token(ctx, "https://www.googleapis.com/auth/devstorage.read_only")
    headers = {"Authorization": f"Bearer {token}"}

    # 回溯窗口下界：从本月往前数 months 个月
    today = today_utc()
    y, m = today.year, today.month
    for _ in range(months):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    oldest = f"{y:04d}{m:02d}"

    # ── 列举整个 stats/ 前缀 ──
    objects: list[dict] = []
    page = None
    while True:
        url = (f"https://storage.googleapis.com/storage/v1/b/{bucket}/o"
               f"?prefix=stats&maxResults=1000&fields=items(name,updated),nextPageToken")
        if page:
            url += f"&pageToken={urllib.parse.quote(page)}"
        try:
            body = json.loads(http_get(url, headers))
        except PermissionDenied as exc:
            raise PermissionDenied(explain_denied(exc)) from exc
        objects += body.get("items", [])
        page = body.get("nextPageToken")
        if not page:
            break

    pattern = re.compile(rf"^stats/([^/]+)/.*_{re.escape(package)}_(\d{{6}})_(.+)\.csv$")
    fetched = skipped = 0
    index: dict[str, dict[str, list]] = {}

    for obj in objects:
        match = pattern.match(obj["name"])
        if not match:
            continue
        kind, month, dim = match.groups()
        if month < oldest:
            continue
        index.setdefault(kind, {}).setdefault(dim, []).append(month)

        key = f"{kind}/{month}_{dim}.csv"
        remote = obj.get("updated", "")
        mtime = ctx.raw.mtime(key)
        if mtime is not None and remote:
            local = datetime.fromtimestamp(mtime, timezone.utc)
            if remote <= local.isoformat().replace("+00:00", "Z"):
                skipped += 1
                continue

        url = (f"https://storage.googleapis.com/storage/v1/b/{bucket}/o/"
               f"{urllib.parse.quote(obj['name'], safe='')}?alt=media")
        try:
            raw = http_get(url, headers)
        except PermissionDenied as exc:
            raise PermissionDenied(explain_denied(exc)) from exc
        except RuntimeError as exc:
            log(f"⚠️  {obj['name']} 下载失败：{str(exc)[:120]}")
            continue
        text = (raw.decode("utf-16", "replace")
                if raw[:2] in (b"\xff\xfe", b"\xfe\xff")
                else raw.decode("utf-8", "replace"))
        ctx.raw.write(key, text)
        fetched += 1

    ctx.state.save("gcs_index", {"_updated_at": now_iso(), "files": index})
    total = sum(len(v) for d in index.values() for v in d.values())
    log(f"Play 批量报告：更新 {fetched} 个，未变 {skipped} 个（桶内 {total} 个在回溯窗口内）")

    series = _parse(ctx)
    return RunResult(fetched=fetched, skipped=skipped,
                     stats={"bucket_files": total,
                            "installs_days": len(series.get("installs_daily") or []),
                            "crash_days": len(series.get("crashes_daily") or [])})


def _parse(ctx: CollectContext) -> dict:
    keys = ctx.raw.list("")

    def read_rows(kind: str, dim: str) -> list[dict]:
        prefix = f"{kind}/"
        suffix = f"_{dim}.csv"
        rows: list[dict] = []
        for key in sorted(k for k in keys if k.startswith(prefix) and k.endswith(suffix)):
            rows += rows_from_csv_text(ctx.raw.read(key).decode("utf-8", "replace"))
        return rows

    out = parse_gcs_reports(read_rows)
    ctx.state.save("series", out)
    log(f"Play 报告解析：装卸 {len(out['installs_daily'])} 天 · "
        f"评分 {len(out['ratings_daily'])} 天 · 崩溃 {len(out['crashes_daily'])} 天 · "
        f"获客 {len(out['store_traffic_daily'])} 天 · "
        f"维度 {len(out['install_dimensions'])} 类"
        f"（快照 {out.get('dimension_snapshot_date') or '—'}）")
    return out


# ── 3. 崩溃率与评论 ─────────────────────────────────────────────────────


def _vitals_freshness(metric_set: str, package: str, headers: dict) -> date | None:
    """问接口「你的数据最新到哪天」。

    Google 的 vitals 有 3 天左右的延迟，查询区间的 endTime 超过 freshness 会直接 400
    （`end_date field should be at most the current freshness ...`）。延迟天数会变，
    写死偏移量迟早再撞，所以每次都按接口给的值来。
    """
    url = f"https://playdeveloperreporting.googleapis.com/v1beta1/apps/{package}/{metric_set}"
    try:
        meta = json.loads(http_get(url, headers))
    except RuntimeError:
        return None
    for fresh in (meta.get("freshnessInfo") or {}).get("freshnesses", []):
        if fresh.get("aggregationPeriod") == "DAILY":
            t = fresh.get("latestEndTime") or {}
            if t.get("year"):
                return date(t["year"], t["month"], t["day"])
    return None


def collect_vitals(ctx: CollectContext) -> RunResult:
    """Android vitals：崩溃率 / ANR 率（日粒度）。

    数据量较小时此接口可能返回空值。崩溃次数可从批量报告获取。
    """
    package = _package(ctx)
    token = google_token(ctx, "https://www.googleapis.com/auth/playdeveloperreporting")
    headers = {"Authorization": f"Bearer {token}"}
    out: dict[str, object] = {}
    rows_total = 0
    for metric_set, metrics in (
        ("crashRateMetricSet", ["crashRate", "distinctUsers"]),
        ("anrRateMetricSet", ["anrRate", "distinctUsers"]),
    ):
        end = _vitals_freshness(metric_set, package, headers) or (today_utc() - timedelta(days=4))
        start = end - timedelta(days=60)
        url = (
            f"https://playdeveloperreporting.googleapis.com/v1beta1/"
            f"apps/{package}/{metric_set}:query"
        )
        payload = {
            "timelineSpec": {
                "aggregationPeriod": "DAILY",
                "startTime": {"year": start.year, "month": start.month, "day": start.day},
                "endTime": {"year": end.year, "month": end.month, "day": end.day},
            },
            "metrics": metrics,
        }
        try:
            out[metric_set] = http_post_json(url, payload, headers)
            rows = len((out[metric_set] or {}).get("rows") or [])
            rows_total += rows
            log(f"Play vitals：{metric_set} 已拉取 {rows} 天（数据最新到 {end}）")
        except (RuntimeError, PermissionDenied) as exc:
            log(f"⚠️  Play vitals（{metric_set}）跳过：{explain_denied(exc)}")
            break  # 同一个 API，第一个失败后面必然一样
    ctx.state.save("vitals", {"_updated_at": now_iso(), **out})
    return RunResult(fetched=rows_total, stats={"metric_sets": len(out)})


def collect_reviews(ctx: CollectContext) -> RunResult:
    """Play 评论——从 GCS 的 reviews/ 目录读月度 CSV。

    androidpublisher 的 reviews API 只返回最近 7 天有活动的评论。
    GCS 中的 reviews_<package>_<月>.csv 提供历史评论和开发者回复。
    月度文件和 stats/ 一样是每天追加的，必须比对远端 updated 时间戳。
    """
    bucket = ctx.require(
        "PLAY_GCS_BUCKET",
        "Play Console →「下载报告」页面可见，形如 pubsite_prod_<数字>")
    package = _package(ctx)
    token = google_token(ctx, "https://www.googleapis.com/auth/devstorage.read_only")
    headers = {"Authorization": f"Bearer {token}"}

    objects: list[dict] = []
    page = None
    while True:
        url = (f"https://storage.googleapis.com/storage/v1/b/{bucket}/o"
               f"?prefix=reviews/&maxResults=1000&fields=items(name,updated),nextPageToken")
        if page:
            url += f"&pageToken={urllib.parse.quote(page)}"
        try:
            body = json.loads(http_get(url, headers))
        except PermissionDenied as exc:
            raise PermissionDenied(explain_denied(exc)) from exc
        objects += body.get("items", [])
        page = body.get("nextPageToken")
        if not page:
            break

    pattern = re.compile(rf"^reviews/reviews_{re.escape(package)}_(\d{{6}})\.csv$")
    fetched = skipped = 0
    for obj in objects:
        match = pattern.match(obj["name"])
        if not match:
            continue
        month = match.group(1)
        key = f"reviews_csv/{month}.csv"
        remote = obj.get("updated", "")
        mtime = ctx.raw.mtime(key)
        if mtime is not None and remote:
            local = datetime.fromtimestamp(mtime, timezone.utc)
            if remote <= local.isoformat().replace("+00:00", "Z"):
                skipped += 1
                continue
        url = (f"https://storage.googleapis.com/storage/v1/b/{bucket}/o/"
               f"{urllib.parse.quote(obj['name'], safe='')}?alt=media")
        raw = http_get(url, headers)
        text = (raw.decode("utf-16", "replace")
                if raw[:2] in (b"\xff\xfe", b"\xfe\xff")
                else raw.decode("utf-8", "replace"))
        ctx.raw.write(key, text)
        fetched += 1

    texts = [ctx.raw.read(k).decode("utf-8", "replace")
             for k in sorted(ctx.raw.list("reviews_csv/"))]
    reviews = parse_review_csvs(texts)
    ctx.state.save("reviews", {"reviews": reviews, "_updated_at": now_iso(),
                               "_source": "gcs_csv"})
    log(f"Play 评论：更新 {fetched} 个月度文件，累计 {len(reviews)} 条")
    return RunResult(fetched=fetched, skipped=skipped,
                     stats={"total": len(reviews)})
