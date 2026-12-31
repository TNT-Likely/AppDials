"""Google Play public listings, report archives, rollout snapshots and reviews."""

from __future__ import annotations

import json
import re
import urllib.parse
import zipfile
from datetime import datetime, timezone
from io import BytesIO

from .._http import PermissionDenied, http_delete, http_get, http_post_json, log, now_iso, today_utc
from ..types import CollectContext, RunResult
from .actions import publisher_edit_lock
from .client import explain_denied, google_token
from .datasets import record_dataset
from .parse import (
    _col,
    _norm_row,
    _parse_int,
    _parse_iso_date,
    parse_gcs_reports,
    parse_play_commerce,
    parse_review_csvs,
    rows_from_csv_text,
)
from .publisher import recent_reviews
from .reporting import collect_vitals as collect_vitals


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


def _list_gcs_objects(bucket: str, prefix: str, headers: dict[str, str]) -> list[dict]:
    objects: list[dict] = []
    page = None
    encoded_bucket = urllib.parse.quote(bucket, safe="")
    encoded_prefix = urllib.parse.quote(prefix, safe="")
    while True:
        url = (
            f"https://storage.googleapis.com/storage/v1/b/{encoded_bucket}/o"
            f"?prefix={encoded_prefix}&maxResults=1000"
            f"&fields=items(name,updated,generation),nextPageToken"
        )
        if page:
            url += f"&pageToken={urllib.parse.quote(page)}"
        body = json.loads(http_get(url, headers))
        objects += body.get("items", [])
        page = body.get("nextPageToken")
        if not page:
            break
    return objects


def _is_gcs_up_to_date(ctx: CollectContext, key: str, remote_updated: str) -> bool:
    mtime = ctx.raw.mtime(key)
    if mtime is not None and remote_updated:
        local = datetime.fromtimestamp(mtime, timezone.utc)
        if remote_updated <= local.isoformat().replace("+00:00", "Z"):
            return True
    return False


def _fetch_report(ctx: CollectContext, bucket: str, obj: dict, key: str,
                  headers: dict, generations: dict) -> bool:
    generation = obj.get("generation")
    prior = generations.get(key)
    if generation and prior:
        if prior == generation and ctx.raw.exists(key):
            return False
    elif _is_gcs_up_to_date(ctx, key, obj.get("updated", "")):
        return False
    encoded_key = urllib.parse.quote(obj["name"], safe="")
    params = urllib.parse.urlencode({"alt": "media", **({"generation": generation} if generation else {})})
    url = f"https://storage.googleapis.com/storage/v1/b/{bucket}/o/{encoded_key}?{params}"
    raw = http_get(url, headers)
    if key.endswith(".zip"):
        with zipfile.ZipFile(BytesIO(raw)) as report:
            if not any(name.lower().endswith(".csv") for name in report.namelist()) or report.testzip():
                raise ValueError("Google Play report ZIP has no complete CSV entry.")
        ctx.raw.write(key, raw)
    else:
        encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        text = raw.decode(encoding)
        first = text.partition("\n")[0]
        if "," not in first or first.lstrip().startswith("<"):
            raise ValueError("Google Play report did not contain a CSV header.")
        ctx.raw.write(key, text)
    if generation:
        generations[key] = generation
    return True


def collect_gcs_reports(ctx: CollectContext) -> RunResult:
    """下载 Play 批量报告的全部维度（stats/、sales/、earnings/），然后解析成序列。

    对象路径形如 stats/installs/installs_<package>_202607_country.csv（UTF-16 CSV）、
    stats/subscriptions/subscriptions_<package>_202607_overview.csv、
    sales/salesreport_202607.zip 与 earnings/earnings_202607_<id>.zip。

    先列桶再按需下载，而不是照月份表逐个盲试：
      · **月度文件是每天追加的**。按「本地存在就跳过」的老做法，一个月的文件只会在
        第一次见到时抓一份，之后 Google 每天往里追加的数据永远看不到——07 月的文件
        07-23 抓完就停在那儿。只有比对远端的 updated 时间戳才能发现这种
        「文件还在但内容变了」。
      · 顺带把 20 维 × 18 月 = 360 次盲试 GET（绝大多数 404）压成 1 次列举。
      · 不需要写死的维度清单——Google 新增维度会被自动带进来。
      · sales/ 与 earnings/ 需要「查看财务数据（View financial data）」权限，缺权限时
        在 commerce 状态中记录 permission_denied=True，不拖垮其余批量报告。

    months 只用来限制回溯范围，避免把几年前的历史每天重新比对一遍。
    """
    months = int(ctx.options.get("months", 18))
    bucket = ctx.require(
        "PLAY_GCS_BUCKET",
        "Play Console →「下载报告」页面可见，形如 pubsite_prod_<数字>")
    package = _package(ctx)
    token = google_token(ctx, "https://www.googleapis.com/auth/devstorage.read_only")
    headers = {"Authorization": f"Bearer {token}"}
    encoded_bucket = urllib.parse.quote(bucket, safe="")

    # 回溯窗口下界：从本月往前数 months 个月
    today = today_utc()
    y, m = today.year, today.month
    for _ in range(months):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    oldest = f"{y:04d}{m:02d}"

    # ── 1) 列举并下载整个 stats/ 前缀（含 stats/subscriptions/） ──
    try:
        objects = _list_gcs_objects(bucket, "stats", headers)
    except PermissionDenied as exc:
        raise PermissionDenied(explain_denied(exc)) from exc

    pattern = re.compile(rf"^stats/([^/]+)/.*_{re.escape(package)}_(\d{{6}})_(.+)\.csv$")
    fetched = skipped = 0
    index: dict[str, dict[str, list]] = {}
    generations = dict(ctx.state.load("gcs_object_versions", {}) or {})
    failed_files = 0

    for obj in objects:
        match = pattern.match(obj["name"])
        if not match:
            continue
        kind, month, dim = match.groups()
        if month < oldest:
            continue
        index.setdefault(kind, {}).setdefault(dim, []).append(month)

        key = f"{kind}/{month}_{dim}.csv"
        try:
            downloaded = _fetch_report(ctx, encoded_bucket, obj, key, headers, generations)
        except (RuntimeError, ValueError, OSError, zipfile.BadZipFile):
            failed_files += 1
            log(f"⚠️  Play 批量报告未更新：{obj['name']}")
            continue
        fetched += downloaded
        skipped += not downloaded

    # This acquisition report ended in 2021. Backfill official archived dimensions in bounded batches.
    try:
        prefix = f"acquisition/buyers_7d/buyers_7d_{package}_"
        history_pattern = re.compile(rf"^{re.escape(prefix)}(\d{{6}})_(.+)\.csv$")
        historical = _list_gcs_objects(bucket, prefix, headers)
        bought_files = 0
        for obj in sorted(historical, key=lambda row: row["name"], reverse=True):
            match = history_pattern.fullmatch(obj["name"])
            if not match:
                continue
            month, dim = match.groups()
            try:
                downloaded = _fetch_report(ctx, encoded_bucket, obj, f"historical_buyers/{month}_{dim}.csv", headers, generations)
            except (RuntimeError, ValueError, OSError):
                failed_files += 1
                continue
            fetched += downloaded
            bought_files += downloaded
            if bought_files >= 20:
                break
    except RuntimeError:
        failed_files += 1

    # ── 2) 列举并下载财务报告：sales/ 与 earnings/ ──
    commerce_denied = False
    sales_pattern = re.compile(r"^sales/salesreport_(\d{6})\.zip$")
    earnings_pattern = re.compile(r"^earnings/earnings_(\d{6})_(.*\.zip)$")

    for prefix, fin_pattern, fin_kind in (
        ("sales/", sales_pattern, "sales"),
        ("earnings/", earnings_pattern, "earnings"),
    ):
        try:
            fin_objects = _list_gcs_objects(bucket, prefix, headers)
        except PermissionDenied:
            if not commerce_denied:
                log("⚠️  Play 财务报告（sales/earnings）权限不足：请在 Play Console →「用户和权限」"
                    "授予「查看财务数据（View financial data）」权限；其余批量报告已正常采集")
            commerce_denied = True
            continue
        except RuntimeError as exc:
            failed_files += 1
            log(f"⚠️  Play {prefix} 列举失败：{str(exc)[:120]}")
            continue

        for obj in fin_objects:
            match = fin_pattern.match(obj["name"])
            if not match:
                continue
            month = match.group(1)
            if month < oldest:
                continue
            if fin_kind == "sales":
                key = f"sales/{month}.zip"
                index.setdefault("sales", {}).setdefault("salesreport", []).append(month)
            else:
                filename = match.group(2).replace("/", "_")
                key = f"earnings/{month}_{filename}"
                index.setdefault("earnings", {}).setdefault("earnings", []).append(month)

            try:
                downloaded = _fetch_report(ctx, encoded_bucket, obj, key, headers, generations)
            except PermissionDenied:
                if not commerce_denied:
                    log("⚠️  Play 财务报告（sales/earnings）下载权限不足：请在 Play Console →「用户和权限」"
                        "授予「查看财务数据（View financial data）」权限；其余批量报告已正常采集")
                commerce_denied = True
                break
            except (RuntimeError, ValueError, OSError, zipfile.BadZipFile):
                failed_files += 1
                log(f"⚠️  Play 财务报告未更新：{obj['name']}")
                continue
            fetched += downloaded
            skipped += not downloaded

    ctx.state.save("gcs_object_versions", generations)
    ctx.state.save("gcs_index", {"_updated_at": now_iso(), "files": index})
    total = sum(len(v) for d in index.values() for v in d.values())
    log(f"Play 批量报告：更新 {fetched} 个，未变 {skipped} 个（桶内 {total} 个在回溯窗口内）")

    series = _parse(ctx)
    commerce = _parse_commerce(ctx, package, permission_denied=commerce_denied)
    _save_extended_gcs(ctx, commerce)
    return RunResult(
        fetched=fetched,
        skipped=skipped,
        stats={
            "bucket_files": total,
            "installs_days": len(series.get("installs_daily") or []),
            "crash_days": len(series.get("crashes_daily") or []),
            "commerce_days": len(commerce.get("daily") or []),
            "subscriptions_days": len(commerce.get("subscriptions_daily") or []),
            "commerce_permission_denied": commerce_denied,
        },
        partial_error=f"{failed_files} Play report file(s) or listings could not be refreshed." if failed_files else None,
    )


def _source_dimensions(ctx: CollectContext) -> list[dict]:
    output = []
    for path in sorted(ctx.raw.list("store_performance/")):
        if not path.endswith(("_country.csv", "_traffic_source.csv")):
            continue
        dim = "country" if path.endswith("_country.csv") else "traffic_source"
        for row in rows_from_csv_text(ctx.raw.read(path).decode("utf-8")):
            norm = _norm_row(row)
            day = _parse_iso_date(_col(norm, "Date"))
            if not day:
                continue
            clicks = _col(norm, "Store listing acquisition clicks", "Acquisition clicks")
            output.append({
                "date": day, "dimension": dim, "country": _col(norm, "Country"),
                "source": _col(norm, "Traffic source"), "term": _col(norm, "Search term"),
                "utm_source": _col(norm, "UTM source"), "utm_campaign": _col(norm, "UTM campaign"),
                "visitors": _parse_int(_col(norm, "Store listing visitors")),
                "acquisitions": _parse_int(_col(norm, "Store listing acquisitions")),
                "acquisition_clicks": _parse_int(clicks) if clicks else None,
            })
    return sorted(output, key=lambda row: row["date"])[-10_000:]


def _historical_buyers(ctx: CollectContext) -> list[dict]:
    output = []
    for path in sorted(ctx.raw.list("historical_buyers/")):
        for row in rows_from_csv_text(ctx.raw.read(path).decode("utf-8")):
            norm = _norm_row(row)
            day = _parse_iso_date(_col(norm, "Date"))
            if not day:
                continue
            output.append({
                "date": day, "dimension": path.rsplit("/", 1)[-1][7:-4],
                "channel": _col(norm, "Acquisition Channel"), "country": _col(norm, "Country"),
                "term": _col(norm, "Keyword"), "utm": _col(norm, "UTM source/campaign"),
                "buyers": _parse_int(_col(norm, "Buyers")),
                "repeat_buyers": _parse_int(_col(norm, "Repeat Buyers")),
            })
    return output


def _save_extended_gcs(ctx: CollectContext, commerce: dict) -> None:
    observed = now_iso()
    prior = ctx.state.load("gcs_extended", {}) or {}
    datasets = dict(prior.get("datasets") or {})
    readers = {
        "play_subscriptions_plans": (
            lambda: commerce["subscriptions_plans_daily"], "Daily subscription counts by SKU, base plan and offer.",
        ),
        "play_subscriptions_plans_country": (
            lambda: commerce["subscriptions_plans_by_country"], "Most recent 30 days in the regional subscription reports.",
        ),
        "play_historic_buyers": (
            lambda: _historical_buyers(ctx), "Historical acquisition report, discontinued in August 2021.",
        ),
        "play_store_acquisition_dimensions": (
            lambda: _source_dimensions(ctx), "Latest 10,000 dimension rows. Country and source cover overlapping visits.",
        ),
        "play_financial_transactions": (
            lambda: commerce["earnings_by_transaction_type"], "Settlement month and merchant currency from earnings reports.",
        ),
    }
    for name, (read, detail) in readers.items():
        if name == "play_financial_transactions" and commerce["permission_denied"]:
            value = dict(datasets.get(name) or {})
            value.update(state="denied", detail="View financial data permission is required.", observed_at=observed)
            datasets[name] = value
            continue
        record_dataset(datasets, name, read, observed, detail=detail, retain_empty=True)
    ctx.state.save("gcs_extended", {"datasets": datasets, "_updated_at": observed})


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


def _parse_commerce(ctx: CollectContext, package: str, *, permission_denied: bool) -> dict:
    keys = ctx.raw.list("")

    def read_sales_csvs() -> list[tuple[str, bytes]]:
        return [
            (k, ctx.raw.read(k))
            for k in sorted(k for k in keys if k.startswith("sales/") and k.endswith(".zip"))
        ]

    def read_earnings_csvs() -> list[tuple[str, bytes]]:
        return [
            (k, ctx.raw.read(k))
            for k in sorted(k for k in keys if k.startswith("earnings/") and k.endswith(".zip"))
        ]

    def read_sub_rows() -> list[dict]:
        rows: list[dict] = []
        for k in sorted(k for k in keys if k.startswith("subscriptions/") and k.endswith("_overview.csv")):
            rows += rows_from_csv_text(ctx.raw.read(k).decode("utf-8", "replace"))
        return rows

    def read_buyers_rows() -> list[dict]:
        rows: list[dict] = []
        for k in sorted(k for k in keys if k.startswith("buyers_7d/") and k.endswith("_overview.csv")):
            rows += rows_from_csv_text(ctx.raw.read(k).decode("utf-8", "replace"))
        return rows

    def read_sub_country_rows() -> list[dict]:
        rows: list[dict] = []
        for k in sorted(k for k in keys if k.startswith("subscriptions/") and k.endswith("_country.csv")):
            rows += rows_from_csv_text(ctx.raw.read(k).decode("utf-8", "replace"))
        return rows

    out = parse_play_commerce(
        read_sales_csvs,
        read_earnings_csvs,
        read_sub_rows,
        package,
        permission_denied=permission_denied,
        read_buyers_rows=read_buyers_rows,
        read_sub_country_rows=read_sub_country_rows,
    )
    ctx.state.save("commerce", out)
    note = "（财务目录无权限）" if permission_denied else ""
    log(
        f"Play 收入解析：{len(out['daily'])} 天订单 · {len(out['products'])} 个商品 · "
        f"{len(out['earnings_monthly'])} 条月度结算 · "
        f"{len(out['subscriptions_daily'])} 天订阅 · "
        f"{len(out['buyers_daily'])} 天买家 · "
        f"{len(out['subscriptions_by_country'])} 国订阅{note}"
    )
    return out


# ── 4. 发布轨道与灰度放量 ───────────────────────────────────────────────


def _normalize_track_release(rel: dict) -> dict:
    frac_raw = rel.get("userFraction")
    user_fraction: float | None = None
    if frac_raw is not None:
        try:
            user_fraction = float(frac_raw)
        except (TypeError, ValueError):
            user_fraction = None
    return {
        "name": str(rel.get("name") or ""),
        "version_codes": [
            str(vc) for vc in (rel.get("versionCodes") or [])
            if vc is not None and str(vc) != ""
        ],
        "status": str(rel.get("status") or ""),
        "user_fraction": user_fraction,
    }


def collect_tracks(ctx: CollectContext) -> RunResult:
    """查询 Google Play 各发布轨道（production/beta/alpha/internal）与分阶段灰度比例。

    通过 Android Publisher API 建只读临时 edit 拉取 tracks 后立即删除该 edit。
    缺少 API 权限（HTTP 403）时保存 permission_denied=True，不拖垮整应用采集。
    """
    package = _package(ctx)
    encoded_pkg = urllib.parse.quote(package, safe="")
    token = google_token(ctx, "https://www.googleapis.com/auth/androidpublisher")
    headers = {"Authorization": f"Bearer {token}"}
    edits_url = (
        f"https://androidpublisher.googleapis.com/androidpublisher/v3/"
        f"applications/{encoded_pkg}/edits"
    )

    with publisher_edit_lock(package):
        try:
            edit = http_post_json(edits_url, {}, headers)
            edit_id = (edit or {}).get("id")
            if not edit_id:
                raise RuntimeError("Android Publisher API 未返回 edit id")
            edit_url = f"{edits_url}/{urllib.parse.quote(str(edit_id), safe='')}"
            try:
                tracks_body = json.loads(http_get(f"{edit_url}/tracks", headers))
            finally:
                try:
                    http_delete(edit_url, headers)
                except Exception:  # noqa: BLE001 — 清理临时 edit 失败不影响主结果
                    pass
        except PermissionDenied as exc:
            log(
                "⚠️  Play 发布轨道权限不足：请在 GCP 启用 Google Play Android Developer API，"
                "并在 Play Console →「用户和权限」为该 service account 授予查看/管理发布权限"
                f"（{explain_denied(exc)}）"
            )
            ctx.state.save("tracks", {
                "tracks": [],
                "permission_denied": True,
                "_updated_at": now_iso(),
            })
            return RunResult(fetched=0, stats={"tracks": 0, "permission_denied": True})

        normalized: list[dict] = []
        for item in (tracks_body or {}).get("tracks") or []:
            if not isinstance(item, dict):
                continue
            track_name = str(item.get("track") or "").strip()
            if not track_name:
                continue
            releases = [
                _normalize_track_release(rel)
                for rel in (item.get("releases") or [])
                if isinstance(rel, dict)
            ]
            normalized.append({
                "track": track_name,
                "releases": releases,
            })

        ctx.state.save("tracks", {
            "tracks": normalized,
            "permission_denied": False,
            "_updated_at": now_iso(),
        })
        releases_count = sum(len(t["releases"]) for t in normalized)
        log(f"Play 发布轨道：共 {len(normalized)} 个轨道 · {releases_count} 个版本记录")
        return RunResult(
            fetched=len(normalized),
            stats={
                "tracks": len(normalized),
                "releases": releases_count,
                "permission_denied": False,
            },
        )


def _collect_review_csvs(ctx: CollectContext, package: str) -> tuple[dict, int, int]:
    """Play 评论——从 GCS 的 reviews/ 目录读月度 CSV。

    androidpublisher 的 reviews API 只返回最近 7 天有活动的评论。
    GCS 中的 reviews_<package>_<月>.csv 提供历史评论和开发者回复。
    月度文件和 stats/ 一样是每天追加的，必须比对远端 updated 时间戳。
    """
    bucket = ctx.require(
        "PLAY_GCS_BUCKET",
        "Play Console →「下载报告」页面可见，形如 pubsite_prod_<数字>")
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
    return parse_review_csvs(texts), fetched, skipped


def _review_second(value) -> int | None:
    try:
        if isinstance(value, int) or (isinstance(value, str) and value.isdecimal()):
            return int(value) // 1000
        timestamp = datetime.fromisoformat(value)
        return int(timestamp.timestamp()) if timestamp.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def _review_signatures(key: str, row: dict) -> set[tuple]:
    comment = " ".join(str(row.get("text") or "").split())
    if not comment or not row.get("rating"):
        return set()
    dates = [row.get("submitted"), row.get("updated"), row.get("_updated_ms")]
    if key.isdecimal():
        dates.append(key)
    return {(second, row["rating"], comment) for value in dates
            if (second := _review_second(value)) is not None}


def _merge_reviews(previous: dict, csv_rows: dict, api_rows: dict) -> dict:
    out = {key: dict(row) for key, row in previous.items()}
    for from_api, records in ((False, csv_rows), (True, api_rows)):
        ids = {reported: key for key, row in out.items()
               for reported in (row.get("api_id"), row.get("_reported_review_id")) if reported}
        by_signature: dict[tuple, set[str]] = {}
        for key, row in out.items():
            for signature in _review_signatures(key, row):
                by_signature.setdefault(signature, set()).add(key)
        for key, row in records.items():
            identity = row.get("api_id") or row.get("_reported_review_id")
            match = key if key in out else ids.get(identity)
            if match is None:
                candidates = set().union(*(by_signature.get(sig, set()) for sig in _review_signatures(key, row)))
                # Match only an unambiguous, exact-second cross-source observation.
                candidates = {candidate for candidate in candidates
                              if bool(out[candidate].get("api_id")) != from_api}
                if len(candidates) == 1:
                    match = candidates.pop()
            match = match or key
            before = out.get(match, {})
            old_time = _review_second(before.get("updated")) or _review_second(before.get("_updated_ms")) or 0
            new_time = _review_second(row.get("updated")) or _review_second(row.get("_updated_ms")) or 0
            combined = {**before, **row} if new_time >= old_time else {**row, **before}
            if before.get("submitted") and (not row.get("submitted") or before["submitted"] < row["submitted"]):
                combined["submitted"] = before["submitted"]
            if (_review_second(before.get("reply_updated")) or 0) > (_review_second(row.get("reply_updated")) or 0):
                combined.update(responded=before["responded"], reply_text=before["reply_text"],
                                reply_updated=before["reply_updated"])
            out[match] = combined
    return out


def collect_reviews(ctx: CollectContext) -> RunResult:
    """Preserve GCS review archive and merge recent official API comments when accessible."""
    package = _package(ctx)
    existing = ctx.state.load("reviews", {}) or {}
    archive: dict = {}
    recent: dict = {}
    errors: list[str] = []
    fetched = skipped = 0
    try:
        archive, fetched, skipped = _collect_review_csvs(ctx, package)
    except (RuntimeError, ValueError, OSError):
        errors.append("GCS review archive could not be refreshed.")
    try:
        recent = recent_reviews(ctx, package)
    except (RuntimeError, ValueError, OSError):
        errors.append("Play Reviews API could not be refreshed.")
    if len(errors) == 2:
        return RunResult(partial_error=" ".join(errors))
    reviews = _merge_reviews(existing.get("reviews") or {}, archive, recent)
    ctx.state.save("reviews", {"reviews": reviews, "_updated_at": now_iso(),
                               "_source": "gcs_csv_and_reviews_api", "_source_errors": errors})
    return RunResult(fetched=fetched + len(recent), skipped=skipped,
                     stats={"total": len(reviews), "recent_api_reviews": len(recent)},
                     partial_error=" ".join(errors) or None)
