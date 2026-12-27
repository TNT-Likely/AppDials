"""把各源状态聚合成看板载荷。

由旧 build_dashboard.py 迁入，按应用构建并支持历史重放。
  · 文件读取（read_json(PATH)）→ StateReader（series 表）
  · APP_KEY / APP_ID / MAIN_REPO 模块常量 → 从 App/Target 行解析（reader 提供）
  · today_utc() → 可注入的 as_of（verify-migration 要按旧 data.json 的生成日重放，
    否则 freshness 的 lag_days、直装序列的 days_live 每天都在变，永远对不齐）

数据来源优先级：API 拉回的真实数据 > 人工读取的基线。基线里 estimated
的点会被标出来，看板上用虚线画，不会假装是精确值。
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta, timezone

from appdials_providers.apple.parse import sales_entry_metrics

from .reader import StateReader
from .insights import LAGS, is_release_candidate, retrospect, review_items, summary

logger = logging.getLogger("appdials.dashboard")


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# 销售报告给的是 ISO 国家码，看板上要显示中文。没收录的直接显示原码，不猜。
COUNTRY_NAMES = {
    "CN": "中国大陆", "US": "美国", "HK": "香港", "TW": "台湾", "MO": "澳门",
    "JP": "日本", "KR": "韩国", "SG": "新加坡", "MY": "马来西亚", "TH": "泰国",
    "VN": "越南", "PH": "菲律宾", "ID": "印尼", "IN": "印度", "PK": "巴基斯坦",
    "AU": "澳大利亚", "NZ": "新西兰", "GB": "英国", "IE": "爱尔兰", "DE": "德国",
    "FR": "法国", "IT": "意大利", "ES": "西班牙", "PT": "葡萄牙", "NL": "荷兰",
    "BE": "比利时", "CH": "瑞士", "AT": "奥地利", "SE": "瑞典", "NO": "挪威",
    "DK": "丹麦", "FI": "芬兰", "PL": "波兰", "CZ": "捷克", "HU": "匈牙利",
    "RO": "罗马尼亚", "BG": "保加利亚", "GR": "希腊", "TR": "土耳其", "RU": "俄罗斯",
    "UA": "乌克兰", "BY": "白俄罗斯", "KZ": "哈萨克斯坦", "UZ": "乌兹别克斯坦",
    "CA": "加拿大", "MX": "墨西哥", "BR": "巴西", "AR": "阿根廷", "CL": "智利",
    "CO": "哥伦比亚", "PE": "秘鲁", "AE": "阿联酋", "SA": "沙特", "IL": "以色列",
    "EG": "埃及", "ZA": "南非", "NG": "尼日利亚", "KE": "肯尼亚", "MA": "摩洛哥",
}


def _country_name(code: str) -> str:
    return COUNTRY_NAMES.get(code.upper(), code)


def _daily_downloads(S: StateReader, app_apple_id: str) -> list[dict]:
    """从销售报告拼出每日下载序列。"""
    if not app_apple_id:
        return []
    days = S.conn("apple", "sales_daily", {}).get("days", {})
    out = []
    for day in sorted(days):
        entry = days[day]
        if entry.get("_empty"):
            continue
        # 同一账号的整份日报已到、该应用无记录，才可按零事件计。
        # 首次出现之前和 _empty 重试中的日期均保留为未知。
        app = entry.get(app_apple_id)
        if app is None and out and entry:
            app = {}
        if isinstance(app, dict):
            metrics = sales_entry_metrics(app)
            out.append({"date": day, "value": metrics.get("units", 0),
                        "updates": metrics.get("updates", 0),
                        "redownloads": metrics.get("redownloads") if app else 0,
                        "unknown_units": metrics.get("unknown_units"),
                        "unknown_by_type": metrics.get("unknown_by_type"),
                        "by_country": metrics.get("by_country")})
    return out


def _monthly_downloads(S: StateReader, app_apple_id: str, baseline: dict,
                       daily: list[dict]) -> list[dict]:
    """月度序列，三级回落。

    1. 日报告聚合 —— 最精确，且苹果保留 365 天，覆盖面通常最好
    2. 月报告 —— 补日报告够不着的更早月份（月报告保留 12 个月）
    3. 人工基线 —— 前两者都没有时才用，会标成 estimated 在图上画空心点
    """
    merged: dict[str, dict] = {}

    for month, item in (baseline.get("monthly_first_time_downloads") or {}).items():
        if month.startswith("_"):
            continue
        merged[month] = {"month": month, "value": item.get("value"),
                         "estimated": bool(item.get("estimated")), "source": "baseline"}

    monthly = S.conn("apple", "sales_periodic", {}).get("monthly", {})
    for month, entry in monthly.items():
        if entry.get("_empty"):
            continue
        app = entry.get(app_apple_id)
        if isinstance(app, dict):
            merged[month] = {"month": month, "value": sales_entry_metrics(app).get("units", 0),
                             "estimated": False, "source": "月报告"}

    # 报告尚在重试的日期仍未知，不能把半个月的 subtotal 当整月下载。
    requested: dict[str, set] = {}
    for row in daily:
        day = row["date"]
        requested.setdefault(day[:7], set()).add(day)

    by_month: dict[str, int] = {}
    for row in daily:
        by_month[row["date"][:7]] = by_month.get(row["date"][:7], 0) + row["value"]

    for month, covered in requested.items():
        year, mon = (int(x) for x in month.split("-"))
        days_in_month = (date(year + (mon == 12), mon % 12 + 1, 1) - date(year, mon, 1)).days
        if len(covered) < days_in_month:
            continue  # 当月还没过完，或者日数据有缺口
        merged[month] = {"month": month, "value": by_month.get(month, 0),
                         "estimated": False, "source": "日报告"}

    # 砍掉上架前那几个全零的月份，曲线从真正有量的那个月开始
    ordered = [merged[m] for m in sorted(merged)]
    first_real = next((i for i, m in enumerate(ordered) if (m["value"] or 0) > 0), 0)
    return ordered[first_real:]


def _weekly(daily: list[dict]) -> list[dict]:
    """按自然周（周一起）聚合，并算环比。

    周粒度是这类看板最有用的刻度：日数据噪音大（周末效应明显），月数据要等一个月才知道好坏。
    只输出完整的周——半周的数据画在趋势线上会造成"暴跌"的错觉。
    """
    buckets: dict[str, dict] = {}
    for row in daily:
        day = date.fromisoformat(row["date"])
        monday = day - timedelta(days=day.weekday())
        key = monday.isoformat()
        b = buckets.setdefault(key, {"week_start": key, "value": 0, "updates": 0, "days": 0})
        b["value"] += row["value"]
        b["updates"] += row["updates"]
        b["days"] += 1

    out = []
    for key in sorted(buckets):
        b = buckets[key]
        if b["days"] < 7:
            continue  # 首尾不完整的周不要
        out.append({"week_start": key, "value": b["value"], "updates": b["updates"]})

    for i, w in enumerate(out):
        consecutive = i and (date.fromisoformat(w["week_start"]) -
                             date.fromisoformat(out[i - 1]["week_start"])).days == 7
        prev = out[i - 1]["value"] if consecutive else None
        w["wow_pct"] = round((w["value"] - prev) / prev * 100, 1) if prev else None
    return out


def _moving_average(daily: list[dict], window: int = 7) -> list[dict]:
    """7 日移动平均。日线的周末效应能把趋势完全盖住，平滑之后才看得出方向。"""
    out = []
    for i, row in enumerate(daily):
        if i + 1 < window:
            continue
        chunk = daily[i + 1 - window : i + 1]
        elapsed = date.fromisoformat(row["date"]) - date.fromisoformat(chunk[0]["date"])
        value = round(sum(c["value"] for c in chunk) / window, 1) if elapsed.days == window - 1 else None
        out.append({"date": row["date"], "value": value})
    return out


def _last_calendar_days(rows: list[dict], count: int) -> list[dict]:
    if not rows:
        return []
    end = date.fromisoformat(rows[-1]["date"])
    start = (end - timedelta(days=count - 1)).isoformat()
    return [row for row in rows[-count:] if row["date"] >= start]


def _period_compare(daily: list[dict]) -> list[dict]:
    """近 7 / 28 天与上一个同长度区间的对比。

    用 7 和 28 而不是"本周""本月"，是为了两个区间等长——跟"上个月"比会被月份天数
    和当月未过完搞乱。
    """
    rows = []
    for label, n in (("近 7 天", 7), ("近 28 天", 28)):
        if len(daily) < n * 2 or (
            date.fromisoformat(daily[-1]["date"]) - date.fromisoformat(daily[-n * 2]["date"])
        ).days != n * 2 - 1:
            continue
        cur = sum(d["value"] for d in daily[-n:])
        prev = sum(d["value"] for d in daily[-n * 2 : -n])
        rows.append({
            "period": label,
            "current": cur,
            "previous": prev,
            "delta_pct": round((cur - prev) / prev * 100, 1) if prev else None,
            "daily_avg": round(cur / n, 1),
        })
    return rows


def _release_impact(retrospective: list[dict]) -> list[dict]:
    out = []
    for row in retrospective:
        before, after = row["before"]["count"], row["after"]["count"]
        if row["source"] != "ios" or before is None or after is None:
            continue
        out.append({
            "version": row["version"],
            "date": row["date"],
            "before": before,
            "after": after,
            "delta_pct": round((after - before) / before * 100, 1) if before else None,
            "overlapped": bool(row["overlaps"]),
        })
    return out


def _optin_rate_90d(analytics: dict, today: date) -> float | None:
    """近 90 天的官方分享数据同意率（App Opt In 报告实算）。

    这是把 opt-in 口径换算回全量的唯一官方系数——在它出现之前，
    看板各处只能写"苹果不公开抽样比例"，现在那些话术都该退役了。"""
    rows = analytics.get("opt_in_daily") or []
    lo = (today - timedelta(days=89)).isoformat()
    hi = today.isoformat()
    d = sum(r.get("downloading") or 0 for r in rows if lo <= (r.get("date") or "") <= hi)
    o = sum(r.get("opting_in") or 0 for r in rows if lo <= (r.get("date") or "") <= hi)
    return round(o / d, 3) if d else None


def _purchase_total(rows: list[dict], field: str) -> int | float | None:
    """An empty finalized report contributes zero. An absent amount stays unknown."""
    total = 0
    for row in rows:
        value = row.get(field)
        if value is None:
            return None
        total += value
    return round(total, 2)


def _kpis(main_repo: str, baseline: dict, daily: list[dict], repos: dict,
          ratings: dict, play: dict, pb: dict, analytics: dict, psd: list) -> list[dict]:
    window = baseline.get("window_90d", {})
    lifetime = baseline.get("lifetime", {})

    recent_sales = _last_calendar_days(daily, 60)
    last30_rows = _last_calendar_days(recent_sales, 30)
    last30 = sum(d["value"] for d in last30_rows) if last30_rows else None
    prev30 = sum(d["value"] for d in recent_sales[:30]) if len(recent_sales) == 60 else None
    delta30 = round((last30 - prev30) / prev30 * 100, 1) if prev30 else None
    sales_note = f"销售报告 · 覆盖 {len(last30_rows)}/30 天"

    listing = (play or {}).get("en-US") or (play or {}).get("zh-CN") or {}

    # 只取主仓，不要把生态各仓的 star 加总——加总出来的数字没人看得懂
    main_repo_info = repos.get(main_repo) or {}
    stars = main_repo_info.get("stars")
    release_dl = main_repo_info.get("release_downloads_total")
    lifetime_ios = lifetime.get("first_time_downloads")
    release_note = "APK / 直装渠道累计"
    if release_dl and lifetime_ios:
        release_note = f"APK / 直装累计 · 约为 iOS 下载的 {release_dl / lifetime_ios:.1f} 倍"

    # 主指标带 sparkline——看板每天看一次，"往哪走"比"是多少"更要紧
    spark_daily = [d["value"] for d in last30_rows]
    spark_updates = [d["updates"] for d in last30_rows]

    # 累计量的 sparkline 画累计曲线本身（按周抽样，免得点太密）
    cumulative_spark: list[int] = []
    running = 0
    for i, row in enumerate(daily):
        running += row["value"]
        if i % 7 == 0 or i == len(daily) - 1:
            cumulative_spark.append(running)

    fallback = baseline.get("ratings", {}).get("ios_all_territories", {})
    rating_avg = ratings.get("weighted_avg") or fallback.get("avg")
    rating_count = ratings.get("total_count") or fallback.get("count")

    # 展示/浏览优先用 Analytics 实测序列——总览和获客页必须是同一个数，
    # 否则同一个指标在两页显示不同值，看板就不可信了
    disc = analytics.get("discovery_daily") or []
    disc90: dict = {}
    if len(disc) >= 90:
        cur, prev = disc[-90:], disc[-180:-90]
        imp = sum(x.get("impressions", 0) for x in cur)
        pv = sum(x.get("page_views", 0) for x in cur)
        disc90 = {
            "impressions": imp,
            "page_views": pv,
            "spark_impressions": [x.get("impressions", 0) for x in disc[-30:]],
        }
        if len(prev) == 90:
            pi = sum(x.get("impressions", 0) for x in prev)
            pp = sum(x.get("page_views", 0) for x in prev)
            if pi:
                disc90["impressions_delta"] = round((imp - pi) / pi * 100, 1)
            if pp:
                disc90["page_views_delta"] = round((pv - pp) / pp * 100, 1)

    # 会话与卸载：Analytics 的 ONGOING 报告从创建日起累积，一开始只有几天
    sessions = analytics.get("sessions_daily") or []
    sess: dict = {}
    if sessions:
        last7 = _last_calendar_days(sessions, 7)
        total = sum(s.get("sessions", 0) for s in last7)
        dur = sum(s.get("duration", 0) for s in last7)
        sess = {
            "sessions": total,
            "spark": [s.get("sessions", 0) for s in sessions[-30:]],
            # Total Session Duration 的单位是秒（当初标成"分钟"差了 60 倍）
            "note": f"{len(last7)} 天实测 · 场均 {dur / total:.0f} 秒" if total else "",
        }
    ide = analytics.get("install_delete_daily") or []
    churn: dict = {}
    if ide:
        last7 = _last_calendar_days(ide, 7)
        dele = sum(x.get("delete", 0) for x in last7)
        inst = sum(x.get("install", 0) for x in last7)
        churn = {"delete": dele,
                 "note": f"同期安装 {inst:,} · 净增 {inst - dele:,}"}

    lifetime_value = lifetime.get("first_time_downloads")
    lifetime_note = f"人工基线 · {baseline.get('_collected_at', '')}"
    if daily:
        lifetime_value = sum(d["value"] for d in daily)
        lifetime_note = f"自 {daily[0]['date']} 起 · 已覆盖 {len(daily)} 天"

    income90: dict = {}
    pu = analytics.get("purchases_daily") or []
    purchase_dates = {r["date"] for r in pu}
    delivered = set(analytics.get("purchases_complete_days", purchase_dates))
    if purchase_dates or delivered:
        hi = max(purchase_dates | delivered)
        lo = (date.fromisoformat(hi) - timedelta(days=89)).isoformat()
        recent = [r for r in pu if lo <= r["date"] <= hi]
        income90 = {"proceeds": _purchase_total(recent, "proceeds_usd"),
                    "count": _purchase_total(recent, "purchases"), "date": hi,
                    "coverage": sum(lo <= d <= hi for d in delivered)}

    # 转化率：近 90 天首次下载 ÷ 展示，前 90 天做环比
    cvr90: dict = {}
    if disc90 and daily:
        dl_by_date = {d["date"]: d["value"] for d in daily}
        disc_dates = [x["date"] for x in disc[-90:]]
        dl_cur = sum(dl_by_date.get(d, 0) for d in disc_dates)
        if disc90.get("impressions") and all(d in dl_by_date for d in disc_dates):
            cvr90["pct"] = round(dl_cur / disc90["impressions"] * 100, 1)
        prev = disc[-180:-90]
        if len(prev) == 90:
            pi = sum(x.get("impressions", 0) for x in prev)
            dl_prev = sum(dl_by_date.get(x["date"], 0) for x in prev)
            if pi and dl_prev and cvr90.get("pct") and all(x["date"] in dl_by_date for x in prev):
                prev_pct = dl_prev / pi * 100
                cvr90["delta"] = round((cvr90["pct"] - prev_pct) / prev_pct * 100, 1)

    tiles = [
        {"label": "近 30 天下载", "platform": "iOS", "value": last30, "delta": delta30, "primary": True,
         "spark": spark_daily,
         "note": sales_note,
         "source": "api" if last30 is not None else "pending"},
        {"label": "累计首次下载", "platform": "iOS", "value": lifetime_value, "primary": True,
         "spark": cumulative_spark, "note": lifetime_note,
         "source": "api" if daily else "baseline"},
        {"label": "近 30 天更新次数", "platform": "iOS", "value": sum(spark_updates) if spark_updates else None, "primary": True,
         "spark": spark_updates, "note": sales_note,
         "source": "api" if spark_updates else "pending"},
        {"label": "近 90 天展示次数", "platform": "iOS",
         "value": disc90.get("impressions", window.get("impressions")),
         "delta": disc90.get("impressions_delta", window.get("impressions_change_pct")),
         "spark": disc90.get("spark_impressions"),
         "primary": bool(disc90),
         "note": "App Store 曝光 · Analytics 实测" if disc90 else "App Store 曝光 · 人工基线",
         "source": "api" if disc90 else "baseline"},
        {"label": "近 90 天产品页浏览", "platform": "iOS",
         "value": disc90.get("page_views", window.get("product_page_views")),
         "delta": disc90.get("page_views_delta", window.get("product_page_views_change_pct")),
         "source": "api" if disc90 else "baseline"},
        {"label": "近 7 天会话", "platform": "iOS", "value": sess.get("sessions"),
         "spark": sess.get("spark"), "primary": bool(sess.get("sessions")),
         "note": sess.get("note", ""), "source": "api"},
        {"label": "近 7 天卸载", "platform": "iOS", "value": churn.get("delete"),
         "note": churn.get("note", ""), "source": "api"},
        # 概览转化率：有 90 天实测就用实算（首次下载÷展示），否则退回基线快照。
        # 和基准板块里 基线是不同口径（那是苹果日均口径的同类对比），不要并排比
        {"label": "转化率", "platform": "iOS",
         "value": cvr90.get("pct", window.get("conversion_rate_pct")), "unit": "%",
         "delta": cvr90.get("delta") if cvr90 else window.get("conversion_rate_change_pct"),
         "note": "首次下载÷展示 · 近 90 天实测" if cvr90 else "苹果日均口径 · 人工基线",
         "source": "api" if cvr90 else "baseline"},
        {"label": "评分", "platform": "iOS", "value": round(rating_avg, 2) if rating_avg else None,
         "unit": "★", "note": f"{rating_count} 个评分" if rating_count else "",
         "source": "api" if ratings.get("total_count") else "baseline"},
        {"label": "评分", "platform": "Android", "value": listing.get("rating"),
         "unit": "★",
         "note": f"{listing.get('ratings_total')} 个评分" if listing.get("ratings_total") else "Play 商店页",
         "source": "api"},
        {"label": "安装量", "platform": "Android", "value": listing.get("installs_text"),
         "note": "Play 商店页只公开档位", "source": "api"},
        {"label": "活跃设备", "platform": "Android", "primary": True,
         "value": (psd[-1].get("active_devices") if psd else None),
         "spark": [x.get("active_devices", 0) for x in psd[-30:]] if psd else None,
         "note": "Play 批量报告 · 全量实测", "source": "api"},
        {"label": "近 30 天安装", "platform": "Android",
         "value": sum(x.get("installs", 0) for x in psd[-30:]) if psd else None,
         "spark": [x.get("installs", 0) for x in psd[-30:]] if psd else None,
         "note": "Play 商店渠道，不含直装", "source": "api"},
        # 这两个只有 Play Console 网页有、API 不给：人工基线快照，必须标采集日，
        # 否则会被当成活数据读（合规告警的教训——冻结的数字看着像永远没办完的事）
        {"label": "月活跃用户", "platform": "Android",
         "value": (pb.get("app_level_28d") or {}).get("monthly_active_users", {}).get("value"),
         "delta": (pb.get("app_level_28d") or {}).get("monthly_active_users", {}).get("change_pct"),
         "note": f"Play Console 全量口径 · 人工基线 {pb.get('_collected_at', '')}",
         "source": "baseline"},
        {"label": "当前安装用户", "platform": "Android",
         "value": (pb.get("current") or {}).get("installed_users"),
         "note": f"仅经 Play 安装且仍在 · 人工基线 {pb.get('_collected_at', '')}",
         "source": "baseline"},
        {"label": "Star", "platform": "GitHub", "value": stars, "note": main_repo,
         "source": "api" if stars else "pending"},
        {"label": "Release 下载", "platform": "GitHub", "value": release_dl, "note": release_note,
         "source": "api" if release_dl else "pending"},
        {"label": "近 90 天收入", "platform": "iOS",
         "value": income90.get("proceeds", window.get("proceeds_usd")), "unit": " USD",
         "note": (f"{income90['count']} 笔购买 · 已完成 {income90['coverage']}/90 天 · {income90['date']}"
                  if income90 else
                  f"内购 {window.get('iap_count')} 笔 · 人工基线"),
         "source": "api" if income90 else "baseline"},
    ]
    return [t for t in tiles if t.get("value") is not None]


def _territories(S: StateReader, baseline: dict, top: int = 10) -> list[dict]:
    """地区分布：优先用销售报告的国家码，否则用基线的中文地区名。"""
    days = S.conn("apple", "sales_daily", {}).get("days", {})
    app_id = S.apple_id or baseline.get("app", {}).get("apple_id", "")
    agg: dict[str, int] = {}
    for entry in days.values():
        app = entry.get(app_id) if isinstance(entry, dict) else None
        if isinstance(app, dict):
            for country, units in (sales_entry_metrics(app).get("by_country") or {}).items():
                agg[country] = agg.get(country, 0) + units

    if not agg:
        agg = dict(baseline.get("territory_first_time_downloads_90d") or {})

    ranked = sorted(agg.items(), key=lambda kv: kv[1], reverse=True)
    head = [{"name": _country_name(name), "value": value} for name, value in ranked[:top]]
    tail = sum(value for _, value in ranked[top:])
    if tail:
        head.append({"name": f"其他 {len(ranked) - top} 个地区", "value": tail})
    return head


def _engagement(baseline: dict, analytics: dict | None = None,
                optin_rate: float | None = None) -> dict:
    """活跃度：DAU / MAU / 粘性。

    苹果只统计同意分享数据的用户的活跃设备。App Opt In 报告可用于
    估算覆盖率。与 DAU、MAU 的绝对值相比，DAU/MAU 受抽样影响较小。

    DAU 优先用 Analytics 实测（安装账龄报告各桶日合计，随采集持续更新）；
    MAU（滚动 30 天去重）API 拿不到，只能用人工基线快照，必须标采集日。
    """
    active = baseline.get("active_devices") or {}
    by_territory = {k: v for k, v in (active.get("daily_avg_90d_by_territory") or {}).items()
                    if not k.startswith("_")}

    # DAU：实测优先。aging 各桶合计 = 当日活跃设备（opt-in），取近 90 天日均
    dau = None
    dau_source = "baseline"
    aging = (analytics or {}).get("active_aging") or []
    if aging:
        recent = aging[-90:]
        sums = [sum(v for k, v in r.items() if k != "date" and isinstance(v, (int, float)))
                for r in recent]
        if sums:
            dau = round(sum(sums) / len(sums), 1)
            dau_source = "api"
    if dau is None:
        dau = sum(by_territory.values()) or None

    series = [{"date": d, "value": v}
              for d, v in sorted((active.get("rolling_30d_recent") or {}).items())]
    mau = series[-1]["value"] if series else active.get("rolling_30d_daily_avg_90d")
    mau_as_of = series[-1]["date"] if series else baseline.get("_collected_at")

    stickiness = round(dau / mau * 100, 1) if dau and mau else None

    rate_txt = (f"覆盖率约 {optin_rate * 100:.0f}%（App Opt In 报告实测）"
                if optin_rate else "覆盖率未知")
    return {
        "dau_optin": dau,
        "dau_source": dau_source,
        "mau_optin": mau,
        "mau_as_of": mau_as_of,
        "mau_avg_90d": active.get("rolling_30d_daily_avg_90d"),
        "baseline_as_of": baseline.get("_collected_at"),
        "optin_rate_pct": round(optin_rate * 100, 1) if optin_rate else None,
        "stickiness_pct": stickiness,
        "mau_series": series,
        "by_territory": [{"name": k, "value": v}
                         for k, v in sorted(by_territory.items(), key=lambda kv: -kv[1])],
        "source": "baseline",
        "note": f"仅统计同意分享数据的用户（opt-in），{rate_txt}——绝对值按此还原到全量；"
                "粘性/留存等比值不受抽样影响",
    }


REFERRER_NAMES = {
    "com.tencent.xin": "微信", "com.tencent.mm": "微信", "com.tencent.mqq": "QQ",
    "com.bot.doubao": "豆包", "com.github.stormbreaker.prod": "GitHub",
    "ph.telegra.Telegraph": "Telegram", "com.coolapk.app": "酷安",
    "com.google.chrome.ios": "Chrome", "com.tuyafeng.Via": "Via 浏览器",
    "com.apple.mobilesafari": "Safari",
}


def _referrers(rows: list[dict]) -> list[dict]:
    """口碑来源排行：从别的 App 点链接进来的下载。

    排行只覆盖 Source Type=App referrer 的下载。商店搜索等没有引荐
    App 的渠道应计入获客总量，单独展示。
    """
    agg: dict[str, int] = {}
    for r in rows:
        agg[r["source"]] = agg.get(r["source"], 0) + (r.get("downloads") or 0)
    return [{"name": REFERRER_NAMES.get(k, k), "bundle": k, "value": v}
            for k, v in sorted(agg.items(), key=lambda kv: -kv[1]) if v]


def _acquisition(analytics: dict, daily: list[dict]) -> dict:
    """Compare one report at a time. Older installations only have Sales region totals."""
    breakdown = analytics.get("acquisition_daily")
    if breakdown:
        return {"report": "downloads", "days": breakdown}

    rows = []
    for row in daily:
        regions = dict(row.get("by_country") or {})
        unassigned = row["value"] - sum(regions.values())
        if unassigned:
            # A reclassified legacy total can have an incomplete country breakdown.
            regions["未知"] = regions.get("未知", 0) + unassigned
        rows.append({"date": row["date"], "first": {"regions": regions}})
    return {"report": "sales", "days": rows}


def _purchases(analytics: dict) -> dict:
    """Keep missing days, provisional sales and finalized zeroes distinct."""
    by_day = {row["date"]: row for row in analytics.get("purchases_daily") or []}
    delivered = set(analytics.get("purchases_complete_days") or [])
    products = analytics.get("purchase_products_daily") or []
    details: dict[str, list] = {}
    for product in products:
        details.setdefault(product["date"], []).append(product)
    dates = sorted(by_day.keys() | delivered)
    daily = []
    for day in dates:
        row = by_day.get(day)
        entry = {"date": day, "complete": day in delivered}
        for key in ("purchases", "sales_usd", "proceeds_usd"):
            entry[key] = row.get(key) if row else 0
        # A net daily amount alone can't establish how many refunds there were.
        items = details.get(day, [])
        for key in ("refunds", "adjustment_sales_usd", "adjustment_proceeds_usd", "partial_refund_usd"):
            if row and not items and "purchase_products_daily" not in analytics:
                entry[key] = None
            else:
                entry[key] = _purchase_total(items, key)
        daily.append(entry)
    return {
        "daily": daily,
        "products": products,
        "has_product_detail": "purchase_products_daily" in analytics,
        "lifetime_purchases": sum(r.get("purchases") or 0 for r in daily),
        "lifetime_proceeds_usd": _purchase_total(daily, "proceeds_usd"),
        "first_date": min(dates, default=None),
        "last_date": max(dates, default=None),
        "items": analytics.get("purchase_items") or [],
        "methods": analytics.get("purchase_methods") or [],
    }


def _stars_history(S: StateReader, repos: dict) -> list[dict]:
    linked_repos = {repo for names in S.github_repos.values() for repo in names}
    stars_history = []
    for day, entry in sorted((repos.get("history") or {}).items()):
        if all(entry.get(repo, {}).get("stars") is not None for repo in linked_repos):
            stars_history.append({"date": day, "value": sum(entry[repo]["stars"] for repo in linked_repos)})
    return stars_history


def _star_history(S: StateReader, main_repo: str) -> dict:
    """主仓 star 事件累计曲线（回填自 stargazer 时间戳）。

    事件累计 ≥ 当前净值（GitHub 不给取消 star 的记录），差值 = 历史流失，
    展示处要注明；周粒度抽样，日粒度画 300 个点没有意义。"""
    hist = S.conn("github", "star_history", {}) or {}
    entry = hist.get(main_repo) or {}
    series = entry.get("series") or []
    # 抽样到周（取每周最后一天的累计值），首尾保留
    weekly: list[dict] = []
    last_week = None
    for pt in series:
        wk = date.fromisoformat(pt["date"]).isocalendar()[:2]
        if wk != last_week:
            weekly.append(dict(pt))
            last_week = wk
        else:
            weekly[-1] = dict(pt)
    return {
        "repo": main_repo,
        "events_total": entry.get("events_total"),
        "net_stars_now": entry.get("net_stars_now"),
        "refreshed_at": entry.get("refreshed_at"),
        "series": weekly,
    }


def _play_reviews(S: StateReader) -> dict:
    """合并 Play 月度 CSV 中的评论，按更新时间倒序显示。"""
    store = S.target("play", "reviews", {}) or {}
    revs = list((store.get("reviews") or {}).values())
    revs.sort(key=lambda x: (x.get("updated") or "", x.get("submitted") or ""), reverse=True)
    items = [{k: v for k, v in r.items() if not k.startswith("_")} for r in revs]
    return {
        "total": len(items),
        "responded": sum(1 for r in items if r.get("responded")),
        "low": sum(1 for r in items if (r.get("rating") or 5) <= 2),
        "items": items[:100],
    }


def _freshness(daily: list, analytics: dict, ps: dict, repos_hist: dict,
               today: date, play_reviews_latest: str | None = None) -> list[dict]:
    """每条数据线「最新一天是哪天、落后今天几天」。

    各家的滞后差别很大，而且同一家的不同报告也不一样：Play 的崩溃报告只落后 4 天，
    装机和获客要落后半个月。不摊开写，看板上「活跃设备」会被当成今天的数，
    也会反复怀疑是采集坏了——其实是对方的产出节奏。
    """
    def last_of(rows, key="date"):
        return max((r[key] for r in rows if r.get(key)), default=None)

    rows = [
        ("iOS", "downloads_daily", "每日下载（销售报告）", last_of(daily), "苹果销售报告"),
        ("iOS", "sessions_daily", "会话 / DAU", last_of(analytics.get("sessions_daily") or []), "Analytics 报告"),
        ("iOS", "install_delete_daily", "安装与删除", last_of(analytics.get("install_delete_daily") or []), "Analytics 报告"),
        ("iOS", "discovery_daily", "展示与产品页浏览", last_of(analytics.get("discovery_daily") or []), "Analytics 报告"),
        ("iOS", "opt_in_daily", "分享数据同意率", last_of(analytics.get("opt_in_daily") or []), "Analytics 报告"),
        ("Android", "installs_daily", "装机 / 活跃设备", last_of(ps.get("installs_daily") or []), "GCS 批量报告"),
        ("Android", "store_traffic_daily", "获客漏斗", last_of(ps.get("store_traffic_daily") or []), "GCS 批量报告"),
        ("Android", "ratings_daily", "评分", last_of(ps.get("ratings_daily") or []), "GCS 批量报告"),
        ("Android", "reviews", "评论同步", play_reviews_latest, "GCS 批量报告"),
        ("Android", "crashes_daily", "崩溃", last_of(ps.get("crashes_daily") or []), "GCS 批量报告"),
        ("GitHub", "repos", "仓库快照", max(repos_hist, default=None), "GitHub API"),
    ]
    providers = {"GitHub": "github", "iOS": "apple", "Android": "play"}
    out = []
    for platform, key, name, latest, source in rows:
        lag = (today - date.fromisoformat(latest)).days if latest else None
        expected = LAGS[providers[platform], key]
        out.append({"platform": platform, "key": key, "metric": name, "latest": latest,
                    "lag_days": lag, "expected": expected, "late": lag is not None and lag > expected,
                    "source": source, "realtime": key in {"repos", "reviews"}})
    return out


def _platform_compare(daily: list[dict], baseline: dict, play: dict, repos: dict,
                      main_repo_key: str, pb: dict | None = None,
                      ps: dict | None = None) -> list[dict]:
    """双平台并排。

    看板上绝大多数指标其实只有 iOS，不并排讲清楚很容易被当成全平台数据。
    Android 侧缺什么直接写在格子里，别留空让人猜。
    """
    listing = (play or {}).get("en-US") or (play or {}).get("zh-CN") or {}
    pb28 = ((pb or {}).get("app_level_28d") or {})
    play_mau = (pb28.get("monthly_active_users") or {}).get("value")
    pi = ((ps or {}).get("installs_daily") or [])
    and_30 = sum(x.get("installs", 0) for x in pi[-30:]) if pi else None
    and_active = pi[-1].get("active_devices") if pi else None
    st = ((ps or {}).get("store_traffic_daily") or [])[-30:]
    and_visits = sum(x.get("visitors", 0) for x in st)
    and_acq = sum(x.get("acquisitions", 0) for x in st)
    and_cvr = (and_acq / and_visits * 100) if and_visits else 0
    cd = ((ps or {}).get("crashes_daily") or [])[-90:]
    and_crash = sum(x.get("crashes", 0) for x in cd) if cd else None
    and_crash_peak = max((x.get("rate_pct") or 0 for x in ((ps or {}).get("crashes_daily") or [])),
                         default=0)
    ios_crash_rate = ((baseline.get("benchmarks") or {}).get("crash_rate") or {}).get("value")
    main_repo = repos.get(main_repo_key) or {}
    ios_lifetime = sum(d["value"] for d in daily) if daily else \
        (baseline.get("lifetime") or {}).get("first_time_downloads")
    ios_30 = sum(d["value"] for d in daily[-30:]) if daily else None
    ios_rating = (baseline.get("ratings") or {}).get("ios_all_territories") or {}

    return [
        {"metric": "累计下载 / 安装",
         "ios": f"{ios_lifetime:,}" if ios_lifetime else "—",
         "android": listing.get("installs_text") or "—",
         "note": "Play 只公开安装量档位；精确值需要 GCS 批量报告"},
        {"metric": "近 30 天下载 / 安装",
         "ios": f"{ios_30:,}" if ios_30 is not None else "—",
         "android": f"{and_30:,}" if and_30 is not None else "缺数据",
         "note": "两边都是各自商店口径；安卓不含 GitHub 直装"},
        {"metric": "活跃设备（全量）",
         "ios": "仅 opt-in 抽样，无全量值",
         "android": f"{and_active:,}" if and_active else "缺数据",
         "note": "Play 直接给全量活跃设备数，这项反而比 iOS 准"},
        {"metric": "评分",
         "ios": f"{ios_rating.get('avg')} ★（{ios_rating.get('count')} 个）"
                if ios_rating.get("avg") else "—",
         "android": f"{listing.get('rating')} ★（{listing.get('ratings_total')} 个）"
                    if listing.get("rating") else "—",
         "note": "两边都是全地区口径"},
        {"metric": "曝光 / 转化漏斗",
         "ios": "展示 → 页面浏览 → 下载（3 段）",
         "android": (f"页面访问 {and_visits:,} → 转化 {and_acq:,}（{and_cvr:.0f}%）"
                     if and_visits else "缺数据"),
         "note": "近 30 天。iOS 多一段「展示」（含搜索结果里被看到但没点进去的），"
                 "Play 的漏斗从进入商店页才开始，所以两边的转化率分母不同，不能直接比"},
        {"metric": "崩溃",
         "ios": (f"{ios_crash_rate}%（{baseline.get('_collected_at', '人工基线')} 手抄）"
                 if ios_crash_rate is not None else "无数据"),
         "android": (f"近 90 天 {and_crash} 次 · 峰值率 {and_crash_peak}%"
                     if and_crash is not None else "缺数据"),
         "note": "两侧来源完全不同：iOS 的率只能从 Connect 网页手抄（申请了 App Crashes 报告"
                 "未获得该报告时采用基线）；安卓次数来自 GCS 批量报告，峰值率的分母是活跃设备。"},
        {"metric": "月活跃用户",
         "ios": "仅 opt-in 抽样，无全量值",
         "android": f"{play_mau:,}（全量）" if play_mau else "缺数据",
         "note": "iOS 只有 opt-in 抽样需推算；Play 是全量口径，且含 GitHub 直装的设备"},
        {"metric": "站外直装",
         "ios": "不适用",
         "android": f"{main_repo.get('release_downloads_total'):,} 次 GitHub Release 下载"
                    if main_repo.get("release_downloads_total") else "—",
         "note": "安卓用户可绕过商店直接装 APK，这部分不计入 Play 数据"},
    ]


def _releases(S: StateReader) -> list[dict]:
    """版本上架时间轴，用来在下载曲线上标出发版点。

    用的是 appStoreVersions 的 createdDate（版本记录创建时间），比实际放量早一两天，
    看趋势够用；要精确到小时得另外拉 appStoreVersionReleases。
    """
    apps = S.target("apple", "versions", {}).get("apps") or {}
    versions = [version for rows in apps.values() for version in rows]
    has_ios = any(version.get("platform") == "IOS" for version in versions)
    releases = {}
    for row in versions:
        if has_ios and row.get("platform") not in ("IOS", None):
            continue
        created, version, state = row.get("created"), row.get("version"), row.get("state")
        if not isinstance(created, str) or not version or not is_release_candidate(state):
            continue
        try:
            day = date.fromisoformat(created[:10])
        except ValueError:
            continue
        if not 1900 <= day.year < 9999:
            continue
        # A legacy snapshot may contain a second platform with the same version.
        prior = releases.get(version)
        if prior is None or created < prior["observed_timestamp"]:
            releases[version] = {"date": day.isoformat(), "version": version, "state": state,
                                 "observed_timestamp": created}
    return sorted(releases.values(), key=lambda row: row["date"])


def _source_status(S: StateReader, daily: list[dict], repos: dict) -> dict:
    """数据源状态。

    徽章要回答的是「**这条我要不要动手**」，不是「有没有数据」。四态：
      ok      已连通且有数据
      covered 这条通道是空的，但它要提供的指标另有来源、已经拿到了——不是缺口。
              Play 的 vitals API 就是这种：它返回空，但崩溃数据在批量报告里是全的。
      waiting 已连通，等对方产出（苹果 Analytics 要 1~2 天；Play 评论只回最近 7 天有活动的）
      off     还没配好，需要人工补配置
    """
    analytics_reports = S.target("apple", "analytics_index", {}).get("reports") or {}
    analytics_requests = (S.target("apple", "analytics_requests", {}).get("apps") or {})
    reviews = S.target("apple", "reviews", {}).get("reviews") or {}
    play_listing = S.target("play", "public_listing", {}).get("latest") or {}
    play_reviews_store = S.target("play", "reviews", {})
    play_vitals = S.target("play", "vitals", {})
    gcs = S.target("play", "gcs_index", {}).get("files") or {}

    def state(ok: bool, waiting: bool, detail_ok: str, detail_wait: str, detail_off: str,
              *, hint: str | None = None, covered: bool = False) -> dict:
        """hint 是徽章上跟在名字后面的那句短话，不写就按状态给默认值。"""
        if ok:
            return {"state": "ok", "detail": detail_ok}
        if covered:
            return {"state": "covered", "detail": detail_wait, "hint": hint or "另有来源"}
        if waiting:
            return {"state": "waiting", "detail": detail_wait, "hint": hint or "等数据"}
        return {"state": "off", "detail": detail_off, "hint": hint or "需配置"}

    play_vitals_called = any(k.endswith("MetricSet") for k in play_vitals)
    play_vitals_rows = sum(
        len((v or {}).get("rows") or [])
        for k, v in play_vitals.items() if k.endswith("MetricSet")
    )
    play_vitals_ok = play_vitals_rows > 0
    _pcd = S.target("play", "series", {}).get("crashes_daily") or []
    play_crash_days = sum(1 for x in _pcd if x.get("crashes"))
    play_crash_total = sum(x.get("crashes", 0) for x in _pcd)
    # 索引是 {报告类型: {维度: [月份]}} 三层——直接 sum(len(v)) 数的是维度不是文件
    gcs_files = sum(
        len(months)
        for dims in gcs.values() if isinstance(dims, dict)
        for months in dims.values() if isinstance(months, list)
    )
    gcs_dims = sum(len(dims) for dims in gcs.values() if isinstance(dims, dict))

    return {
        "苹果销售报告": state(
            bool(daily), False,
            f"{len(daily)} 天已入库", "", "需要「管理员」角色密钥 + 正确的 Vendor Number"),
        "苹果 Analytics": state(
            bool(analytics_reports), bool(analytics_requests),
            f"{len(analytics_reports)} 种报告已下载",
            "报告请求已创建，苹果生成需 1~2 天，之后自动下载",
            "运行一次 Analytics 采集器以创建报告请求"),
        "苹果评论": state(
            bool(reviews), False, f"{len(reviews)} 条已入库", "", "需要 App Store Connect API 密钥"),
        "Play 商店页": state(
            bool(play_listing), False, "公开页面已抓取", "", "抓取失败，检查网络"),
        "Play 评论": state(
            bool(play_reviews_store.get("reviews")),
            bool(play_reviews_store.get("_updated_at")),
            f"{len(play_reviews_store.get('reviews') or {})} 条已入库",
            "评论归档已检查，暂未收到评论",
            "配置 Play 的 GCS 报告桶并运行评论采集器",
            hint="暂无评论"),
        # 注意别把「API 返回空」说成「没有崩溃」——批量报告里实打实有崩溃记录，
        # 是 Reporting API 在这个量级不下发，两回事。
        "Play 崩溃（vitals API）": state(
            play_vitals_ok, play_vitals_called,
            f"{play_vitals_rows} 天已入库",
            f"API 已接通但返回空。崩溃数据不缺——批量报告里有 {play_crash_days} 天记录、"
            f"合计 {play_crash_total} 次，看「稳定性」页即可；这个接口在低量级不下发，"
            "等量级上来会自动有数",
            "需在 GCP 启用 Play Developer Reporting API（网页点一次，无法用 API 代劳）",
            covered=play_crash_total > 0,
            hint=f"崩溃数已由批量报告覆盖（{play_crash_total} 次）"),
        # 桶名配了就算「在等」——权限授予后 Google 同步到 GCS ACL 最多 24 小时，
        # 这段时间里报「未配置」是在冤枉人
        "Play 批量报告": state(
            gcs_files > 0, S.play_bucket_configured(),
            f"{gcs_files} 个文件 · {gcs_dims} 个报告维度",
            "桶名已配，等权限生效——Play Console 授予「查看应用信息和批量下载报告」后，"
            "Google 同步到 GCS 最多 24 小时",
            "需在连接里填 GCS 桶名（= pubsite_prod_<开发者账号 ID>）"),
        "GitHub": state(
            bool(repos), False, f"{len(repos)} 个仓库", "", "需要配置 GitHub 连接或本机 gh CLI"),
    }


def _real_mau_estimate(daily: list[dict], releases: list[dict], mau_optin,
                       optin_rate: float | None = None) -> dict | None:
    """两条独立路径推算真实 iOS 月活（苹果自己只给 opt-in 抽样值）。

    A「更新波峰法」：iOS 后台自动更新所有还装着的 App，不需要用户打开。
      每次发版 ≈ 对「在装且在线」设备点一次名 → 近 30 天更新总量 ÷ 版本数 ≈ 在装基数。
      它是月活的**上限**（活跃必然在装，在装未必活跃）。
    B「opt-in 折算法」：苹果活跃设备只统计同意共享分析的用户 → MAU_optin ÷ 覆盖率
      ≈ 真实 MAU。覆盖率用 App Opt In 报告的**官方实测值**，不再用业界猜的 20%~30%——区间宽度直接减半。给 ±3pp 容差吸收
      "下载时同意率"与"存量活跃设备同意率"两个口径间的漂移。

    两条路径的交叉区间即估计值。这是推算不是实测，展示时必须带「推算」标记。
    已知误差源：关自动更新的设备漏计、手动更新用户跳版本、MAU_optin 是人工基线快照。
    """
    last30 = daily[-30:]
    if len(last30) < 30:
        return None
    updates30 = sum(d["updates"] for d in last30)
    days30 = {d["date"] for d in last30}
    release_days = {r["date"] for r in releases if r["date"] in days30}
    wave = round(updates30 / len(release_days)) if release_days else None
    if mau_optin and optin_rate:
        scaled = (round(mau_optin / min(0.99, optin_rate + 0.03)),
                  round(mau_optin / max(0.05, optin_rate - 0.03)))
    elif mau_optin:
        scaled = (round(mau_optin / 0.30), round(mau_optin / 0.20))  # 无实测时退回业界假设
    else:
        scaled = None
    if not wave and not scaled:
        return None
    low = scaled[0] if scaled else None
    # 上限：月活不可能超过在装基数
    high = min(x for x in (wave, scaled[1] if scaled else None) if x)
    return {
        "updates_30d": updates30,
        "releases_30d": len(release_days),
        "installed_base_wave": wave,
        "optin_scaled_low": scaled[0] if scaled else None,
        "optin_scaled_high": scaled[1] if scaled else None,
        "estimate_low": low or high,
        "estimate_high": high,
    }


def _direct_install_series(main_repo: dict, today: date) -> list[dict]:
    """GitHub 直装侧「主动更新人数」的时间序列。

    只用功能版（x.y.0）——补丁版没人专门去更新，下载量天然偏低。

    每个版本的可下载时长不同，会影响下载量。所以这里算出每版的
    在线天数，只有在线 ≥7 天的版本算「成熟」、彼此可比；最新版还在累积下载，也标成未成熟。
    不做这层校正，曲线会凭空冒出「活跃暴跌」的假信号。
    """
    timeline = main_repo.get("release_timeline") or []
    feature = [
        {"tag": r["tag"], "date": r.get("published_at") or "", "downloads": r.get("downloads") or 0}
        for r in timeline
        if re.fullmatch(r"v?\d+\.\d+\.0", r.get("tag") or "") and r.get("published_at")
    ]
    # GitHub 按精确发布时间倒序返回，先 reverse 成正序；再按日期做稳定排序，
    # 这样同一天发布的两个版本先后关系才不会颠倒——
    # 颠倒会让新版被误判成「被旧版取代」，在线天数算成 0
    feature.reverse()
    feature.sort(key=lambda r: r["date"])

    out = []
    for i, r in enumerate(feature):
        start = date.fromisoformat(r["date"])
        nxt = date.fromisoformat(feature[i + 1]["date"]) if i + 1 < len(feature) else today
        days_live = (nxt - start).days
        out.append({
            **r,
            "days_live": days_live,
            # 最新版仍在累积下载，同样不算成熟
            "mature": days_live >= 7 and i + 1 < len(feature),
        })
    return out


def _android_reach(repos: dict, play: dict, main_repo_key: str, today: date) -> dict:
    """安卓侧活跃规模推算。

    和 iOS 的根本区别：**安卓直装没有自动更新**。iOS 后台会替所有在装设备静默升级，
    所以更新次数 ≈ 在装基数（一次点名）；GitHub 直装的用户必须自己下 APK 手动装，
    所以单版本下载量只等于「愿意主动更新的人」——是活跃用户的**下限**，绝不是点名。

    取最近若干个功能版（x.y.0）的下载量中位数：功能版才值得用户专门更新，
    补丁版下载量偏低会拉低估计。Play 侧不用推算——批量报告直接给全量活跃设备数。
    """
    main = repos.get(main_repo_key) or {}
    series = _direct_install_series(main, today)
    mature = [r for r in series if r["mature"]]
    recent = list(reversed(mature))[:5]  # series 是升序，取最近 5 个成熟版
    floor = None
    if recent:
        vals = sorted(r["downloads"] for r in recent)
        floor = vals[len(vals) // 2]  # 中位数，避开个别爆量版本

    listing = (play or {}).get("en-US") or (play or {}).get("zh-CN") or {}
    return {
        "github_active_floor": floor,
        "github_feature_releases": [
            {"tag": r["tag"], "date": r["date"], "downloads": r["downloads"]} for r in recent
        ],
        "github_direct_series": series,
        "github_total_downloads": main.get("release_downloads_total"),
        "play_installs_bucket": listing.get("installs_text"),
        "play_active_devices": None,  # 批量报告到位后填全量真值，不需要推算
    }


def _ratings_global(app_key: str, ratings: dict) -> dict:
    """全球评分汇总：加权平均分 + 总评分数。

    iTunes lookup 的 averageUserRating 按商店分别计算，汇总时须按评分数加权。
    """
    per_country = ratings.get(app_key) or {}
    rated = {c: v for c, v in per_country.items() if v.get("count")}
    total = sum(v["count"] for v in rated.values())
    if not total:
        return {"total_count": None, "weighted_avg": None, "stores_rated": 0,
                "stores_checked": len(per_country), "top": []}
    weighted = sum((v.get("avg") or 0) * v["count"] for v in rated.values()) / total
    top = sorted(
        ({"code": c.upper(), "avg": round(v.get("avg") or 0, 2), "count": v["count"]}
         for c, v in rated.items()),
        key=lambda x: -x["count"],
    )
    return {
        "total_count": total,
        "weighted_avg": round(weighted, 2),
        "stores_rated": len(rated),
        "stores_checked": len(per_country),
        "top": top,
    }


def bucket_series(rows: list[dict], value_key: str, period: str = "week") -> list[dict]:
    """把日序列压成周/月，并算环比。

    只保留完整周期——半周/半月的桶画在趋势线上会造成「暴跌」的错觉。
    """
    buckets: dict[str, dict] = {}
    for r in rows:
        try:
            day = date.fromisoformat(r["date"])
        except (KeyError, ValueError):
            continue
        if period == "month":
            key, span = day.strftime("%Y-%m"), None
        else:
            key = (day - timedelta(days=day.weekday())).isoformat()
            span = 7
        b = buckets.setdefault(key, {"key": key, "value": 0, "days": 0, "span": span})
        b["value"] += r.get(value_key) or 0
        b["days"] += 1

    out = []
    for key in sorted(buckets):
        b = buckets[key]
        if b["span"] is None:  # 月：用当月实际天数判断完整性
            y, m = (int(x) for x in key.split("-"))
            b["span"] = (date(y + (m == 12), m % 12 + 1, 1) - date(y, m, 1)).days
        b["complete"] = b["days"] >= b["span"]
        out.append(b)
    for i, b in enumerate(out):
        prev = None
        if i and b["complete"] and out[i - 1]["complete"]:
            start = date.fromisoformat(b["key"] + ("-01" if period == "month" else ""))
            previous = start - timedelta(days=1 if period == "month" else 7)
            if out[i - 1]["key"] == previous.isoformat()[:len(b["key"])]:
                prev = out[i - 1]["value"]
        b["delta_pct"] = round((b["value"] - prev) / prev * 100, 1) if prev else None
    return out


def _reviews(S: StateReader, *, offset: int = 0, limit: int = 20) -> dict:
    state = S.target("apple", "reviews", {})
    store = state.get("reviews") or {}

    # 人工标注的忽略清单（恶意差评等）——评论数据本身不删，只是不进待办
    ignored = S.target("apple", "review_overrides", {}).get("ignored", {})

    by_rating: dict[str, int] = {}
    pending = []
    ignored_hit = 0
    for review_id, review in store.items():
        key = str(review.get("rating") or "?")
        by_rating[key] = by_rating.get(key, 0) + 1
        if review.get("responded") or not 1 <= (review.get("rating") or 0) <= 3:
            continue
        if review_id in ignored:
            ignored_hit += 1
            continue
        pending.append({
            "id": review_id,
            "rating": review.get("rating"),
            "title": review.get("title"),
            "body": review.get("body") or "",
            "created": review.get("created"),
            "territory": review.get("territory"),
        })
    pending.sort(key=lambda r: (r["created"] or "", r["id"]), reverse=True)
    return {"total": len(store), "by_rating": by_rating, "pending": pending[offset:offset + limit],
            "pending_count": len(pending), "ignored": ignored_hit,
            "source": "api" if state else "pending"}


def build(S: StateReader, *, as_of: date | None = None) -> dict:
    """构建一个 App 的完整看板载荷（旧 data.json 的等价物）。"""
    today = as_of or datetime.now(timezone.utc).date()

    baseline = S.target("apple", "baseline", {})
    app_id = S.apple_id or baseline.get("app", {}).get("apple_id", "")
    app_key = S.app.key
    main_repo_key = S.main_repo

    repos = S.conn("github", "repos", {})
    rating_store = S.target("apple", "ratings_summary", {})
    ratings = rating_store.get("latest", {})
    rating_days = [{"date": d, "rating": _ratings_global(app_key, snapshot)["weighted_avg"]}
                   for d, snapshot in (rating_store.get("history") or {}).items()]
    play_listing = S.target("play", "public_listing", {}).get("latest", {})
    play_baseline = S.target("play", "baseline", {})
    play_series = S.target("play", "series", {})
    analytics = S.target("apple", "analytics_series", {})
    releases = _releases(S)
    daily = _daily_downloads(S, app_id)
    # 页头的「数据截至」按这个算，不能沿用基线里那个手抄的日期
    play_reviews = _play_reviews(S)
    freshness = _freshness(daily, analytics, play_series, repos.get("history") or {}, today,
                           play_reviews_latest=(S.target("play", "reviews", {}).get("_updated_at") or "")[:10] or None)

    platforms = {"iOS": app_id, "Android": S.play_package, "GitHub": main_repo_key}
    freshness = [r for r in freshness if platforms[r["platform"]]]
    feedback = review_items(S.target("apple", "reviews", {}), S.target("play", "reviews", {}))
    global_rating = _ratings_global(app_key, ratings)
    stars = ((repos.get("latest") or {}).get(main_repo_key) or {}).get("stars")
    window = baseline.get("window_90d", {})
    disc = analytics.get("discovery_daily") or []
    if len(disc) >= 90 and {r["date"] for r in disc[-90:]} <= {r["date"] for r in daily}:
        # 用真实日序列的最近 90 天，和下载量对齐同一个窗口，口径一致
        recent = disc[-90:]
        days = {d["date"] for d in recent}
        funnel = [
            {"stage": "展示次数", "value": sum(d.get("impressions", 0) for d in recent)},
            {"stage": "产品页浏览", "value": sum(d.get("page_views", 0) for d in recent)},
            {"stage": "首次下载",
             "value": sum(d["value"] for d in daily if d["date"] in days)},
        ]
    else:
        funnel = [
            {"stage": "展示次数", "value": window.get("impressions")},
            {"stage": "产品页浏览", "value": window.get("product_page_views")},
            {"stage": "首次下载", "value": window.get("first_time_downloads")},
        ]

    benchmarks = []
    for key, label in (("conversion_rate", "转化率"), ("retention_d1", "第 1 天留存"),
                       ("retention_d7", "第 7 天留存"), ("crash_rate", "崩溃率")):
        item = (baseline.get("benchmarks") or {}).get(key) or {}
        if item.get("value") is None:
            continue
        benchmarks.append({"metric": label, "value": item["value"], "p25": item.get("p25"),
                           "p50": item.get("p50"), "p75": item.get("p75"),
                           "lower_is_better": key == "crash_rate"})

    retention = []
    for day in range(1, 30):
        value = (baseline.get("retention_avg_pct") or {}).get(f"d{day}")
        if value is not None:
            retention.append({"day": day, "value": value})

    retrospective = retrospect(releases, daily, analytics, play_series, feedback, S.rollout_dates())
    payload = {
        "generated_at": now_iso(),
        # data_through 必须按实测数据算，不能沿用人工基线里那个写死的日期——
        # 各条数据线的滞后天数差很多（见「数据健康」页），这里取最新的那条。
        "app": {**baseline.get("app", {}), "key": app_key, "name": S.app.name,
                "main_repo": main_repo_key, "apple_id": app_id, "play_package": S.play_package,
                "data_through": max(
                    (r["latest"] for r in freshness if r["latest"] and not r["realtime"]),
                    default=(baseline.get("app") or {}).get("data_through")),
                # 页头只放一个日期会掩盖平台差异，把最旧的那条也带上
                "data_through_oldest": min(
                    (r["latest"] for r in freshness if r["latest"] and not r["realtime"]),
                    default=None)},
        "source_status": _source_status(S, daily, repos.get("latest") or {}),
        "kpi": _kpis(main_repo_key, baseline, daily, repos.get("latest") or {},
                     global_rating, play_listing, play_baseline, analytics,
                     play_series.get("installs_daily") or []),
        "daily_downloads": daily,
        "monthly_downloads": _monthly_downloads(S, app_id, baseline, daily),
        "funnel": [f for f in funnel if f["value"] is not None],
        "acquisition": _acquisition(analytics, daily),
        "territories": _territories(S, baseline),
        "sources": [
            {"name": name, "value": value}
            for name, value in (baseline.get(
                "source_daily_avg_product_page_views_unique_devices") or {}).items()
            if not name.startswith("_") and value
        ],
        "referrers": _referrers(analytics.get("referrer_daily") or []),
        "star_history": _star_history(S, main_repo_key),
        "purchases": _purchases(analytics),
        "play_rating_dims": play_series.get("rating_dimensions") or {},
        "play_reviews": play_reviews,
        "retention": retention,
        "benchmarks": benchmarks,
        "ratings_global": global_rating,
        "summary": summary(daily, analytics, play_series, feedback, freshness, today,
                           stars, global_rating, rating_days),
        "retrospective": retrospective,
        "ratings": {
            "baseline": baseline.get("ratings", {}).get("ios_all_territories", {}),
            "by_country": ratings,
            "play": play_listing,
        },
        "reviews": _reviews(S),
        "github": {"latest": repos.get("latest") or {}, "stars_history": _stars_history(S, repos)},
        "coverage": S.conn("apple", "coverage", {}),
        "freshness": freshness,
        "platform_compare": _platform_compare(daily, baseline, play_listing,
                                              repos.get("latest") or {}, main_repo_key,
                                              play_baseline, play_series),
        "android_reach": _android_reach(repos.get("latest") or {}, play_listing,
                                        main_repo_key, today),
        "releases": releases,
        "sessions_daily": analytics.get("sessions_daily") or [],
        "sessions_weekly": bucket_series(analytics.get("sessions_daily") or [], "sessions"),
        "sessions_monthly": bucket_series(analytics.get("sessions_daily") or [], "sessions", "month"),
        "install_delete_daily": analytics.get("install_delete_daily") or [],
        "cohorts": analytics.get("cohorts") or [],
        "active_aging": analytics.get("active_aging") or [],
        "discovery_daily": analytics.get("discovery_daily") or [],
        "download_dimensions": analytics.get("download_dimensions") or {},
        "download_type_daily": analytics.get("download_type_daily") or [],
        "play_installs_daily": play_series.get("installs_daily") or [],
        "play_installs_weekly": bucket_series(play_series.get("installs_daily") or [], "installs"),
        "play_installs_monthly": bucket_series(play_series.get("installs_daily") or [],
                                               "installs", "month"),
        "play_ratings_daily": play_series.get("ratings_daily") or [],
        "play_crashes_daily": play_series.get("crashes_daily") or [],
        "play_crash_dimensions": play_series.get("crash_dimensions") or {},
        "play_traffic_daily": play_series.get("store_traffic_daily") or [],
        "play_traffic_weekly": bucket_series(play_series.get("store_traffic_daily") or [],
                                             "visitors"),
        "play_traffic_monthly": bucket_series(play_series.get("store_traffic_daily") or [],
                                              "visitors", "month"),
        "play_traffic_by_source": play_series.get("store_traffic_by_source") or [],
        "play_dimensions": play_series.get("install_dimensions") or {},
        "play_dimension_date": play_series.get("dimension_snapshot_date"),
        "play_version_adoption": play_series.get("version_adoption_daily") or [],
        "play_version_top": play_series.get("version_adoption_top") or [],
        "weekly_downloads": _weekly(daily),
        "moving_average_7d": _moving_average(daily),
        "period_compare": _period_compare(daily),
        "release_impact": _release_impact(retrospective),
        "crashes_by_version": baseline.get("crashes_90d_by_version", {}),
        # 曾有个 weekly_active（活跃设备周对比）——它吃的是基线里 6 天的冻结快照，
        # 卡片上还承诺"报告到位后自动变长"，而滚动 30 天活跃 API 根本不提供，
        # 永远不会到位。假承诺比缺数据更伤看板的信用，2026-08-23 整卡移除。
        "engagement": (lambda e: {**e,
                                  "sessions_daily": analytics.get("sessions_daily") or [],
                                  "real_mau_estimate": _real_mau_estimate(
                                      daily, releases, e.get("mau_optin"),
                                      optin_rate=_optin_rate_90d(analytics, today))})(
                           _engagement(baseline, analytics,
                                       _optin_rate_90d(analytics, today))),
        "active_devices": baseline.get("active_devices", {}),
    }
    def configured(label):
        if label.startswith("苹果"):
            return app_id
        if label.startswith("Play"):
            return S.play_package
        return main_repo_key

    payload["source_status"] = {k: v for k, v in payload["source_status"].items() if configured(k)}
    return payload
