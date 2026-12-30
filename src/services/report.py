"""周报 / 月报：聚合、环比、趋势、建议。

口径与看板一脉相承，几条铁律：
  · 周期 = 已完结的自然周（周一~周日）/ 自然月；进行中的周期不出报告
  · 覆盖不全必须标出来（coverage），不许把 5 天数据当 7 天说
  · Play 的批量报告滞后半个月——报告用「截至可用日期的等长窗口」，并明确标注，
    绝不假装它覆盖了本周期；趋势里没覆盖到的窗口直接不画（画 0 会被读成暴跌）
  · 建议（insights）全部由规则从数字推出来，每条都带数据；给不出就不给，不凑数
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import App
from .dashboard.build import _apple_subscriptions, _daily_downloads, _purchase_total
from .dashboard.insights import days_since
from .dashboard.reader import StateReader

logger = logging.getLogger("appdials.report")

WEEKLY, MONTHLY = "weekly", "monthly"


def _translator(lang: str):
    """Keep the language local to each report, including concurrent deliveries."""
    def text(en: str, zh: str) -> str:
        return en if lang == "en" else zh

    return text


def _referrer_name(bundle: str, lang: str) -> str:
    t = _translator(lang)
    names = {
        "com.tencent.xin": t("WeChat", "微信"),
        "com.tencent.mm": t("WeChat", "微信"),
        "com.bot.doubao": t("Doubao", "豆包"),
        "com.github.stormbreaker.prod": "GitHub",
        "ph.telegra.Telegraph": "Telegram",
        "com.coolapk.app": t("Coolapk", "酷安"),
        "com.google.chrome.ios": "Chrome",
        "com.tuyafeng.Via": t("Via Browser", "Via 浏览器"),
        "com.apple.mobilesafari": "Safari",
        "com.tencent.mqq": "QQ",
    }
    return names.get(bundle, bundle)


# ── 周期数学 ────────────────────────────────────────────────────────────


def _today_local() -> date:
    return datetime.now(ZoneInfo(get_settings().timezone)).date()


def period_range(cadence: str, key: str) -> tuple[date, date]:
    if cadence == WEEKLY:
        year, week = key.split("-W")
        start = date.fromisocalendar(int(year), int(week), 1)
        return start, start + timedelta(days=6)
    year, month = (int(x) for x in key.split("-"))
    start = date(year, month, 1)
    end = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1))
    return start, end


def period_key_for(cadence: str, day: date) -> str:
    if cadence == WEEKLY:
        iso = day.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"
    return f"{day.year:04d}-{day.month:02d}"


def prev_period_key(cadence: str, key: str) -> str:
    start, _ = period_range(cadence, key)
    return period_key_for(cadence, start - timedelta(days=1))


def last_completed_period(cadence: str, today: date | None = None) -> str:
    today = today or _today_local()
    if cadence == WEEKLY:
        last_sunday = today - timedelta(days=today.weekday() + 1)
        return period_key_for(WEEKLY, last_sunday)
    last_month_end = today.replace(day=1) - timedelta(days=1)
    return period_key_for(MONTHLY, last_month_end)


def recent_periods(cadence: str, n: int = 12, today: date | None = None) -> list[dict]:
    """最近 n 个已完结周期，新的在前。"""
    out = []
    key = last_completed_period(cadence, today)
    for _ in range(n):
        start, end = period_range(cadence, key)
        out.append({"key": key, "start": start.isoformat(), "end": end.isoformat()})
        key = prev_period_key(cadence, key)
    return out


# ── 窗口聚合 ────────────────────────────────────────────────────────────


def _win(rows: list[dict], field: str, start: date, end: date) -> tuple[int, int]:
    """[start, end] 内 field 求和 + 覆盖天数。coverage 是诚实性的关键：
    苹果滞后两天时，周日的数据周一才有——不标覆盖，环比就在拿 5 天比 7 天。"""
    total = 0
    dates = set()
    lo, hi = start.isoformat(), end.isoformat()
    for r in rows:
        d = r.get("date")
        if d and lo <= d <= hi and r.get(field) is not None:
            total += r[field]
            dates.add(d)
    return total, len(dates)


def _avg(rows: list[dict], field: str, start: date, end: date) -> tuple[float | None, int]:
    total, days = _win(rows, field, start, end)
    return (round(total / days, 1) if days else None), days


def _at(rows: list[dict], field: str, on_or_before: date):
    """<= 指定日的最新值（活跃设备这类存量指标用快照不用求和）。"""
    hi = on_or_before.isoformat()
    best = None
    for r in rows:
        d = r.get("date")
        if d and d <= hi:
            best = r
    return (best or {}).get(field)


def _delta_pct(cur, prev):
    if cur is None or not prev:
        return None
    return round((cur - prev) / prev * 100, 1)


def _row(label: str, value, prev, *, unit: str = "", note: str = "",
         coverage: str = "", absolute_delta: bool = False) -> dict:
    return {
        "label": label, "value": value, "prev": prev, "unit": unit,
        "delta_pct": (None if absolute_delta else _delta_pct(value, prev)),
        "delta_abs": ((round(value - prev, 2) if isinstance(value, float) or
                       isinstance(prev, float) else value - prev)
                      if absolute_delta and value is not None and prev is not None
                      else None),
        "note": note, "coverage": coverage,
    }


@dataclass(frozen=True)
class Coverage:
    """自然月长度可能不同。按指标判定两边是否到齐，保留局部实测值。"""
    current: int
    previous: int
    span: int
    prev_span: int
    lang: str = "zh"

    @property
    def complete(self) -> bool:
        return self.current == self.span and self.previous == self.prev_span

    def pair(self, value, prev) -> tuple:
        return (value, prev) if self.complete else (None, None)

    def row(self, label, value, prev, **options) -> dict:
        t = _translator(self.lang)
        missing = []
        if self.current < self.span:
            missing.append(t(f"{self.current}/{self.span} days", f"已覆盖 {self.current}/{self.span} 天"))
        if self.previous < self.prev_span:
            missing.append(t(f"Previous {self.previous}/{self.prev_span} days",
                             f"上期 {self.previous}/{self.prev_span} 天"))
        row = _row(label, value if self.current else None, prev if self.previous else None,
                   coverage=" · ".join(missing), **options)
        if not self.complete:
            row["delta_pct"] = row["delta_abs"] = None
        return row


def _aging_daily(rows: list[dict]) -> list[dict]:
    """活跃设备账龄报告 → 每日活跃设备总数（各账龄桶求和）。"""
    out = []
    for r in rows:
        d = r.get("date")
        vals = [v for k, v in r.items() if k != "date" and isinstance(v, (int, float))]
        if d and vals:
            out.append({"date": d, "active": sum(vals)})
    return out


def _pct_or_none(num, den) -> float | None:
    return round(num / den * 100, 1) if num is not None and den else None


def _period_unique_devices(entries: list[dict], ws: date, we: date, cadence: str) -> int | None:
    """Match a sessions_period weekly/monthly entry overlapping [ws, we]."""
    min_overlap = 4 if cadence == WEEKLY else 15
    best: tuple[int, date, int] | None = None
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        raw_start = entry.get("period_start")
        unique = entry.get("unique_devices")
        if not isinstance(raw_start, str) or unique is None or isinstance(unique, bool):
            continue
        try:
            ps = date.fromisoformat(raw_start[:10])
        except ValueError:
            continue
        if cadence == WEEKLY:
            pe = ps + timedelta(days=6)
        else:
            pe = date(ps.year + (ps.month == 12), ps.month % 12 + 1, 1) - timedelta(days=1)
        overlap = (min(we, pe) - max(ws, ps)).days + 1
        if overlap < min_overlap:
            continue
        candidate = (overlap, ps, int(unique))
        if best is None or candidate[:2] > best[:2]:
            best = candidate
    return best[2] if best is not None else None


def _play_row_usd(row: dict) -> float | None:
    by_ccy = row.get("proceeds_by_currency")
    if isinstance(by_ccy, dict) and by_ccy.get("USD") is not None:
        return float(by_ccy["USD"])
    if row.get("proceeds_usd") is not None:
        return float(row["proceeds_usd"])
    return None


def _github_traffic_daily(entry) -> list[dict]:
    if not isinstance(entry, dict):
        return []
    raw_daily = entry.get("daily") or {}
    if isinstance(raw_daily, dict):
        return [
            {"date": day,
             "views": int(vals.get("views") or 0),
             "clones": int(vals.get("clones") or 0)}
            for day, vals in sorted(raw_daily.items())
            if isinstance(vals, dict)
        ]
    if isinstance(raw_daily, list):
        return [
            {"date": r["date"],
             "views": int(r.get("views") or 0),
             "clones": int(r.get("clones") or 0)}
            for r in raw_daily
            if isinstance(r, dict) and r.get("date")
        ]
    return []


# ── 报告构建 ────────────────────────────────────────────────────────────


def _daily_comparison(source, rows, field, start, span, prev_start, prev_span):
    values = {r["date"]: r.get(field) for r in rows}

    def window(first, length):
        return [{"date": day, "value": values.get(day)} for day in days_since(first, length)]

    return {"source": source, "current": window(start, span),
            "previous": window(prev_start, prev_span)}


def build_report(db: Session, app: App, cadence: str, period: str, *,
                 include_daily: bool = False, lang: str = "zh") -> dict:
    t = _translator(lang)
    S = StateReader(db, app)
    start, end = period_range(cadence, period)
    prev_key = prev_period_key(cadence, period)
    p_start, p_end = period_range(cadence, prev_key)
    span = (end - start).days + 1

    prev_span = (p_end - p_start).days + 1

    def coverage(rows, field):
        return Coverage(_win(rows, field, start, end)[1], _win(rows, field, p_start, p_end)[1],
                        span, prev_span, lang)

    daily = _daily_downloads(S, S.apple_id)                       # iOS 每日下载/更新
    analytics = S.target("apple", "analytics_series", {}) or {}
    ide = analytics.get("install_delete_daily") or []
    sessions = analytics.get("sessions_daily") or []
    disc = analytics.get("discovery_daily") or []
    dtype = analytics.get("download_type_daily") or []
    opt_in = analytics.get("opt_in_daily") or []
    purchases = analytics.get("purchases_daily") or []
    referrers = analytics.get("referrer_daily") or []
    inst_perf = analytics.get("install_perf_daily") or []
    web_prev = analytics.get("web_preview_daily") or []
    aging = _aging_daily(analytics.get("active_aging") or [])
    play = S.target("play", "series", {}) or {}
    p_installs = play.get("installs_daily") or []
    p_crashes = play.get("crashes_daily") or []
    p_traffic = play.get("store_traffic_daily") or []
    p_ratings = play.get("ratings_daily") or []
    repos_hist = (S.conn("github", "repos", {}) or {}).get("history") or {}
    ratings_hist = (S.target("apple", "ratings_summary", {}) or {}).get("history") or {}
    reviews_all = (S.target("apple", "reviews", {}) or {}).get("reviews") or {}

    downloads = coverage(daily, "value")
    installs = coverage(ide, "install")
    activity = coverage(aging, "active")
    usage = coverage(sessions, "sessions")
    exposure = coverage(disc, "impressions")
    performance = coverage(inst_perf, "success")
    pages = coverage(disc, "page_views")
    sections: list[dict] = []

    # ── iOS 下载与更新 ──
    dl, dl_d = _win(daily, "value", start, end)
    dl_p, _d = _win(daily, "value", p_start, p_end)
    # Legacy caches may have no Sales and Trends product codes. Use the
    # Analytics fallback only when Sales redownloads are wholly unavailable.
    sales_redownloads = [r for r in daily if r.get("redownloads") is not None]
    if sales_redownloads:
        redownloads, redownload_key = sales_redownloads, "redownloads"
    else:
        redownloads, redownload_key = dtype, "Redownload"
    redl, _ = _win(redownloads, redownload_key, start, end)
    redl_p, _ = _win(redownloads, redownload_key, p_start, p_end)
    up, _d3 = _win(daily, "updates", start, end)
    up_p, _d4 = _win(daily, "updates", p_start, p_end)
    sections.append({"key": "ios_downloads", "title": t("iOS · Downloads and updates", "iOS · 下载与更新"), "source": "ios", "note": "", "rows": [
        downloads.row(t("First-time downloads", "首次下载"), dl, dl_p),
        coverage(redownloads, redownload_key).row(t("Redownloads", "重新下载"), redl, redl_p,
                                          note=t("Returning users", "老用户回流装回来")),
        downloads.row(t("Updates", "更新次数"), up, up_p,
                      note=t("Often peaks after a release.", "存量用户换版速度，发版周会冲高")),
    ]})

    # ── iOS 安装与卸载 ──
    inst, inst_d = _win(ide, "install", start, end)
    inst_p, _d = _win(ide, "install", p_start, p_end)
    reinst, _d1 = _win(ide, "reinstall", start, end)
    reinst_p, _d2 = _win(ide, "reinstall", p_start, p_end)
    dele, _d3 = _win(ide, "delete", start, end)
    dele_p, _d4 = _win(ide, "delete", p_start, p_end)
    net, net_p = inst - dele, inst_p - dele_p
    # 装不上的人在商店侧完全不体现——是唯一能看见这段流失的地方
    ok_now, _d5 = _win(inst_perf, "success", start, end)
    fail_now, _d6 = _win(inst_perf, "failure", start, end)
    ok_p, _d7 = _win(inst_perf, "success", p_start, p_end)
    fail_p, _d8 = _win(inst_perf, "failure", p_start, p_end)
    sections.append({"key": "ios_installs", "title": t("iOS · Installs and deletions", "iOS · 安装与卸载"), "source": "ios",
                     "note": t("Only devices that share analytics contribute to these counts. "
                               "Check the opt-in rate under Activity before comparing periods.",
                               "仅统计同意共享数据的设备。比较不同周期时，请同时查看「活跃与使用」里的数据覆盖率。"),
                     "rows": [
        installs.row(t("Installs", "安装"), inst, inst_p, note=t("Excludes updates", "不含更新")),
        installs.row(t("Reinstalls", "重装"), reinst, reinst_p, note=t("From redownloads", "其中回流重装（Redownload）")),
        installs.row(t("Deletions", "卸载"), dele, dele_p),
        installs.row(t("Net installs", "净增"), net, net_p, absolute_delta=True),
        performance.row(t("Install failure rate", "安装失败率"), _pct_or_none(fail_now, ok_now + fail_now),
             _pct_or_none(fail_p, ok_p + fail_p), unit="%", absolute_delta=True,
             note=t(f"{fail_now} failed attempts out of {ok_now + fail_now}",
                    f"本期失败 {fail_now} / 总 {ok_now + fail_now}")),
    ]})

    # ── iOS 活跃与使用 ──
    act, act_d = _avg(aging, "active", start, end)
    act_p, _d0 = _avg(aging, "active", p_start, p_end)
    ses, ses_d = _win(sessions, "sessions", start, end)
    ses_p, _d = _win(sessions, "sessions", p_start, p_end)
    dur, _d2 = _win(sessions, "duration", start, end)

    # A rolling 90-day opt-in rate avoids week-to-week sampling noise.
    def _opt_rate(on_or_before: date) -> float | None:
        lo90 = (on_or_before - timedelta(days=89)).isoformat()
        hi90 = on_or_before.isoformat()
        d = o = 0
        for r in opt_in:
            day = r.get("date")
            if day and lo90 <= day <= hi90:
                d += r.get("downloading") or 0
                o += r.get("opting_in") or 0
        return round(o / d * 100, 1) if d else None

    cov_rate = _opt_rate(end)
    cov_rate_p = _opt_rate(p_end)
    # Summing weekly or monthly device counts across app versions can double-count users.
    activity_note = t("Includes only devices that share analytics.", "仅统计同意共享数据的设备。")
    if cov_rate is not None:
        activity_note = t(f"The 90-day opt-in rate is {cov_rate}%. For unique devices across the period, "
                          "check Usage in App Store Connect.",
                          f"近 90 天共享数据同意率为 {cov_rate}%。请在 App Store Connect 的「使用情况」查看周期去重活跃设备数。")
    activity_rows = [
        activity.row(t("Daily active devices", "日均活跃设备"), act, act_p,
                     note=t("Daily average across all install ages.", "安装账龄报告各桶合计的日均")),
        usage.row(t("Sessions", "会话数"), ses, ses_p),
        # duration 是苹果 App_Sessions 报告的 Total Session Duration，单位秒
        usage.row(t("Avg. session length", "场均时长"), round(dur / ses) if ses else None, None, unit=t(" s", " 秒")),
        _row(t("Opt-in rate", "数据覆盖率"), cov_rate, cov_rate_p, unit="%", absolute_delta=True,
             note=t("Changes in participation can affect activity trends.",
                    "同意共享数据的用户占比（近 90 天累计），其变化会影响活跃指标的环比。")),
    ]
    sessions_period = S.target("apple", "sessions_period", {}) or {}
    sp_entries = sessions_period.get("weekly" if cadence == WEEKLY else "monthly") or []
    period_active = _period_unique_devices(sp_entries, start, end, cadence)
    if period_active is not None:
        period_active_p = _period_unique_devices(sp_entries, p_start, p_end, cadence)
        if cadence == WEEKLY:
            activity_rows.append(_row(
                t("Weekly active devices (WAU)", "周活跃设备 (WAU)"),
                period_active, period_active_p,
                note=t("Opt-in unique devices from weekly session reports.",
                       "周粒度会话报告实测（仅 opt-in 设备）"),
            ))
        else:
            activity_rows.append(_row(
                t("Monthly active devices (MAU)", "月活跃设备 (MAU)"),
                period_active, period_active_p,
                note=t("Opt-in unique devices from monthly session reports.",
                       "月粒度会话报告实测（仅 opt-in 设备）"),
            ))
    sections.append({"key": "ios_activity", "title": t("iOS · Activity", "iOS · 活跃与使用"), "source": "ios",
                     "note": activity_note,
                     "rows": activity_rows})

    # ── iOS 商店曝光 ──
    imp, imp_d = _win(disc, "impressions", start, end)
    imp_p, _d = _win(disc, "impressions", p_start, p_end)
    tap, _d1 = _win(disc, "Tap", start, end)
    tap_p, _d2 = _win(disc, "Tap", p_start, p_end)
    pv, _d3 = _win(disc, "page_views", start, end)
    pv_p, _d4 = _win(disc, "page_views", p_start, p_end)
    impression_dates = {r["date"] for r in disc if r.get("impressions") is not None}
    conversion = coverage([r for r in daily if r["date"] in impression_dates], "value")
    cvr = _pct_or_none(dl, imp) if conversion.current == span else None
    cvr_p = _pct_or_none(dl_p, imp_p) if conversion.previous == prev_span else None
    wpv, _dw = _win(web_prev, "page_views", start, end)
    wpv_p, _dw2 = _win(web_prev, "page_views", p_start, p_end)
    sections.append({"key": "ios_visibility", "title": t("iOS · Store visibility", "iOS · 商店曝光"), "source": "ios", "note": "", "rows": [
        exposure.row(t("Impressions", "展示次数"), imp, imp_p),
        coverage(disc, "Tap").row(t("Taps", "点击"), tap, tap_p),
        pages.row(t("Product page views", "产品页浏览"), pv, pv_p),
        conversion.row(t("Conversion rate", "展示→下载转化率"), cvr, cvr_p, unit="%", absolute_delta=True,
                       note=t("First-time downloads ÷ impressions", "首次下载 ÷ 展示次数")),
        coverage(web_prev, "page_views").row(t("Web preview views", "网页版商店页"), wpv, wpv_p,
             note=t("Desktop and in-app browsers, counted separately.",
                    "桌面浏览器与 App 内嵌浏览器（微信等）看到的产品页，不在上面几行里")),
    ]})

    # ── 获客来源：口碑发生在哪个 App 里 ──
    def _ref_top(s: date, e: date) -> list[tuple[str, int]]:
        agg: dict[str, int] = {}
        lo, hi = s.isoformat(), e.isoformat()
        for r in referrers:
            d = r.get("date")
            if d and lo <= d <= hi:
                agg[r["source"]] = agg.get(r["source"], 0) + (r.get("downloads") or 0)
        return sorted(agg.items(), key=lambda kv: -kv[1])

    cur_ref, prev_ref = _ref_top(start, end), dict(_ref_top(p_start, p_end))
    if cur_ref or prev_ref:
        sections.append({"key": "ios_referrals", "title": t("iOS · App referrals", "iOS · 口碑来源"), "source": "ios",
                         "note": t("Downloads from links in other apps. Excludes App Store search.",
                                   "从别的 App 点链接进来的下载，商店搜索不在此列。"),
                         "rows": [
            _row(_referrer_name(name, lang), n, prev_ref.get(name))
            for name, n in cur_ref[:6]
        ] or [_row(t("No referrals this period", "本期无 App 引荐下载"), 0, None)]})

    # Purchases are sparse. Compare periods only if the underlying report
    # batches confirm every date, including days with a known zero.
    purchase_days = analytics.get("purchases_complete_days")
    if purchase_days is None:  # Legacy archives had no delivery metadata.
        purchase_days = [r["date"] for r in purchases if r.get("date")]
    delivered = [{"date": day, "value": True} for day in purchase_days]
    purchase_coverage = coverage(delivered, "value")
    first, last = start.isoformat(), end.isoformat()
    prev_first, prev_last = p_start.isoformat(), p_end.isoformat()
    historical_purchases = [r for r in purchases if r.get("date") and r["date"] <= last]
    current_purchases = [r for r in historical_purchases if r["date"] >= first]
    previous_purchases = [r for r in historical_purchases if prev_first <= r["date"] <= prev_last]

    def purchase_row(label, field, **options):
        current = _purchase_total(current_purchases, field)
        previous = _purchase_total(previous_purchases, field)
        row = purchase_coverage.row(label, current, previous, **options)
        if current_purchases:
            row["value"] = current
        if previous_purchases:
            row["prev"] = previous
        return row

    purchase_count = purchase_row(t("Purchases", "本期笔数"), "purchases")
    if historical_purchases or purchase_coverage.current or purchase_coverage.previous:
        sections.append({"key": "ios_purchases", "title": t("iOS · Purchases", "iOS · 购买收入"), "source": "ios",
                         "note": t("From App Store Connect purchase reports.", "来自 App Store Connect 购买报表。"),
                         "rows": [
            purchase_count,
            purchase_row(t("Developer proceeds", "开发者收益"), "proceeds_usd", unit=" USD", absolute_delta=True),
            _row(t("Purchases through this period", "截至本期期末的购买笔数"),
                 _purchase_total(historical_purchases, "purchases"), None),
            _row(t("Proceeds through this period", "截至本期期末的开发者收益"),
                 _purchase_total(historical_purchases, "proceeds_usd"), None, unit=" USD"),
        ]})

    # ── App Store 订阅（存量快照 + 周期订阅事件）──
    apple_subs = _apple_subscriptions(S, S.apple_id)
    sub_daily = apple_subs["daily"]
    sub_events = apple_subs["events"]
    if any(r["date"] <= last for r in sub_daily):
        sub_paid = _at(sub_daily, "active_paid", end)
        sub_paid_p = _at(sub_daily, "active_paid", p_end)
        sub_trial = _at(sub_daily, "free_trial", end)
        sub_trial_p = _at(sub_daily, "free_trial", p_end)
        sub_rows = [
            _row(t("Active paid subscriptions", "在订付费订阅"), sub_paid, sub_paid_p,
                 absolute_delta=True, note=t("Snapshot at period end.", "截至本期期末快照")),
            _row(t("Free trials", "试用中订阅"), sub_trial, sub_trial_p,
                 absolute_delta=True, note=t("Snapshot at period end.", "截至本期期末快照")),
        ]
        sub_ev_rows = [
            {"date": r["date"],
             "new_paid": (r.get("subscribe") or 0) + (r.get("trial_convert") or 0),
             "cancel": r.get("cancel") or 0}
            for r in sub_events
        ]
        new_paid_cur, ev_cur_d = _win(sub_ev_rows, "new_paid", start, end)
        new_paid_prev, ev_prev_d = _win(sub_ev_rows, "new_paid", p_start, p_end)
        cancel_cur, _ = _win(sub_ev_rows, "cancel", start, end)
        cancel_prev, _ = _win(sub_ev_rows, "cancel", p_start, p_end)
        if ev_cur_d or ev_prev_d:
            ev_cov = Coverage(ev_cur_d, ev_prev_d, span, prev_span, lang)
            sub_rows.extend([
                ev_cov.row(t("New paid subscriptions", "新增付费订阅"), new_paid_cur, new_paid_prev,
                           note=t("Direct subscriptions + trial conversions.", "直接订阅 + 试用转付费")),
                ev_cov.row(t("Cancellations", "取消订阅"), cancel_cur, cancel_prev),
            ])
        sections.append({
            "key": "ios_subscriptions",
            "title": t("App Store Subscriptions", "App Store 订阅"),
            "source": "ios",
            "note": t("From App Store Connect subscription reports.", "来自 App Store Connect 订阅报表。"),
            "rows": sub_rows,
        })

    # ── 口碑（评分快照差 + 本期新评论）──
    def _ratings_at(on_or_before: date) -> tuple[int | None, float | None]:
        """<= 指定日的最新快照 → (评分总数, 按国家计数加权的均分)。"""
        best = None
        hi = on_or_before.isoformat()
        for day in sorted(ratings_hist):
            if day <= hi:
                best = ratings_hist[day]
        if not best:
            return None, None
        per_country = (best.get(app.key) or {}).values()
        pairs = [(v.get("count") or 0, v.get("avg")) for v in per_country]
        total = sum(c for c, _a in pairs)
        weighted = (round(sum(c * a for c, a in pairs if a) / total, 2)
                    if total and any(a for _c, a in pairs) else None)
        return (total if pairs else None), weighted

    rt_end, avg_end = _ratings_at(end)
    rt_start, avg_start = _ratings_at(start - timedelta(days=1))
    new_ratings = (rt_end - rt_start) if rt_end is not None and rt_start is not None else None

    lo, hi = start.isoformat(), end.isoformat()
    in_window = [r for r in reviews_all.values()
                 if lo <= (r.get("created") or "")[:10] <= hi]
    new_reviews = len(in_window)
    new_bad = sum(1 for r in in_window if (r.get("rating") or 5) <= 2)
    rate_note = ""
    if rt_end is None and ratings_hist:
        rate_note = t(f"Daily ratings start on {min(ratings_hist)}. Earlier periods include only review counts.",
                      f"评分快照自 {min(ratings_hist)} 起每日积累，更早的周期只有评论数。")
    sections.append({"key": "ios_ratings", "title": t("iOS · Ratings and reviews", "口碑（iOS）"), "source": "ios", "note": rate_note, "rows": [
        _row(t("Total ratings", "累计评分数"), rt_end, rt_start, absolute_delta=True,
             note=t("Change since the start of this period.", "快照差 = 本期新增")),
        _row(t("Weighted rating", "加权均分"), avg_end, avg_start, absolute_delta=True),
        _row(t("New reviews", "新增评论"), new_reviews, None),
        _row(t("Reviews with 1–2 stars", "其中差评（≤2 星）"), new_bad, None),
    ]})

    # ── Android（滞后窗口，绝不假装覆盖本周期）──
    play_latest = max((r["date"] for r in p_installs if r.get("date")), default=None)
    play_note = ""
    play_install_rows: list[dict] = []
    play_store_rows: list[dict] = []
    play_crash_val = None
    play_active_delta = None
    play_dele = play_inst = None
    if play_latest:
        pl_end = min(end, date.fromisoformat(play_latest))
        pl_start = pl_end - timedelta(days=span - 1)
        ppl_end = pl_start - timedelta(days=1)
        ppl_start = pl_start - timedelta(days=span)
        def play_coverage(rows, field):
            return Coverage(_win(rows, field, pl_start, pl_end)[1],
                            _win(rows, field, ppl_start, ppl_end)[1], span, span, lang)

        play_installs = play_coverage(p_installs, "installs")
        traffic = play_coverage(p_traffic, "visitors")
        stability = play_coverage(p_crashes, "crashes")
        if pl_end < end:
            play_note = t(f"Play data is delayed. Comparing {span}-day periods ending {pl_end} and {ppl_end}.",
                          f"Google 批量报告滞后，以下为截至 {pl_end} 的等长窗口。")
        pi, _d = _win(p_installs, "installs", pl_start, pl_end)
        pi_p, _d2 = _win(p_installs, "installs", ppl_start, ppl_end)
        pu, _d3 = _win(p_installs, "uninstalls", pl_start, pl_end)
        pu_p, _d4 = _win(p_installs, "uninstalls", ppl_start, ppl_end)
        pg, _d5 = _win(p_installs, "upgrades", pl_start, pl_end)
        pg_p, _d6 = _win(p_installs, "upgrades", ppl_start, ppl_end)
        active = _at(p_installs, "active_devices", pl_end)
        active_p = _at(p_installs, "active_devices", ppl_end)
        active_row = play_coverage(p_installs, "active_devices").row(
            t("Active devices", "活跃设备"), active, active_p, absolute_delta=True,
            note=t("Includes devices with sideloaded installs.", "全量非抽样，含 GitHub 直装的设备"))
        play_install_rows = [
            play_installs.row(t("Store installs", "商店安装"), pi, pi_p),
            play_installs.row(t("Uninstalls", "卸载"), pu, pu_p),
            play_installs.row(t("Net installs", "净增"), pi - pu, pi_p - pu_p, absolute_delta=True),
            play_installs.row(t("Updates", "更新"), pg, pg_p),
            active_row,
        ]
        vis, _d7 = _win(p_traffic, "visitors", pl_start, pl_end)
        vis_p, _d8 = _win(p_traffic, "visitors", ppl_start, ppl_end)
        acq, _d9 = _win(p_traffic, "acquisitions", pl_start, pl_end)
        acq_p, _da = _win(p_traffic, "acquisitions", ppl_start, ppl_end)
        cr, _db = _win(p_crashes, "crashes", pl_start, pl_end)
        cr_p, _dc = _win(p_crashes, "crashes", ppl_start, ppl_end)
        anr, _dd = _win(p_crashes, "anrs", pl_start, pl_end)
        anr_p, _de = _win(p_crashes, "anrs", ppl_start, ppl_end)
        pavg = _at(p_ratings, "total_avg", pl_end)
        pavg_p = _at(p_ratings, "total_avg", ppl_end)
        play_store_rows = [
            traffic.row(t("Store visitors", "商店访客"), vis, vis_p),
            traffic.row(t("Visitor conversion", "访客→安装转化率"), _pct_or_none(acq, vis), _pct_or_none(acq_p, vis_p),
                 unit="%", absolute_delta=True),
            stability.row(t("Crashes", "崩溃次数"), cr, cr_p, absolute_delta=True),
            stability.row(t("ANRs", "ANR 次数"), anr, anr_p, absolute_delta=True),
            _row(t("Lifetime rating", "累计均分"), round(pavg, 2) if pavg else None,
                 round(pavg_p, 2) if pavg_p else None, absolute_delta=True),
        ]
        play_crash_val = cr if stability.current == span else None
        play_active_delta = active_row["delta_abs"]
        if play_installs.current == span:
            play_dele, play_inst = pu, pi
    sections.append({"key": "play_installs", "title": t("Android · Installs and activity", "Android · 安装与活跃"), "source": "play",
                     "note": play_note, "rows": play_install_rows})
    # Play 评论（GCS 全量，无滞后——评论是元数据不是统计报表，用真实周期窗口）
    p_reviews = list(((S.target("play", "reviews", {}) or {}).get("reviews") or {}).values())
    pr_win = [r for r in p_reviews
              if start.isoformat() <= (r.get("submitted") or "") <= end.isoformat()]
    pr_prev = [r for r in p_reviews
               if p_start.isoformat() <= (r.get("submitted") or "") <= p_end.isoformat()]
    play_new_bad = sum(1 for r in pr_win if (r.get("rating") or 5) <= 2)
    if p_reviews:
        play_store_rows.append(_row(t("New reviews", "新增评论"), len(pr_win), len(pr_prev),
                                    note=t("Uses the actual report dates.", "GCS 全量口径，无滞后")))
        play_store_rows.append(_row(t("Reviews with 1–2 stars", "其中差评（≤2 星）"), play_new_bad, None))
    sections.append({"key": "play_store", "title": t("Android · Store and stability", "Android · 商店与稳定"), "source": "play",
                     "note": play_note, "rows": play_store_rows})

    # ── Android 评分归因：哪个版本 / 机型 / 语言的口碑最差 ──
    # 这是快照排行不是时序，所以不给环比；Google 只给均分不给评分数，
    # 一个 1.0 背后可能只有一条差评——当排查线索用，别当结论。
    rate_dims = play.get("rating_dimensions") or {}
    dimension_labels = {"app_version": t("version", "版本"), "device": t("device", "机型"),
                        "language": t("language", "语言"), "country": t("country", "国家"),
                        "os_version": t("OS", "系统")}
    worst_rows = []
    worst_hint = None
    for dim, label in dimension_labels.items():
        rows_d = rate_dims.get(dim) or []
        if not rows_d:
            continue
        lo, hi = rows_d[0], rows_d[-1]          # parse 侧已按均分升序
        worst_rows.append(_row(t(f"Lowest-rated {label}", f"最低分{label}"), lo["avg"], None,
                               note=t(f"{lo['name']} · Highest {hi['name']} ({hi['avg']})",
                                      f"{lo['name']}（最高 {hi['name']} {hi['avg']}）")))
        if dim == "app_version" and lo["avg"] <= 2:
            worst_hint = lo["name"]
    if worst_rows:
        sections.append({"key": "play_breakdown", "title": t("Android · Rating breakdown", "Android · 评分归因"), "source": "play",
                         "note": t("A single rating can skew these averages. Check reviews in Play Console for context.",
                                   "Google 只给均分不给评分数，均分 1.0 可能只源自一条差评。请在 Play Console 查看评论原文。"),
                         "rows": worst_rows})

    # ── Google Play 收入与订阅 ──
    play_commerce = S.target("play", "commerce", {}) or {}
    pc_daily = play_commerce.get("daily") or []
    pc_subs = sorted(
        [r for r in (play_commerce.get("subscriptions_daily") or []) if isinstance(r, dict) and r.get("date")],
        key=lambda r: r["date"],
    )
    pc_cur = [r for r in pc_daily if isinstance(r, dict) and r.get("date") and first <= r["date"] <= last]
    pc_prev = [r for r in pc_daily if isinstance(r, dict) and r.get("date") and prev_first <= r["date"] <= prev_last]
    pc_subs_cur = [r for r in pc_subs if first <= r["date"] <= last]
    if pc_cur or pc_subs_cur:
        play_rev_rows: list[dict] = []
        if pc_cur:
            orders_cur = sum(int(r.get("orders") or 0) for r in pc_cur)
            orders_prev = sum(int(r.get("orders") or 0) for r in pc_prev) if pc_prev else None
            refunds_cur = sum(int(r.get("refunds") or 0) for r in pc_cur)
            refunds_prev = sum(int(r.get("refunds") or 0) for r in pc_prev) if pc_prev else None
            play_rev_rows.append(_row(t("Orders", "订单数"), orders_cur, orders_prev))
            play_rev_rows.append(_row(t("Refunds", "退款数"), refunds_cur, refunds_prev))
            usd_cur_vals = [v for r in pc_cur if (v := _play_row_usd(r)) is not None]
            usd_prev_vals = [v for r in pc_prev if (v := _play_row_usd(r)) is not None]
            if usd_cur_vals:
                has_non_usd = any(
                    str(ccy).upper() != "USD"
                    for r in pc_cur
                    for ccy, amt in (r.get("proceeds_by_currency") or {}).items()
                    if amt is not None
                )
                usd_note = (
                    t("USD transactions only; excludes other currencies.", "仅统计 USD 结算交易，不含其他币种。")
                    if has_non_usd else ""
                )
                play_rev_rows.append(_row(
                    t("USD Proceeds", "美元收益"),
                    round(sum(usd_cur_vals), 2),
                    round(sum(usd_prev_vals), 2) if usd_prev_vals else None,
                    unit=" USD", absolute_delta=True, note=usd_note,
                ))
        if pc_subs_cur:
            psub_cur = _at(pc_subs, "active", end)
            psub_prev = _at(pc_subs, "active", p_end)
            play_rev_rows.append(_row(
                t("Active subscriptions", "活跃订阅"), psub_cur, psub_prev,
                absolute_delta=True, note=t("Snapshot at period end.", "截至本期期末快照"),
            ))
        sections.append({
            "key": "play_revenue",
            "title": t("Google Play Revenue", "Google Play 收入"),
            "source": "play",
            "note": t("From Google Play sales and subscription reports.", "来自 Google Play 销售与订阅批量报告。"),
            "rows": play_rev_rows,
        })

    # ── GitHub ──
    def _repo_at(on_or_before: date, field: str):
        best = None
        hi2 = on_or_before.isoformat()
        for day in sorted(repos_hist):
            if day <= hi2 and S.main_repo in repos_hist[day]:
                best = repos_hist[day]
        if not best:
            return None
        return (best.get(S.main_repo) or {}).get(field)

    def _snap_row(label: str, field: str, note: str = "") -> dict:
        cur = _repo_at(end, field)
        prev = _repo_at(start - timedelta(days=1), field)
        return _row(label, cur, prev, absolute_delta=True, note=note)

    stars_row = _snap_row(t("Stars", "Star 累计"), "stars")
    rel_row = _snap_row(t("Release downloads", "Release 下载累计"), "release_downloads_total",
                        note=t("Downloads of release assets.", "Release 附件累计下载量"))
    gh_note = ""
    if stars_row["value"] is None and repos_hist:
        gh_note = t(f"GitHub snapshots start on {min(repos_hist)}. Earlier comparisons are unavailable.",
                    f"GitHub 快照自 {min(repos_hist)} 起每日积累，更早的周期没有对比基线。")
    gh_rows = [
        stars_row,
        _snap_row(t("Forks", "Fork 累计"), "forks"),
        rel_row,
        _snap_row(t("Open issues", "未关闭 issue"), "open_issues"),
    ]
    traffic_store = S.conn("github", "traffic", {}) or {}
    traffic_entry = traffic_store.get(S.main_repo) if isinstance(traffic_store, dict) and S.main_repo else None
    traffic_daily = _github_traffic_daily(traffic_entry)
    gh_views, gh_views_d = _win(traffic_daily, "views", start, end)
    gh_clones, gh_clones_d = _win(traffic_daily, "clones", start, end)
    if gh_views_d or gh_clones_d:
        gh_views_p, _ = _win(traffic_daily, "views", p_start, p_end)
        gh_clones_p, _ = _win(traffic_daily, "clones", p_start, p_end)
        gh_rows.append(coverage(traffic_daily, "views").row(t("Views", "仓库访问"), gh_views, gh_views_p))
        gh_rows.append(coverage(traffic_daily, "clones").row(t("Clones", "仓库克隆"), gh_clones, gh_clones_p))
    sections.append({"key": "github", "title": t("GitHub · Community and releases", "GitHub（社区 / 直装）"), "source": "github",
                     "note": gh_note, "rows": gh_rows})

    # ── 趋势：近 8 周 / 6 月 ──
    n_trend = 8 if cadence == WEEKLY else 6
    windows = list(reversed(recent_periods(cadence, n_trend,
                                           today=end + timedelta(days=1))))

    def trend(rows: list[dict], field: str, *, daily_avg: bool = False) -> list[dict]:
        out = []
        for w in windows:
            ws, we = date.fromisoformat(w["start"]), date.fromisoformat(w["end"])
            if daily_avg:
                v, _days = _avg(rows, field, ws, we)
            else:
                v, _days = _win(rows, field, ws, we)
            complete = _days == (we - ws).days + 1
            out.append({"period": w["key"], "value": v if complete else None})
        return out

    def trend_lagged(rows: list[dict], field: str, *, snapshot: bool = False) -> list[dict]:
        """Play 专用：只画数据完整覆盖的窗口——半截窗口画出来会被读成暴跌。"""
        if not play_latest:
            return []
        latest = date.fromisoformat(play_latest)
        out = []
        for w in windows:
            ws, we = date.fromisoformat(w["start"]), date.fromisoformat(w["end"])
            if we > latest:
                continue
            if snapshot:
                v = next((r.get(field) for r in rows if r["date"] == w["end"]), None)
            else:
                v, _days = _win(rows, field, ws, we)
                if _days < (we - ws).days + 1:
                    v = None
            out.append({"period": w["key"], "value": v})
        return out

    trends = [
        {"key": "downloads", "label": t("iOS downloads", "iOS 下载"), "series": trend(daily, "value")},
        {"key": "ios_active", "label": t("iOS daily active devices", "iOS 日均活跃"),
         "series": trend(aging, "active", daily_avg=True)},
        {"key": "sessions", "label": t("iOS sessions", "iOS 会话"), "series": trend(sessions, "sessions")},
        {"key": "installs", "label": t("iOS installs", "iOS 安装"), "series": trend(ide, "install")},
        {"key": "deletes", "label": t("iOS deletions", "iOS 卸载"), "series": trend(ide, "delete")},
        {"key": "impressions", "label": t("App Store impressions", "商店展示"), "series": trend(disc, "impressions")},
        {"key": "play_installs", "label": t("Play installs", "Play 安装"),
         "series": trend_lagged(p_installs, "installs")},
        {"key": "play_active", "label": t("Play active devices", "Play 活跃设备"),
         "series": trend_lagged(p_installs, "active_devices", snapshot=True)},
    ]

    metrics = {
        "downloads": downloads.pair(dl, dl_p),
        "installs": installs.pair(inst, inst_p), "deletes": installs.pair(dele, dele_p),
        "sessions": usage.pair(ses, ses_p), "impressions": exposure.pair(imp, imp_p),
        "page_views": pages.pair(pv, pv_p),
        "ios_active": activity.pair(act, act_p), "cvr": conversion.pair(cvr, cvr_p),
        "opt_in_rate": (cov_rate, cov_rate_p),
        "install_fail_rate": _pct_or_none(fail_now, ok_now + fail_now) if performance.current == span else None,
        "install_fail_n": fail_now,
        "worst_version": worst_hint,
        "referrer_top": (cur_ref[0] if cur_ref else None),
        "purchases": purchase_coverage.pair(purchase_count["value"], purchase_count["prev"]),
        "new_ratings": new_ratings, "new_bad_reviews": new_bad,
        "play_new_bad_reviews": play_new_bad,
        "stars_delta": stars_row["delta_abs"],
        "play_crashes": play_crash_val, "play_active_delta": play_active_delta,
        "play_deletes": play_dele, "play_installs_win": play_inst,
        "coverage_full": all(c.complete for c in (downloads, usage, exposure) if c.current or c.previous),
        "cadence": cadence,
    }

    sources = {"ios": S.apple_id, "play": S.play_package, "github": S.main_repo}
    sections = [s for s in sections if sources[s["source"]]]
    trends = [t for t in trends if sources["play" if t["key"].startswith("play_") else "ios"]]
    result = {
        "app": app.key,
        "app_name": app.name,
        "lang": lang,
        "cadence": cadence,
        "period": period,
        "range": {"start": start.isoformat(), "end": end.isoformat()},
        "prev_period": prev_key,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")
                        .replace("+00:00", "Z"),
        "sections": sections,
        "trends": trends,
        "insights": build_insights(metrics, lang=lang),
    }
    # 逐日数只供登录后的图表使用。分享链接和订阅消息仍然只有周期汇总。
    if include_daily:
        if S.apple_id and (downloads.current or downloads.previous):
            result["daily"] = _daily_comparison("ios", daily, "value", start, span, p_start, prev_span)
        elif S.play_package and play_latest:
            result["daily"] = _daily_comparison("play", p_installs, "installs",
                                                pl_start, span, ppl_start, span)
    return result


# ── 建议：规则从数字推，每条带数据，给不出就不给 ─────────────────────────


def build_insights(m: dict, *, lang: str = "zh") -> list[dict]:
    t = _translator(lang)
    out: list[dict] = []
    label = t("week", "周") if m.get("cadence") == WEEKLY else t("month", "月")

    def add(level: str, text: str):
        out.append({"level": level, "text": text})

    dl, dl_p = m.get("downloads") or (None, None)
    d = _delta_pct(dl, dl_p)
    imp, imp_p = m.get("impressions") or (None, None)
    imp_d = _delta_pct(imp, imp_p)
    pv, pv_p = m.get("page_views") or (None, None)
    if d is not None and d >= 20:
        driver = ""
        if imp_d is not None:
            driver = (t(f" Impressions also rose {imp_d}%.", f"曝光同步上涨 {imp_d}%。")
                      if imp_d >= 10 else
                      t(" Check the store conversion rate for a possible explanation.", "可查看商店转化率的变化。"))
        add("good", t(f"iOS downloads rose {d}% ({dl_p} → {dl}).",
                      f"iOS 下载环比 +{d}%（{dl_p} → {dl}）。") + driver)
    elif d is not None and d <= -20:
        if imp_d is not None and imp_d <= -10:
            driver = t(f" Impressions fell {abs(imp_d)}%. Check search rankings and featured placements.",
                       f"曝光同步下降 {abs(imp_d)}%，请检查流量入口的搜索排名和推荐位变化。")
        elif pv and pv_p and (_delta_pct(pv, pv_p) or 0) < -10:
            driver = t(" Page views also fell. Check the tap-through rate.", "页面浏览也有下降，可查看曝光到点击的转化。")
        elif imp_d is None:
            driver = t(" An impressions comparison is pending.", "曝光数据待补齐。")
        else:
            driver = t(" Check recent store listing and pricing changes.", "请查看近期商店页或定价的改动。")
        add("warn", t(f"iOS downloads fell {abs(d)}% ({dl_p} → {dl}).",
                      f"iOS 下载环比 {d}%（{dl_p} → {dl}）。") + driver)

    cvr, cvr_p = m.get("cvr") or (None, None)
    if cvr is not None and cvr_p is not None and abs(imp_d or 0) < 50:
        pp = round(cvr - cvr_p, 1)
        if pp <= -1.5:
            add("warn", t(f"Store conversion fell from {cvr_p}% to {cvr}% ({pp} pp). "
                          "Check recent changes to screenshots, titles and ratings.",
                          f"商店转化率 {cvr_p}% → {cvr}%（{pp}pp），请检查近期截图、标题和评分的变化。"))
        elif pp >= 1.5:
            add("good", t(f"Store conversion rose from {cvr_p}% to {cvr}% (+{pp} pp).",
                          f"商店转化率 {cvr_p}% → {cvr}%（+{pp}pp）。"))

    inst, _p = m.get("installs") or (None, None)
    dele, dele_p = m.get("deletes") or (None, None)
    if inst and dele is not None and inst > 0:
        ratio = dele / inst
        if ratio >= 0.6:
            add("warn", t(f"iOS deletions reached {ratio:.0%} of installs this {label} ({dele}/{inst}). "
                          "Look for common issues in recent reviews.",
                          f"本{label}卸载/安装比 {ratio:.0%}（{dele}/{inst}），可查看卸载趋势和近期差评。"))
    dele_d = _delta_pct(dele, dele_p)
    if dele_d is not None and dele_d >= 30:
        add("warn", t(f"iOS deletions rose {dele_d}% ({dele_p} → {dele}). Check recent release dates and feedback.",
                      f"卸载环比 +{dele_d}%（{dele_p} → {dele}），可对照发版时间查看新版本反馈。"))

    act, act_p = m.get("ios_active") or (None, None)
    a_d = _delta_pct(act, act_p)
    ses, ses_p = m.get("sessions") or (None, None)
    s_d = _delta_pct(ses, ses_p)
    if a_d is not None and a_d <= -10:
        add("warn", t(f"Daily active iOS devices fell {abs(a_d)}% ({act_p} → {act}). "
                      "Compare retention across new and returning users.",
                      f"iOS 日均活跃环比 {a_d}%（{act_p} → {act}），可对照新老用户留存情况。"))
    elif s_d is not None and s_d <= -15:
        add("warn", t(f"iOS sessions fell {abs(s_d)}% ({ses_p} → {ses}). Check for a spike after a release.",
                      f"会话环比 {s_d}%（{ses_p} → {ses}），可查看前期是否有发版高峰。"))
    elif (a_d is not None and a_d >= 10) or (s_d is not None and s_d >= 15):
        if a_d is not None and a_d >= 10:
            add("good", t(f"Daily active iOS devices rose {a_d}%.", f"iOS 日均活跃 +{a_d}%。"))
        else:
            add("good", t(f"iOS sessions rose {s_d}%.", f"iOS 会话 +{s_d}%。"))

    # 覆盖率自己动了，上面所有 opt-in 指标的环比都掺了这部分——先说清再谈涨跌
    cov, cov_p = m.get("opt_in_rate") or (None, None)
    if cov is not None and cov_p is not None and abs(cov - cov_p) >= 3:
        pp = round(cov - cov_p, 1)
        add("info", t(f"The analytics opt-in rate changed from {cov_p}% to {cov}% ({pp:+} pp). "
                      "Participation affects reported activity, sessions and installs.",
                      f"数据覆盖率 {cov_p}% → {cov}%（{pp:+}pp），这会影响活跃、会话和安装的环比。"))

    pnb = m.get("play_new_bad_reviews")
    if pnb:
        add("warn", t(f"New 1–2 star reviews on Play this {label}: {pnb}. Check feedback by app version.",
                      f"Play 本{label}新增 {pnb} 条 ≤2 星差评，可按版本查看评论。"))

    nb = m.get("new_bad_reviews")
    if nb and nb >= 2:
        add("warn", t(f"The App Store received {nb} new 1–2 star reviews this {label}. Look for recurring issues.",
                      f"App Store 本{label}新增 {nb} 条 ≤2 星差评，可查看评论中反复提到的问题。"))

    nr = m.get("new_ratings")
    if nr == 0 and (dl or 0) >= 50:
        add("info", t(f"iOS recorded {dl} downloads this {label} with no increase in ratings. "
                      "Consider requesting a review after a successful action.",
                      f"本{label}新增下载 {dl}，评分数持平。可考虑在完成关键操作后引导评价。"))

    fr = m.get("install_fail_rate")
    if fr is not None and fr >= 3:
        add("warn", t(f"{fr}% of iOS installs failed ({m.get('install_fail_n')} attempts). "
                      "Check recent changes to app size and minimum OS version.",
                      f"iOS 安装失败率 {fr}%（{m.get('install_fail_n')} 次），请检查包体积与最低系统版本的变化。"))

    wv = m.get("worst_version")
    if wv:
        add("warn", t(f"Version {wv} averages 2 stars or less on Play. Check the rating count in Play Console.",
                      f"Play 上版本 {wv} 的累计均分为 2 星或更低，请在 Play Console 查看评分数。"))

    pc = m.get("play_crashes")
    if pc:
        add("warn", t(f"Play recorded {pc} crash{'es' if pc != 1 else ''} in the reporting window. "
                      "Check the breakdown by device.",
                      f"Play 本窗口崩溃 {pc} 次，请在「稳定性」页查看机型分布。"))

    pdele, pinst = m.get("play_deletes"), m.get("play_installs_win")
    if pinst and pdele is not None and pinst > 0 and pdele / pinst >= 0.8:
        add("warn", t(f"Play uninstalls reached {pdele / pinst:.0%} of installs ({pdele}/{pinst}). "
                      "Check device models and OS versions.",
                      f"Play 卸载/安装比 {pdele / pinst:.0%}（{pdele}/{pinst}），可查看机型和系统版本分布。"))

    pad = m.get("play_active_delta")
    if pad is not None and pad < 0:
        add("warn", t(f"Active devices on Play fell by {abs(pad)}.", f"Play 活跃设备净减 {abs(pad)} 台。"))

    top_ref = m.get("referrer_top")
    if top_ref and top_ref[1] >= 10:
        name = _referrer_name(top_ref[0], lang)
        add("good", t(f"{name} was the top app referrer this {label} with {top_ref[1]} downloads.",
                      f"本{label}「{name}」带来 {top_ref[1]} 次下载，是最大的口碑入口。"))

    sd = m.get("stars_delta")
    if sd is not None and sd >= 10:
        add("good", t(f"The GitHub repository gained {sd} stars this {label}.",
                      f"GitHub 仓库本{label}新增 {sd} 颗星。"))

    if not m.get("coverage_full"):
        add("info", t("Some metrics are pending. Reopen this report when the remaining data arrives.",
                      "部分指标仍在等数据，补齐后重新打开本期报告即可查看环比。"))

    order = {"warn": 0, "good": 1, "info": 2}
    out.sort(key=lambda x: order.get(x["level"], 3))
    return out[:6]


# ── 推送文本 ────────────────────────────────────────────────────────────


def summary_text(report: dict) -> tuple[str, str]:
    """返回 (标题, 正文)。正文控制在一屏内——细节在链接里，消息只给结论。"""
    t = _translator(report.get("lang", "zh"))
    label = t("Weekly report", "周报") if report["cadence"] == WEEKLY else t("Monthly report", "月报")
    rng = report["range"]
    title = f"{report['app_name']} · {label} {report['period']}"

    def find(source: str, row_label: str) -> dict | None:
        for s in report["sections"]:
            if s["source"] == source:
                for r in s["rows"]:
                    if r["label"] == row_label:
                        return r
        return None

    def suffix(text: str) -> str:
        return t(f" ({text})", f"（{text}）")

    def fmt(r: dict | None) -> str:
        if not r:
            return "—"
        if r.get("value") is None:
            return t("Pending", "待补齐") if r.get("coverage") else "—"
        v = f"{r['value']:,}" if isinstance(r["value"], (int, float)) else str(r["value"])
        if r.get("delta_pct") == 0:
            v += suffix(t("flat", "持平"))
        elif r.get("delta_pct") is not None:
            arrow = "↑" if r["delta_pct"] >= 0 else "↓"
            v += suffix(f"{arrow}{abs(r['delta_pct'])}%")
        elif r.get("delta_abs"):
            v += suffix(f"{r['delta_abs']:+}")
        return v + suffix(r["coverage"]) if r.get("coverage") else v

    lines = [f"{rng['start']} – {rng['end']}"]
    sources = {s["source"] for s in report["sections"]}
    if "ios" in sources:
        downloads = fmt(find("ios", t("First-time downloads", "首次下载")))
        active = fmt(find("ios", t("Daily active devices", "日均活跃设备")))
        deletions = fmt(find("ios", t("Deletions", "卸载")))
        lines.append(t(f"iOS · Downloads {downloads} · Daily active devices {active} · Deletions {deletions}",
                       f"iOS：下载 {downloads} · 日活 {active} · 卸载 {deletions}"))
    if "play" in sources:
        note = next((s["note"] for s in report["sections"] if s["source"] == "play"), "")
        active = fmt(find("play", t("Active devices", "活跃设备")))
        installs = fmt(find("play", t("Store installs", "商店安装")))
        lines.append(t(f"Android · Active devices {active} · Installs {installs}",
                       f"Android：活跃 {active} · 安装 {installs}"))
        if note:
            lines.append(note)
    if "github" in sources:
        stars = fmt(find("github", t("Stars", "Star 累计")))
        lines.append(t(f"GitHub · Stars {stars}", f"GitHub：★ {stars}"))
    insights = report.get("insights") or []
    if insights:
        icon = {"warn": "⚠️", "good": "✅", "info": "💡"}
        lines.append("")
        for ins in insights[:2]:
            lines.append(f"{icon.get(ins['level'], '·')} {ins['text']}")
    return title, "\n".join(lines)
