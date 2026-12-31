"""把各源状态聚合成看板载荷。

由旧 build_dashboard.py 迁入，按应用构建并支持历史重放。
  · 文件读取（read_json(PATH)）→ StateReader（series 表）
  · APP_KEY / APP_ID / MAIN_REPO 模块常量 → 从 App/Target 行解析（reader 提供）
  · today_utc() → 可注入的 as_of（verify-migration 要按旧 data.json 的生成日重放，
    否则 freshness 的 lag_days、直装序列的 days_live 每天都在变，永远对不齐）

数据全部来自平台 API / 批量报告实测，不再混入人工基线或估算区间。
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta, timezone

from appdials_providers.apple.parse import sales_entry_metrics
from appdials_providers.play.parse import parse_vitals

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


def _monthly_downloads(S: StateReader, app_apple_id: str,
                       daily: list[dict]) -> list[dict]:
    """月度序列，两级实测合并。

    1. 日报告聚合 —— 最精确，且苹果保留 365 天，覆盖面通常最好
    2. 月报告 —— 补日报告够不着的更早月份（月报告保留 12 个月）
    """
    merged: dict[str, dict] = {}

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


def _play_income_90d(play_commerce: dict | None) -> dict:
    """汇总 Play 批量销售报告最近 90 个自然日的实测分成（按币种归集，优先展示 USD）。"""
    pc_daily = (play_commerce or {}).get("daily") or []
    dated = [r for r in pc_daily if isinstance(r, dict) and r.get("date")]
    if not dated:
        return {}
    hi = max(r["date"] for r in dated)
    lo = (date.fromisoformat(hi) - timedelta(days=89)).isoformat()
    recent = [r for r in dated if lo <= r["date"] <= hi]
    ccy_totals: dict[str, float] = {}
    for row in recent:
        for ccy, amt in (row.get("proceeds_by_currency") or {}).items():
            if amt is not None:
                ccy_totals[ccy] = round(ccy_totals.get(ccy, 0.0) + float(amt), 2)
    if not ccy_totals:
        usd_vals = [float(r["proceeds_usd"]) for r in recent if r.get("proceeds_usd") is not None]
        if usd_vals:
            ccy_totals["USD"] = round(sum(usd_vals), 2)
    if not ccy_totals:
        return {}
    primary_ccy = "USD" if "USD" in ccy_totals else max(ccy_totals, key=lambda c: abs(ccy_totals[c]))
    return {
        "proceeds": ccy_totals[primary_ccy],
        "currency": primary_ccy,
        "by_currency": ccy_totals,
        "orders": sum(int(r.get("orders") or 0) for r in recent),
        "date": hi,
        "multi_currency": len(ccy_totals) > 1,
    }


def _kpis(main_repo: str, daily: list[dict], repos: dict,
          ratings: dict, play: dict, analytics: dict, psd: list,
          play_commerce: dict | None = None) -> list[dict]:
    recent_sales = _last_calendar_days(daily, 60)
    last30_rows = _last_calendar_days(recent_sales, 30)
    last30 = sum(d["value"] for d in last30_rows) if last30_rows else None
    prev30 = sum(d["value"] for d in recent_sales[:30]) if len(recent_sales) == 60 else None
    delta30 = round((last30 - prev30) / prev30 * 100, 1) if prev30 else None
    sales_note = f"销售报告 · 覆盖 {len(last30_rows)}/30 天"

    listing = (play or {}).get("en-US") or (play or {}).get("zh-CN") or {}

    lifetime_value = sum(d["value"] for d in daily) if daily else None
    lifetime_note = f"自 {daily[0]['date']} 起 · 已覆盖 {len(daily)} 天" if daily else ""

    # 只取主仓，不要把生态各仓的 star 加总——加总出来的数字没人看得懂
    main_repo_info = repos.get(main_repo) or {}
    stars = main_repo_info.get("stars")
    release_dl = main_repo_info.get("release_downloads_total")
    release_note = "主仓 Release · 所有资产累计"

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

    rating_avg = ratings.get("weighted_avg")
    rating_count = ratings.get("total_count")

    # 展示/浏览使用 Analytics 实测序列——总览和获客页保持同一口径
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

    play_income90 = _play_income_90d(play_commerce)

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
         "source": "api"},
        {"label": "近 30 天更新次数", "platform": "iOS", "value": sum(spark_updates) if spark_updates else None, "primary": True,
         "spark": spark_updates, "note": sales_note,
         "source": "api" if spark_updates else "pending"},
        {"label": "近 90 天展示次数", "platform": "iOS",
         "value": disc90.get("impressions"),
         "delta": disc90.get("impressions_delta"),
         "spark": disc90.get("spark_impressions"),
         "primary": bool(disc90),
         "note": "App Store 曝光 · Analytics 实测",
         "source": "api"},
        {"label": "近 90 天产品页浏览", "platform": "iOS",
         "value": disc90.get("page_views"),
         "delta": disc90.get("page_views_delta"),
         "source": "api"},
        {"label": "近 7 天会话", "platform": "iOS", "value": sess.get("sessions"),
         "spark": sess.get("spark"), "primary": bool(sess.get("sessions")),
         "note": sess.get("note", ""), "source": "api"},
        {"label": "近 7 天卸载", "platform": "iOS", "value": churn.get("delete"),
         "note": churn.get("note", ""), "source": "api"},
        {"label": "转化率", "platform": "iOS",
         "value": cvr90.get("pct"), "unit": "%",
         "delta": cvr90.get("delta"),
         "note": "首次下载÷展示 · 近 90 天实测",
         "source": "api"},
        {"label": "评分", "platform": "iOS", "value": round(rating_avg, 2) if rating_avg else None,
         "unit": "★", "note": f"{rating_count} 个评分" if rating_count else "",
         "source": "api"},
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
        {"label": "近 90 天收入", "platform": "Android",
         "value": play_income90.get("proceeds"),
         "unit": f" {play_income90['currency']}" if play_income90.get("currency") else " USD",
         "note": (f"{play_income90['orders']} 笔订单 · Play 批量报告 · {play_income90['date']}"
                  + ("（仅主币种）" if play_income90.get("multi_currency") else "")
                  if play_income90 else ""),
         "source": "api"},
        {"label": "Star", "platform": "GitHub", "value": stars, "note": main_repo,
         "source": "api" if stars else "pending"},
        {"label": "Release 下载", "platform": "GitHub", "value": release_dl, "note": release_note,
         "source": "api" if release_dl else "pending"},
        {"label": "近 90 天收入", "platform": "iOS",
         "value": income90.get("proceeds"), "unit": " USD",
         "note": (f"{income90['count']} 笔购买 · 已完成 {income90['coverage']}/90 天 · {income90['date']}"
                  if income90 else ""),
         "source": "api"},
    ]
    return [t for t in tiles if t.get("value") is not None]


def _territories(S: StateReader, top: int = 10) -> list[dict]:
    """地区分布：按销售报告的国家码聚合。"""
    days = S.conn("apple", "sales_daily", {}).get("days", {})
    app_id = S.apple_id
    agg: dict[str, int] = {}
    if app_id:
        for entry in days.values():
            app = entry.get(app_id) if isinstance(entry, dict) else None
            if isinstance(app, dict):
                for country, units in (sales_entry_metrics(app).get("by_country") or {}).items():
                    agg[country] = agg.get(country, 0) + units

    ranked = sorted(agg.items(), key=lambda kv: kv[1], reverse=True)
    head = [{"name": _country_name(name), "value": value} for name, value in ranked[:top]]
    tail = sum(value for _, value in ranked[top:])
    if tail:
        head.append({"name": f"其他 {len(ranked) - top} 个地区", "value": tail})
    return head


def _live_retention(analytics: dict) -> tuple[list[dict], dict]:
    """从 App_Sessions_Standard 的 cohorts 实算加权留存曲线（D1..D28）。

    只纳入已完整到达第 k 天的同期群（download_date + k <= latest_active_date），
    且第 0 天累计设备数 >= 5 时才输出该天，避免小样本噪音和未成熟同期群偏差。
    """
    cohorts = (analytics or {}).get("cohorts") or []
    observed_dates: list[str] = []
    for c in cohorts:
        for row in c.get("days") or []:
            if row.get("date"):
                observed_dates.append(row["date"])
    for row in (analytics or {}).get("active_aging") or []:
        if row.get("date"):
            observed_dates.append(row["date"])
    for row in (analytics or {}).get("sessions_daily") or []:
        if row.get("date"):
            observed_dates.append(row["date"])
    if not observed_dates:
        return [], {"d1": None, "d7": None, "d14": None, "cohorts": 0}
    latest_active = date.fromisoformat(max(observed_dates))

    parsed_cohorts: list[tuple[date, int, dict[int, int]]] = []
    for c in cohorts:
        dl_str = c.get("download_date")
        if not dl_str or dl_str == "unknown":
            continue
        try:
            dl = date.fromisoformat(dl_str)
        except ValueError:
            continue
        offsets: dict[int, int] = {}
        for row in c.get("days") or []:
            d_str = row.get("date")
            if not d_str:
                continue
            try:
                off = (date.fromisoformat(d_str) - dl).days
            except ValueError:
                continue
            if off >= 0:
                offsets[off] = int(row.get("devices_sum") or 0)
        d0 = offsets.get(0, 0)
        if d0 <= 0:
            continue
        parsed_cohorts.append((dl, d0, offsets))

    curve: list[dict] = []
    by_day: dict[int, float] = {}
    for k in range(1, 29):
        d0_total = 0
        retained = 0
        n_cohorts = 0
        for dl, d0, offsets in parsed_cohorts:
            if dl + timedelta(days=k) <= latest_active:
                d0_total += d0
                retained += offsets.get(k, 0)
                n_cohorts += 1
        if d0_total >= 5 and n_cohorts > 0:
            val = min(100.0, round(retained / d0_total * 100, 1))
            curve.append({
                "day": k,
                "value": val,
                "cohorts": n_cohorts,
                "devices": d0_total,
            })
            by_day[k] = val

    return curve, {
        "d1": by_day.get(1),
        "d7": by_day.get(7),
        "d14": by_day.get(14),
        "cohorts": len(parsed_cohorts),
    }


def _crashes_by_version(analytics: dict) -> dict[str, int]:
    """按版本汇总近 90 天的真实崩溃次数（App Crashes 报告，opt-in 口径）。"""
    by_day = (analytics or {}).get("crash_days_by_version") or {}
    valid_days = [d for d in by_day if isinstance(d, str)]
    if not valid_days:
        return {}
    hi = max(valid_days)
    try:
        lo = (date.fromisoformat(hi) - timedelta(days=89)).isoformat()
    except ValueError:
        lo = ""
    totals: dict[str, int] = {}
    for day, counts in by_day.items():
        if not isinstance(day, str) or (lo and day < lo) or not isinstance(counts, dict):
            continue
        for version, count in counts.items():
            if isinstance(count, (int, float)) and count > 0:
                totals[version] = totals.get(version, 0) + int(count)
    return dict(sorted(totals.items(), key=lambda kv: (-kv[1], kv[0])))


def _engagement(analytics: dict | None = None,
                sessions_period: dict | None = None,
                optin_rate: float | None = None,
                retention_summary: dict | None = None) -> dict:
    """活跃度：100% 实测 DAU / WAU / MAU / 同月粘性 / 留存摘要。

    苹果只统计同意分享数据的用户的活跃设备。DAU 取 active_aging 近 90 天日均，
    WAU / MAU 取 App_Sessions_Standard 周期粒度（WEEKLY / MONTHLY）实例；
    粘性（DAU / MAU）仅在 MAU 所属自然月具备 ≥20 天日均样本时按同月口径计算，
    绝不跨月相除。
    """
    aging = (analytics or {}).get("active_aging") or []

    def _aging_total(row: dict) -> float:
        return sum(v for k, v in row.items() if k != "date" and isinstance(v, (int, float)))

    dau = None
    dau_source = None
    if aging:
        recent = aging[-90:]
        sums = [_aging_total(r) for r in recent]
        if sums:
            dau = round(sum(sums) / len(sums), 1)
            dau_source = "api"

    sp = sessions_period or {}
    wau_series = sp.get("weekly") or []
    wau_optin = wau_series[-1].get("unique_devices") if wau_series else None
    wau_period = wau_series[-1].get("period_start") if wau_series else None

    mau_series = sp.get("monthly") or []
    mau_optin = mau_series[-1].get("unique_devices") if mau_series else None
    mau_period = mau_series[-1].get("period_start") if mau_series else None

    stickiness = None
    stickiness_month = None
    if mau_optin and mau_optin > 0 and isinstance(mau_period, str) and len(mau_period) >= 7:
        ym = mau_period[:7]
        same_month_sums = [
            _aging_total(r) for r in aging
            if isinstance(r.get("date"), str) and r["date"].startswith(ym)
        ]
        if len(same_month_sums) >= 20:
            same_month_dau = sum(same_month_sums) / len(same_month_sums)
            stickiness = round(same_month_dau / mau_optin * 100, 1)
            stickiness_month = ym

    by_territory = [
        {"name": _country_name(str(item.get("name") or "")), "value": item.get("value")}
        for item in ((analytics or {}).get("active_by_territory_90d") or [])
        if isinstance(item, dict) and item.get("name") and item.get("value") is not None
    ]

    ret = retention_summary or {}
    rate_txt = (f"覆盖率约 {optin_rate * 100:.0f}%（App Opt In 报告实测）"
                if optin_rate else "覆盖率暂未取得")
    has_live = dau_source == "api" or wau_optin is not None or mau_optin is not None
    return {
        "dau_optin": dau,
        "dau_source": dau_source,
        "wau_optin": wau_optin,
        "wau_period": wau_period,
        "wau_series": wau_series,
        "mau_optin": mau_optin,
        "mau_period": mau_period,
        "mau_series": mau_series,
        "optin_rate_pct": round(optin_rate * 100, 1) if optin_rate else None,
        "stickiness_pct": stickiness,
        "stickiness_month": stickiness_month,
        "by_territory": by_territory,
        "retention_d1": ret.get("d1"),
        "retention_d7": ret.get("d7"),
        "retention_d14": ret.get("d14"),
        "retention_cohorts": ret.get("cohorts", 0),
        "sessions_daily": (analytics or {}).get("sessions_daily") or [],
        "real_mau_estimate": None,
        "source": "api" if has_live else None,
        "note": f"仅统计同意分享数据的用户（opt-in），{rate_txt}；粘性与留存等比值不受抽样影响",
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
        ("Android", "reviews", "评论同步", play_reviews_latest, "GCS / Reviews API"),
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


def _apple_subscriptions(S: StateReader, app_apple_id: str) -> dict:
    """从账号级订阅状态投影单个 App 的日存量、订阅事件与最新产品明细。"""
    store = S.conn("apple", "subscriptions", {}) or {}
    daily: list[dict] = []
    events: list[dict] = []
    latest_products: list[dict] = []
    if app_apple_id:
        raw_days = store.get("days") or {}
        for day in sorted(raw_days):
            entry = raw_days.get(day)
            if not isinstance(entry, dict) or entry.get("_empty"):
                continue
            app = entry.get(app_apple_id)
            if not isinstance(app, dict):
                continue
            daily.append({
                "date": day,
                "active_paid": int(app.get("active_paid") or 0),
                "free_trial": int(app.get("free_trial") or 0),
                "grace_period": int(app.get("grace_period") or 0),
                "billing_retry": int(app.get("billing_retry") or 0),
            })
            latest_products = list(app.get("products") or [])
        raw_events = store.get("events") or {}
        for day in sorted(raw_events):
            entry = raw_events.get(day)
            if not isinstance(entry, dict) or entry.get("_empty"):
                continue
            app = entry.get(app_apple_id)
            if not isinstance(app, dict):
                continue
            events.append({
                "date": day,
                "subscribe": int(app.get("subscribe") or 0),
                "trial_start": int(app.get("trial_start") or 0),
                "trial_convert": int(app.get("trial_convert") or 0),
                "renew": int(app.get("renew") or 0),
                "cancel": int(app.get("cancel") or 0),
                "refund": int(app.get("refund") or 0),
            })
    return {
        "permission_denied": bool(store.get("permission_denied")),
        "daily": daily,
        "events": events,
        "products": latest_products,
        "updated_at": store.get("_updated_at"),
    }


def _apple_finance(S: StateReader, app_apple_id: str) -> dict:
    """从账号级月度财务结算投影单个 App 的分币种月度记录。"""
    store = S.conn("apple", "finance_monthly", {}) or {}
    months_out: list[dict] = []
    if app_apple_id:
        raw_months = store.get("months") or {}
        for month in sorted(raw_months):
            entry = raw_months.get(month)
            if not isinstance(entry, dict) or entry.get("_empty"):
                continue
            items = entry.get(app_apple_id)
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                months_out.append({
                    "month": month,
                    "currency": str(item.get("currency") or ""),
                    "units": int(item.get("units") or 0),
                    "proceeds": float(item.get("proceeds") or 0.0),
                    "period_start": item.get("period_start"),
                    "period_end": item.get("period_end"),
                })
    return {
        "permission_denied": bool(store.get("permission_denied")),
        "months": months_out,
        "updated_at": store.get("_updated_at"),
    }


def _apple_diagnostics(S: StateReader) -> dict:
    """读取目标级 Xcode 性能/功耗指标与诊断签名。"""
    store = S.target("apple", "diagnostics", {}) or {}
    return {
        "permission_denied": bool(store.get("permission_denied")),
        "metrics": list(store.get("metrics") or []),
        "signatures": list(store.get("signatures") or []),
        "updated_at": store.get("_updated_at"),
    }


def _apple_subscriber_cohorts(S: StateReader, app_apple_id: str) -> dict:
    """从账号级订阅者留存状态投影单个 App 的队列留存与优惠码兑换。"""
    store = S.conn("apple", "subscriber_cohorts", {}) or {}
    if not isinstance(store, dict):
        store = {}
    apps = store.get("apps")
    app_entry = apps.get(app_apple_id) if (app_apple_id and isinstance(apps, dict)) else None
    if not isinstance(app_entry, dict):
        app_entry = {}
    return {
        "permission_denied": bool(store.get("permission_denied")),
        "cohorts": list(app_entry.get("cohorts") or []),
        "offer_codes": list(app_entry.get("offer_codes") or []),
        "total_subscribers": int(app_entry.get("total_subscribers") or 0),
        "paid_subscribers": int(app_entry.get("paid_subscribers") or 0),
        "updated_at": store.get("_updated_at"),
    }


def _storefront_experiments(S: StateReader) -> dict:
    """读取目标级 App Store 商店实验元数据（CPP / PPO / In-App Events）。"""
    store = S.target("apple", "storefront_experiments", {}) or {}
    if not isinstance(store, dict):
        store = {}
    return {
        "permission_denied": bool(store.get("permission_denied")),
        "custom_pages": list(store.get("custom_pages") or []),
        "experiments": list(store.get("experiments") or []),
        "app_events": list(store.get("app_events") or []),
        "updated_at": store.get("_updated_at"),
    }


def _aso_ranks(S: StateReader) -> dict:
    """读取目标级 ASO 榜单与关键词排名历史序列。"""
    store = S.target("apple", "aso_ranks", {}) or {}
    if not isinstance(store, dict):
        store = {}
    return {
        "countries": list(store.get("countries") or []),
        "keywords_config": list(store.get("keywords_config") or []),
        "keywords": dict(store.get("keywords") or {}),
        "charts": dict(store.get("charts") or {}),
        "updated_at": store.get("_updated_at"),
    }


def _play_tracks(S: StateReader) -> dict:
    """读取 Google Play 各发布轨道与灰度放量比例。"""
    store = S.target("play", "tracks", {}) or {}
    if not isinstance(store, dict):
        store = {}
    return {
        "permission_denied": bool(store.get("permission_denied")),
        "tracks": list(store.get("tracks") or []),
        "updated_at": store.get("_updated_at"),
    }


def _play_traffic_by_country(play_series: dict) -> list[dict]:
    """Play 商店获客按国家/地区拆解，保留原国家码并本地化显示名。"""
    out: list[dict] = []
    for item in (play_series or {}).get("store_traffic_by_country") or []:
        if not isinstance(item, dict):
            continue
        raw_code = str(item.get("code") or item.get("name") or "").strip()
        if not raw_code:
            continue
        out.append({
            "code": raw_code,
            "name": _country_name(raw_code),
            "visitors": int(item.get("visitors") or 0),
            "acquisitions": int(item.get("acquisitions") or 0),
            "conversion_pct": item.get("conversion_pct"),
        })
    return out


def _clean_round(value: float, digits: int) -> float:
    rounded = round(value, digits)
    return 0.0 if rounded == 0 else rounded


def _reconcile_apple_revenue(purchases: dict, apple_finance: dict) -> list[dict]:
    """Compare confirmed USD purchase estimates to the actual fiscal settlement period."""
    daily_by_date: dict[date, dict] = {}
    for row in (purchases or {}).get("daily") or []:
        if not isinstance(row, dict):
            continue
        try:
            day = date.fromisoformat(row.get("date") or "")
        except (TypeError, ValueError):
            continue
        daily_by_date[day] = row

    finance_by_mc: dict[tuple[str, str], dict] = {}
    currencies_by_month: dict[str, set[str]] = {}
    for day in daily_by_date:
        currencies_by_month.setdefault(day.strftime("%Y-%m"), set()).add("USD")
    for item in (apple_finance or {}).get("months") or []:
        if not isinstance(item, dict):
            continue
        month = str(item.get("month") or "").strip()[:7]
        currency = str(item.get("currency") or "").strip().upper()
        try:
            date.fromisoformat(f"{month}-01")
        except ValueError:
            continue
        if not currency:
            continue
        try:
            start = date.fromisoformat(item.get("period_start") or "")
            end = date.fromisoformat(item.get("period_end") or "")
            bounds = (start, end) if start <= end else None
        except (TypeError, ValueError):
            bounds = None
        fin = finance_by_mc.setdefault((month, currency), {"units": 0, "proceeds": 0.0, "periods": set()})
        fin["units"] += int(item.get("units") or 0)
        fin["proceeds"] += float(item.get("proceeds") or 0)
        fin["periods"].add(bounds)
        currencies_by_month.setdefault(month, set()).add(currency)

    out = []
    for month in sorted(currencies_by_month, reverse=True)[:18]:
        for currency in sorted(currencies_by_month[month], key=lambda code: (code != "USD", code)):
            fin = finance_by_mc.get((month, currency))
            bounds = None
            if fin is None:
                start = date.fromisoformat(f"{month}-01")
                end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
                bounds = (start, end)
            elif len(fin["periods"]) == 1:
                bounds = next(iter(fin["periods"]))

            confirmed = []
            expected_days = None
            if currency == "USD" and bounds:
                start, end = bounds
                expected_days = (end - start).days + 1
                confirmed = [row for day, row in daily_by_date.items()
                             if (start <= day <= end and row.get("complete") is True
                                 and row.get("proceeds_usd") is not None)]
            est_sales = _purchase_total(confirmed, "sales_usd") if confirmed else None
            est_proceeds = _purchase_total(confirmed, "proceeds_usd") if confirmed else None
            est_refunds = _purchase_total(confirmed, "refunds") if confirmed else None
            settled = fin["proceeds"] if fin else None

            if currency != "USD":
                status = "different_currency"
            elif not fin:
                status = "awaiting_settlement"
            elif bounds is None:
                status = "missing_fiscal_period"
            elif len(confirmed) != expected_days or est_proceeds is None:
                status = "incomplete_estimates"
            else:
                status = "matched"
            variance = _clean_round(settled - est_proceeds, 2) if status == "matched" else None
            gap = (_clean_round((1 - est_proceeds / est_sales) * 100, 1)
                   if est_sales is not None and est_sales > 0 and est_proceeds is not None else None)
            out.append({
                "month": month, "currency": currency,
                "period_start": bounds[0].isoformat() if bounds else None,
                "period_end": bounds[1].isoformat() if bounds else None,
                "period_kind": "fiscal" if fin else "calendar",
                "comparison_status": status,
                "est_sales": est_sales, "est_proceeds": est_proceeds, "est_refunds": est_refunds,
                "settled_units": fin["units"] if fin else None,
                "settled_proceeds": _clean_round(settled, 2) if settled is not None else None,
                "gross_to_proceeds_gap_pct": gap, "variance": variance,
                "complete_days": len(confirmed), "expected_days": expected_days,
            })
    return out


def _reconcile_play_revenue(play_commerce: dict) -> list[dict]:
    """Monthly Play estimates and settlement by reported currency."""
    daily_mc: dict[tuple[str, str], dict] = {}
    month_refunds: dict[str, dict] = {}

    for row in (play_commerce or {}).get("daily") or []:
        if not isinstance(row, dict):
            continue
        day = row.get("date")
        if not isinstance(day, str) or len(day) < 7:
            continue
        ym = day[:7]

        if row.get("refunds") is not None:
            r_acc = month_refunds.setdefault(ym, {"refunds": 0})
            r_acc["refunds"] += int(row["refunds"])

        sales_map = row.get("sales_by_currency") or {}
        if not sales_map and row.get("sales_usd") is not None:
            sales_map = {"USD": row["sales_usd"]}
        if isinstance(sales_map, dict):
            for raw_cur, amt in sales_map.items():
                cur = str(raw_cur or "").strip().upper()
                if not cur or amt is None:
                    continue
                acc = daily_mc.setdefault(
                    (ym, cur),
                    {"est_sales": 0.0, "has_sales": False, "est_proceeds": 0.0, "has_proceeds": False},
                )
                acc["est_sales"] += float(amt)
                acc["has_sales"] = True

        proceeds_map = row.get("proceeds_by_currency") or {}
        if not proceeds_map and row.get("proceeds_usd") is not None:
            proceeds_map = {"USD": row["proceeds_usd"]}
        if isinstance(proceeds_map, dict):
            for raw_cur, amt in proceeds_map.items():
                cur = str(raw_cur or "").strip().upper()
                if not cur or amt is None:
                    continue
                acc = daily_mc.setdefault(
                    (ym, cur),
                    {"est_sales": 0.0, "has_sales": False, "est_proceeds": 0.0, "has_proceeds": False},
                )
                acc["est_proceeds"] += float(amt)
                acc["has_proceeds"] = True

    earnings_mc: dict[tuple[str, str], float] = {}
    for item in (play_commerce or {}).get("earnings_monthly") or []:
        if not isinstance(item, dict):
            continue
        ym = str(item.get("month") or "").strip()[:7]
        cur = str(item.get("currency") or "").strip().upper()
        amt = item.get("amount")
        if amt is None:
            amt = item.get("proceeds")
        if not ym or not cur or amt is None:
            continue
        earnings_mc[(ym, cur)] = earnings_mc.get((ym, cur), 0.0) + float(amt)

    currencies_by_month: dict[str, set[str]] = {}
    for ym, cur in daily_mc:
        currencies_by_month.setdefault(ym, set()).add(cur)
    for ym, cur in earnings_mc:
        currencies_by_month.setdefault(ym, set()).add(cur)

    rows_out: list[dict] = []
    for ym in sorted(currencies_by_month, reverse=True)[:18]:
        est_refunds = month_refunds[ym]["refunds"] if ym in month_refunds else None
        for cur in sorted(currencies_by_month[ym], key=lambda c: (0 if c == "USD" else 1, c)):
            acc = daily_mc.get((ym, cur))
            est_sales = acc["est_sales"] if (acc is not None and acc["has_sales"]) else None
            est_proceeds = acc["est_proceeds"] if (acc is not None and acc["has_proceeds"]) else None
            settled = earnings_mc.get((ym, cur))

            gross_to_proceeds_gap_pct = (
                _clean_round((1 - est_proceeds / est_sales) * 100, 1)
                if (est_sales is not None and est_sales > 0 and est_proceeds is not None)
                else None
            )
            variance = (
                _clean_round(settled - est_proceeds, 2)
                if (settled is not None and est_proceeds is not None)
                else None
            )

            rows_out.append({
                "month": ym,
                "currency": cur,
                "est_sales": _clean_round(est_sales, 2) if est_sales is not None else None,
                "est_proceeds": _clean_round(est_proceeds, 2) if est_proceeds is not None else None,
                "est_refunds": est_refunds,
                "settled_proceeds": _clean_round(settled, 2) if settled is not None else None,
                "gross_to_proceeds_gap_pct": gross_to_proceeds_gap_pct,
                "variance": variance,
            })
    return rows_out


def _play_vitals(S: StateReader) -> tuple[list[dict], list[dict], list[dict]]:
    """读取 Play vitals 日序列、异常问题清单与官方异常检测；兼容只存了原始 MetricSet 的旧状态。"""
    raw = S.target("play", "vitals", {}) or {}
    if not raw:
        return [], [], []
    if "vitals_daily" in raw and "error_issues" in raw and "vitals_anomalies" in raw:
        return (
            list(raw.get("vitals_daily") or []),
            list(raw.get("error_issues") or []),
            list(raw.get("vitals_anomalies") or []),
        )
    parsed = parse_vitals(raw)
    vitals_daily = parsed["vitals_daily"] if parsed["vitals_daily"] else list(raw.get("vitals_daily") or [])
    error_issues = parsed["error_issues"] if parsed["error_issues"] else list(raw.get("error_issues") or [])
    return vitals_daily, error_issues, parsed["vitals_anomalies"]


def _play_commerce(S: StateReader) -> dict:
    """读取 Play 批量销售、商品、月度结算、订阅与买家日序列。"""
    store = S.target("play", "commerce", {}) or {}
    return {
        "permission_denied": bool(store.get("permission_denied")),
        "daily": list(store.get("daily") or []),
        "products": list(store.get("products") or []),
        "earnings_monthly": list(store.get("earnings_monthly") or []),
        "subscriptions_daily": list(store.get("subscriptions_daily") or []),
        "buyers_daily": list(store.get("buyers_daily") or []),
        "subscriptions_by_country": list(store.get("subscriptions_by_country") or []),
        "updated_at": store.get("_updated_at"),
    }


def _github_traffic(S: StateReader, main_repo: str) -> dict:
    """主仓 GitHub 流量永久归档（views / clones / referrers / paths）。"""
    store = S.conn("github", "traffic", {}) or {}
    entry = store.get(main_repo) if isinstance(store, dict) and main_repo else None
    if not isinstance(entry, dict):
        return {
            "repo": main_repo or None,
            "status": None,
            "daily": [],
            "referrers": [],
            "paths": [],
            "views_14d": None,
            "views_14d_uniques": None,
            "clones_14d": None,
            "clones_14d_uniques": None,
            "updated_at": None,
        }
    raw_daily = entry.get("daily") or {}
    daily = [
        {
            "date": day,
            "views": int(vals.get("views") or 0),
            "views_uniques": int(vals.get("views_uniques") or 0),
            "clones": int(vals.get("clones") or 0),
            "clones_uniques": int(vals.get("clones_uniques") or 0),
        }
        for day, vals in sorted(raw_daily.items())
        if isinstance(vals, dict)
    ]
    return {
        "repo": main_repo,
        "status": entry.get("status"),
        "daily": daily,
        "referrers": list(entry.get("referrers") or []),
        "paths": list(entry.get("paths") or []),
        "views_14d": entry.get("views_14d"),
        "views_14d_uniques": entry.get("views_14d_uniques"),
        "clones_14d": entry.get("clones_14d"),
        "clones_14d_uniques": entry.get("clones_14d_uniques"),
        "updated_at": entry.get("updated_at"),
    }


def _platform_compare(daily: list[dict], global_rating: dict, play: dict, repos: dict,
                      main_repo_key: str, analytics: dict | None = None,
                      ps: dict | None = None, engagement: dict | None = None,
                      play_commerce: dict | None = None) -> list[dict]:
    """双平台并排（100% 实测，不含人工基线）。

    看板上绝大多数指标其实只有 iOS，不并排讲清楚很容易被当成全平台数据。
    Android 侧缺什么直接写在格子里，别留空让人猜。
    """
    listing = (play or {}).get("en-US") or (play or {}).get("zh-CN") or {}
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
    ios_cd = ((analytics or {}).get("crashes_daily") or [])[-90:]
    ios_crash = sum(x.get("crashes", 0) for x in ios_cd) if ios_cd else None
    main_repo = repos.get(main_repo_key) or {}
    ios_lifetime = sum(d["value"] for d in daily) if daily else None
    ios_30 = sum(d["value"] for d in daily[-30:]) if daily else None

    eng = engagement or {}
    dau_optin, mau_optin = eng.get("dau_optin"), eng.get("mau_optin")
    if dau_optin is not None and mau_optin is not None:
        ios_active_txt = f"日均 {dau_optin:g} / 月活 {mau_optin:,}（opt-in）"
    elif dau_optin is not None:
        ios_active_txt = f"日均 {dau_optin:g}（opt-in）"
    elif mau_optin is not None:
        ios_active_txt = f"月活 {mau_optin:,}（opt-in）"
    else:
        ios_active_txt = "仅 opt-in 抽样，暂缺数据"

    disc30 = ((analytics or {}).get("discovery_daily") or [])[-30:]
    ios_imp30 = sum(x.get("impressions", 0) for x in disc30)
    ios_pv30 = sum(x.get("page_views", 0) for x in disc30)
    ios_funnel_txt = (
        f"展示 {ios_imp30:,} → 浏览 {ios_pv30:,}"
        if ios_imp30 else "展示 → 页面浏览 → 下载（3 段）"
    )

    pu = (analytics or {}).get("purchases_daily") or []
    purchase_dates = {r["date"] for r in pu if r.get("date")}
    delivered = set((analytics or {}).get("purchases_complete_days", purchase_dates))
    ios_income_txt = "—"
    if purchase_dates or delivered:
        hi = max(purchase_dates | delivered)
        lo = (date.fromisoformat(hi) - timedelta(days=89)).isoformat()
        recent_pu = [r for r in pu if lo <= (r.get("date") or "") <= hi]
        ios_proceeds = _purchase_total(recent_pu, "proceeds_usd")
        if ios_proceeds is not None:
            ios_income_txt = f"${ios_proceeds:,.2f} USD"

    play_income = _play_income_90d(play_commerce)
    if play_income:
        by_ccy = play_income["by_currency"]
        if len(by_ccy) == 1 and "USD" in by_ccy:
            and_income_txt = f"${by_ccy['USD']:,.2f} USD"
        else:
            and_income_txt = " / ".join(f"{amt:,.2f} {ccy}" for ccy, amt in by_ccy.items())
    elif (play_commerce or {}).get("permission_denied"):
        and_income_txt = "无财务权限"
    else:
        and_income_txt = "—"

    return [
        {"metric": "累计下载 / 安装",
         "ios": f"{ios_lifetime:,}" if ios_lifetime else "—",
         "android": listing.get("installs_text") or "—",
         "note": "Play 只公开安装量档位；精确值需要 GCS 批量报告"},
        {"metric": "近 30 天下载 / 安装",
         "ios": f"{ios_30:,}" if ios_30 is not None else "—",
         "android": f"{and_30:,}" if and_30 is not None else "缺数据",
         "note": "两边都是各自商店口径；安卓不含 GitHub 直装"},
        {"metric": "活跃设备",
         "ios": ios_active_txt,
         "android": f"{and_active:,}" if and_active else "缺数据",
         "note": "iOS 仅统计同意分享数据的设备（opt-in）；Play 直接给全量活跃设备数"},
        {"metric": "评分",
         "ios": f"{global_rating.get('weighted_avg')} ★（{global_rating.get('total_count')} 个）"
                if global_rating.get("weighted_avg") else "—",
         "android": f"{listing.get('rating')} ★（{listing.get('ratings_total')} 个）"
                    if listing.get("rating") else "—",
         "note": "两边都是全地区口径"},
        {"metric": "曝光 / 转化漏斗",
         "ios": ios_funnel_txt,
         "android": (f"页面访问 {and_visits:,} → 转化 {and_acq:,}（{and_cvr:.0f}%）"
                     if and_visits else "缺数据"),
         "note": "近 30 天。iOS 多一段「展示」（含搜索结果里被看到但没点进去的），"
                 "Play 的漏斗从进入商店页才开始，所以两边的转化率分母不同，不能直接比"},
        {"metric": "崩溃",
         "ios": (f"近 {len(ios_cd)} 天 {ios_crash:,} 次（opt-in）"
                 if ios_crash is not None else "缺数据"),
         "android": (f"近 90 天 {and_crash:,} 次 · 峰值率 {and_crash_peak}%"
                     if and_crash is not None else "缺数据"),
         "note": "iOS 次数来自 App Crashes 报告（仅 opt-in 设备）；"
                 "安卓次数来自 GCS 批量报告，峰值率的分母是活跃设备"},
        {"metric": "近 90 天收入",
         "ios": ios_income_txt,
         "android": and_income_txt,
         "note": "iOS 来自 App Store Purchases 报告（USD）；Play 来自 GCS 销售报告（按商户结算币种）"},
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
                                 "observed_timestamp": created,
                                 "phased_release": row.get("phased_release")}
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
    reviews_state = S.target("apple", "reviews", {}) or {}
    reviews = reviews_state.get("reviews") or {}
    reviews_waiting = bool(reviews_state.get("_updated_at")) or "reviews" in reviews_state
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

    play_vitals_called = (
        any(k.endswith("MetricSet") for k in play_vitals)
        or bool(play_vitals.get("_updated_at"))
    )
    play_vitals_rows = (
        len(play_vitals.get("vitals_daily") or [])
        or sum(
            len((v or {}).get("rows") or [])
            for k, v in play_vitals.items() if k.endswith("MetricSet")
        )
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
            bool(reviews),
            reviews_waiting,
            f"{len(reviews)} 条已入库",
            "评论已检查，暂未收到评论",
            "需要 App Store Connect API 密钥",
            hint="暂无评论" if reviews_waiting else None),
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


def _direct_install_series(main_repo: dict, today: date) -> list[dict]:
    """Observed APK downloads for feature releases with asset-level coverage."""
    timeline = main_repo.get("release_timeline") or []
    feature = [
        {"tag": r["tag"], "date": r["published_at"], "downloads": r.get("apk_downloads")}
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
            "mature": days_live >= 7 and i + 1 < len(feature) and r["downloads"] is not None,
        })
    return out


def _android_reach(repos: dict, play: dict, main_repo_key: str, today: date) -> dict:
    """Show Play device coverage and GitHub APK distribution as separate observations."""
    main = repos.get(main_repo_key) or {}
    series = _direct_install_series(main, today)
    recent = [row for row in reversed(series) if row["mature"]][:5]
    observations = sorted(row["downloads"] for row in recent)
    middle = len(observations) // 2
    median = None
    if observations:
        median = observations[middle] if len(observations) % 2 else (observations[middle - 1] + observations[middle]) / 2

    listing = (play or {}).get("en-US") or (play or {}).get("zh-CN") or {}
    return {
        "github_apk_median": median,
        "github_feature_releases": [
            {"tag": r["tag"], "date": r["date"], "downloads": r["downloads"]} for r in recent
        ],
        "github_direct_series": series,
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
    """构建一个 App 的完整看板载荷（100% 实测数据，不含人工基线）。"""
    today = as_of or datetime.now(timezone.utc).date()

    app_id = S.apple_id
    app_key = S.app.key
    main_repo_key = S.main_repo

    repos = S.conn("github", "repos", {})
    rating_store = S.target("apple", "ratings_summary", {})
    ratings = rating_store.get("latest", {})
    rating_days = [{"date": d, "rating": _ratings_global(app_key, snapshot)["weighted_avg"]}
                   for d, snapshot in (rating_store.get("history") or {}).items()]
    play_listing = S.target("play", "public_listing", {}).get("latest", {})
    play_series = S.target("play", "series", {})
    analytics = S.target("apple", "analytics_series", {})
    raw_sessions_period = S.target("apple", "sessions_period", {}) or {}
    sessions_period = {
        "weekly": list(raw_sessions_period.get("weekly") or []),
        "monthly": list(raw_sessions_period.get("monthly") or []),
        "updated_at": raw_sessions_period.get("_updated_at"),
    }
    apple_subscriptions = _apple_subscriptions(S, app_id)
    apple_subscriber_cohorts = _apple_subscriber_cohorts(S, app_id)
    apple_finance = _apple_finance(S, app_id)
    apple_diagnostics = _apple_diagnostics(S)
    storefront_experiments = _storefront_experiments(S)
    aso_ranks = _aso_ranks(S)
    purchases = _purchases(analytics)
    apple_reconciliation = _reconcile_apple_revenue(purchases, apple_finance)
    play_vitals_daily, play_error_issues, play_vitals_anomalies = _play_vitals(S)
    play_commerce = _play_commerce(S)
    play_tracks = _play_tracks(S)
    play_reconciliation = _reconcile_play_revenue(play_commerce)
    github_traffic = _github_traffic(S, main_repo_key)

    releases = _releases(S)
    daily = _daily_downloads(S, app_id)
    play_reviews = _play_reviews(S)
    freshness = _freshness(daily, analytics, play_series, repos.get("history") or {}, today,
                           play_reviews_latest=(S.target("play", "reviews", {}).get("_updated_at") or "")[:10] or None)

    platforms = {"iOS": app_id, "Android": S.play_package, "GitHub": main_repo_key}
    freshness = [r for r in freshness if platforms[r["platform"]]]
    feedback = review_items(S.target("apple", "reviews", {}), S.target("play", "reviews", {}))
    global_rating = _ratings_global(app_key, ratings)
    stars = ((repos.get("latest") or {}).get(main_repo_key) or {}).get("stars")

    disc = analytics.get("discovery_daily") or []
    dl_by_date = {d["date"]: d["value"] for d in daily}
    disc_aligned = [r for r in disc[-90:] if r.get("date") in dl_by_date]
    if disc_aligned:
        funnel = [
            {"stage": "展示次数", "value": sum(d.get("impressions", 0) for d in disc_aligned)},
            {"stage": "产品页浏览", "value": sum(d.get("page_views", 0) for d in disc_aligned)},
            {"stage": "首次下载", "value": sum(dl_by_date[d["date"]] for d in disc_aligned)},
        ]
    else:
        funnel = []

    retention, retention_summary = _live_retention(analytics)
    engagement = _engagement(
        analytics,
        sessions_period,
        _optin_rate_90d(analytics, today),
        retention_summary,
    )

    retrospective = retrospect(releases, daily, analytics, play_series, feedback, S.rollout_dates())
    payload = {
        "generated_at": now_iso(),
        "app": {
            "key": app_key,
            "name": S.app.name,
            "main_repo": main_repo_key,
            "apple_id": app_id,
            "play_package": S.play_package,
            "data_through": max(
                (r["latest"] for r in freshness if r["latest"] and not r["realtime"]),
                default=None,
            ),
            # 页头只放一个日期会掩盖平台差异，把最旧的那条也带上
            "data_through_oldest": min(
                (r["latest"] for r in freshness if r["latest"] and not r["realtime"]),
                default=None,
            ),
        },
        "source_status": _source_status(S, daily, repos.get("latest") or {}),
        "kpi": _kpis(main_repo_key, daily, repos.get("latest") or {},
                     global_rating, play_listing, analytics,
                     play_series.get("installs_daily") or [],
                     play_commerce),
        "daily_downloads": daily,
        "monthly_downloads": _monthly_downloads(S, app_id, daily),
        "funnel": [f for f in funnel if f["value"] is not None],
        "acquisition": _acquisition(analytics, daily),
        "territories": _territories(S),
        "referrers": _referrers(analytics.get("referrer_daily") or []),
        "star_history": _star_history(S, main_repo_key),
        "github_traffic": github_traffic,
        "purchases": purchases,
        "apple_subscriptions": apple_subscriptions,
        "apple_subscriber_cohorts": apple_subscriber_cohorts,
        "apple_finance": apple_finance,
        "apple_reconciliation": apple_reconciliation,
        "apple_diagnostics": apple_diagnostics,
        "discovery_campaigns": analytics.get("discovery_campaigns") or [],
        "preorder_daily": analytics.get("preorder_daily") or [],
        "storefront_experiments": storefront_experiments,
        "aso_ranks": aso_ranks,
        "play_rating_dims": play_series.get("rating_dimensions") or {},
        "play_reviews": play_reviews,
        "play_vitals_daily": play_vitals_daily,
        "play_error_issues": play_error_issues,
        "play_vitals_anomalies": play_vitals_anomalies,
        "play_tracks": play_tracks,
        "play_commerce": play_commerce,
        "play_reconciliation": play_reconciliation,
        "retention": retention,
        "ratings_global": global_rating,
        "summary": summary(daily, analytics, play_series, feedback, freshness, today,
                           stars, global_rating, rating_days),
        "retrospective": retrospective,
        "ratings": {
            "by_country": ratings,
            "play": play_listing,
        },
        "reviews": _reviews(S),
        "github": {"latest": repos.get("latest") or {}, "stars_history": _stars_history(S, repos)},
        "coverage": S.conn("apple", "coverage", {}),
        "freshness": freshness,
        "platform_compare": _platform_compare(daily, global_rating, play_listing,
                                              repos.get("latest") or {}, main_repo_key,
                                              analytics, play_series, engagement,
                                              play_commerce),
        "android_reach": _android_reach(repos.get("latest") or {}, play_listing,
                                        main_repo_key, today),
        "releases": releases,
        "sessions_daily": analytics.get("sessions_daily") or [],
        "sessions_weekly": bucket_series(analytics.get("sessions_daily") or [], "sessions"),
        "sessions_monthly": bucket_series(analytics.get("sessions_daily") or [], "sessions", "month"),
        "sessions_period": sessions_period,
        "install_delete_daily": analytics.get("install_delete_daily") or [],
        "install_perf_daily": analytics.get("install_perf_daily") or [],
        "web_preview_daily": analytics.get("web_preview_daily") or [],
        "web_preview_dims": analytics.get("web_preview_dims") or {"device": [], "browser": []},
        "install_channels": analytics.get("install_channels") or [],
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
        "play_traffic_by_country": _play_traffic_by_country(play_series),
        "play_dimensions": play_series.get("install_dimensions") or {},
        "play_dimension_date": play_series.get("dimension_snapshot_date"),
        "play_version_adoption": play_series.get("version_adoption_daily") or [],
        "play_version_top": play_series.get("version_adoption_top") or [],
        "weekly_downloads": _weekly(daily),
        "moving_average_7d": _moving_average(daily),
        "period_compare": _period_compare(daily),
        "release_impact": _release_impact(retrospective),
        "crashes_daily": analytics.get("crashes_daily") or [],
        "crashes_by_version": _crashes_by_version(analytics),
        "engagement": engagement,
    }
    def configured(label):
        if label.startswith("苹果"):
            return app_id
        if label.startswith("Play"):
            return S.play_package
        return main_repo_key

    payload["source_status"] = {k: v for k, v in payload["source_status"].items() if configured(k)}
    return payload
