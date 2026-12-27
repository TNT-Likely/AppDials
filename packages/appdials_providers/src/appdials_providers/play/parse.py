"""Play 批量报告 CSV → 看板序列。纯函数，离线可测。

由旧 metrics/play.py 的 parse_gcs_reports 迁入，逻辑一行未改。
这里每个口径处理都对应一次踩坑，改动前先读注释。
"""

from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from typing import Callable

from .._http import now_iso


def parse_gcs_reports(read_rows: Callable[[str, str], list[dict]]) -> dict:
    """把 Play 批量报告的各维度 CSV 解析成看板要的序列。

    read_rows(kind, dim) 由调用方绑定到 RawStore（或测试的内存实现）。

    Play 唯一给出**全量非抽样**安卓数据的地方（Console 网页和 Reporting API 都做不到
    这个粒度）。几个口径要点，改动前先读：
      · Active Device Installs 是「当日仍活跃的设备数」——存量，不是新增。所以按维度
        拆解时取**最新一天的快照**，不能跨天累加，也不能取历史峰值
      · 数据量较小时，Daily Device Uninstalls 可能显示为 0
      · store_performance 提供访问与转化，样本较少的国家可能合并到 Other
      · crashes 只在有崩溃的当天出行，缺的天等于 0，画图前要补零
    """
    out: dict[str, object] = {}

    def n(row: dict, key: str) -> int:
        try:
            return int(float(row.get(key) or 0))
        except ValueError:
            return 0

    def f(row: dict, key: str):
        try:
            return float(row.get(key) or 0) or None
        except ValueError:
            return None

    # ── 日序列：装卸与活跃 ──
    daily: dict[str, dict] = {}
    for row in read_rows("installs", "overview"):
        if day := row.get("Date"):
            daily[day] = {
                "date": day,
                "installs": n(row, "Daily Device Installs"),
                "uninstalls": n(row, "Daily Device Uninstalls"),
                "upgrades": n(row, "Daily Device Upgrades"),
                "active_devices": n(row, "Active Device Installs"),
                "total_users": n(row, "Total User Installs"),
            }
    out["installs_daily"] = [daily[k] for k in sorted(daily)]

    # ── 日序列：评分 ──
    rat: dict[str, dict] = {}
    for row in read_rows("ratings", "overview"):
        if day := row.get("Date"):
            rat[day] = {"date": day, "daily_avg": f(row, "Daily Average Rating"),
                        "total_avg": f(row, "Total Average Rating")}
    out["ratings_daily"] = [rat[k] for k in sorted(rat)]

    # ── 评分归因：各版本 / 机型 / 语言 / 国家 / 系统版本的累计均分 ──
    #
    #    口径必须说清楚：Google 只给均分，**不给评分数量**。所以一个 5.0 背后可能
    #    只有 1 条评分。这里附上 days（该值出现过的天数）当作粗略的样本量线索，
    #    并在展示侧标注——低分维度值只能当排查线索，不能当结论。
    rate_dims = {"app_version": "App Version Code", "device": "Device",
                 "language": "Language", "country": "Country",
                 "os_version": "Android OS Version"}
    rating_dimensions: dict[str, list] = {}
    for dim, col in rate_dims.items():
        latest: dict[str, dict] = {}
        for row in read_rows("ratings", dim):
            day, name = row.get("Date"), (row.get(col) or "").strip()
            avg = f(row, "Total Average Rating")
            if not day or not name or avg is None:
                continue
            e = latest.setdefault(name, {"name": name, "avg": avg, "days": 0, "_last": ""})
            e["days"] += 1
            if day >= e["_last"]:          # 取最后一次出现时的累计均分
                e["_last"], e["avg"] = day, avg
        rows_out = [{k: v for k, v in e.items() if k != "_last"}
                    for e in latest.values() if e["days"] >= 3]
        if rows_out:
            rating_dimensions[dim] = sorted(rows_out, key=lambda x: (x["avg"], -x["days"]))
    if rating_dimensions:
        out["rating_dimensions"] = rating_dimensions

    # 按日计算崩溃率，以当日活跃设备数为分母。
    crash: dict[str, dict] = {}
    for row in read_rows("crashes", "overview"):
        if day := row.get("Date"):
            crash[day] = {"crashes": n(row, "Daily Crashes"), "anrs": n(row, "Daily ANRs")}
    if crash:
        # 跨度必须是**连续自然日**，不能是「有数据的日子」的集合：
        #   · 无崩溃的日子 Google 根本不出行，不补零折线会把空缺连成假趋势
        #   · crashes 可能比 installs 更新得快，应保留晚于最后装机日的崩溃。
        lo, hi = min(crash), max({*crash, *daily})
        span = []
        cur = date.fromisoformat(lo)
        end = date.fromisoformat(hi)
        while cur <= end:
            span.append(cur.isoformat())
            cur += timedelta(days=1)
        out["crashes_daily"] = [{
            "date": d,
            "crashes": crash.get(d, {}).get("crashes", 0),
            "anrs": crash.get(d, {}).get("anrs", 0),
            # 当天没有活跃设备数就给 null，不要拿 0 顶替——那会画成「崩溃率 0%」
            "rate_pct": (round(crash.get(d, {}).get("crashes", 0) / active * 100, 3)
                         if (active := daily.get(d, {}).get("active_devices")) else None),
        } for d in span]
    else:
        out["crashes_daily"] = []

    # 崩溃按机型/系统归因：找出集中在哪些设备上，比总量更能定位问题
    crash_days: dict[str, dict] = {}
    for dim, col in (("device", "Device"), ("os_version", "Android OS Version"),
                     ("app_version", "App Version Code")):
        agg: dict[str, int] = {}
        for row in read_rows("crashes", dim):
            key = row.get(col) or "未知"
            count = n(row, "Daily Crashes")
            agg[key] = agg.get(key, 0) + count
            if count and row.get("Date"):
                group = crash_days.setdefault(row["Date"], {}).setdefault(dim, {})
                group[key] = group.get(key, 0) + count
        if any(agg.values()):
            out.setdefault("crash_dimensions", {})[dim] = [  # type: ignore[union-attr]
                {"name": k, "value": v}
                for k, v in sorted(agg.items(), key=lambda kv: -kv[1]) if v
            ]

    out["crash_days_by_dimension"] = crash_days

    # ── 获客漏斗：访问 → 转化 ──
    traffic: dict[str, dict] = {}
    by_source: dict[str, dict] = {}
    for row in read_rows("store_performance", "traffic_source"):
        day = row.get("Date")
        if not day:
            continue
        visitors, acq = n(row, "Store listing visitors"), n(row, "Store listing acquisitions")
        e = traffic.setdefault(day, {"date": day, "visitors": 0, "acquisitions": 0})
        e["visitors"] += visitors
        e["acquisitions"] += acq
        s = by_source.setdefault(row.get("Traffic source") or "未知",
                                 {"name": row.get("Traffic source") or "未知",
                                  "visitors": 0, "acquisitions": 0})
        s["visitors"] += visitors
        s["acquisitions"] += acq

    def with_rate(e: dict) -> dict:
        return {**e, "conversion_pct": (round(e["acquisitions"] / e["visitors"] * 100, 2)
                                        if e["visitors"] else None)}

    out["store_traffic_daily"] = [with_rate(traffic[k]) for k in sorted(traffic)]
    out["store_traffic_by_source"] = sorted((with_rate(s) for s in by_source.values()),
                                            key=lambda x: -x["visitors"])

    # ── 维度拆解：活跃设备的最新快照。各维度当日合计应当彼此相等，可用来交叉校验 ──
    dim_cols = {"country": "Country", "device": "Device", "os_version": "Android OS Version",
                "app_version": "App Version Code", "language": "Language", "carrier": "Carrier"}
    dims: dict[str, list] = {}
    snapshot_dates: dict[str, str] = {}
    version_daily: dict[str, dict] = {}
    install_country_daily: dict[str, dict] = {}
    for dim, col in dim_cols.items():
        rows = [r for r in read_rows("installs", dim) if r.get("Date")]
        if not rows:
            continue
        last = max(r["Date"] for r in rows)
        snapshot_dates[dim] = last
        vals = [{"name": r.get(col) or "未知", "value": n(r, "Active Device Installs"),
                 "new": n(r, "Daily Device Installs")}
                for r in rows if r["Date"] == last]
        dims[dim] = sorted((v for v in vals if v["value"]), key=lambda x: -x["value"])

        if dim == "country":
            for r in rows:
                name = (r.get(col) or "").strip()
                if name:
                    counts = install_country_daily.setdefault(r["Date"], {})
                    counts[name] = counts.get(name, 0) + n(r, "Daily Device Installs")

        # 版本渗透曲线：每天各版本占活跃设备的比例，看新版本铺开有多快
        if dim == "app_version":
            for r in rows:
                version_daily.setdefault(r["Date"], {})[r.get(col) or "?"] = \
                    n(r, "Active Device Installs")

    out["install_dimensions"] = dims
    out["install_country_daily"] = install_country_daily
    out["dimension_snapshot_date"] = snapshot_dates.get("country")
    # 版本渗透整理成「top N + 其他」的定宽形状，前端直接当多序列画，不用再聚合。
    # 按最新一天的占比选择主要版本，其余合并为「其他」。
    top_versions: list[str] = []
    if version_daily:
        latest = version_daily[max(version_daily)]
        top_versions = [v for v, _ in sorted(latest.items(), key=lambda kv: -kv[1])[:6]]
    out["version_devices"] = version_daily
    out["version_adoption_top"] = top_versions
    out["version_adoption_daily"] = [
        {
            "date": d,
            "series": {v: version_daily[d].get(v, 0) for v in top_versions},
            "other": sum(c for k, c in version_daily[d].items() if k not in top_versions),
        }
        for d in sorted(version_daily)
    ]

    out["_updated_at"] = now_iso()
    return out


def rows_from_csv_text(text: str) -> list[dict]:
    """一个 CSV 文本 → 规整后的行列表（去空键、strip）。"""
    return [{k.strip(): (v or "").strip() for k, v in r.items() if k}
            for r in csv.DictReader(io.StringIO(text))]


def parse_review_csvs(texts: "list[str]") -> dict[str, dict]:
    """Play 评论 CSV（GCS reviews/ 目录）→ {submit_millis: 评论}。

    androidpublisher 的 reviews API 只返回最近 7 天有活动的评论。
    历史评论可从 GCS 月度 CSV 取得。

    两个必须处理的坑：
      · 同一条评论会出现在**多个月份文件**里（按"提交月"落一份，之后每次被
        编辑/回复又会出现在"更新月"的文件里）——按 Submit Millis 去重，
        保留 Last Update 最新的那份
      · Review Text 里可以有逗号和换行，必须走 csv 模块不能 split
    """
    out: dict[str, dict] = {}
    for text in texts:
        for row in csv.DictReader(io.StringIO(text)):
            key = (row.get("Review Submit Millis Since Epoch") or "").strip()
            if not key:
                continue
            try:
                updated_ms = int(row.get("Review Last Update Millis Since Epoch") or 0)
            except ValueError:
                updated_ms = 0
            old = out.get(key)
            if old and old.get("_updated_ms", 0) >= updated_ms:
                continue
            try:
                rating = int(float(row.get("Star Rating") or 0)) or None
            except ValueError:
                rating = None
            reply = (row.get("Developer Reply Text") or "").strip()
            out[key] = {
                "submitted": (row.get("Review Submit Date and Time") or "")[:10],
                "updated": (row.get("Review Last Update Date and Time") or "")[:10],
                "_updated_ms": updated_ms,
                "rating": rating,
                "version_code": (row.get("App Version Code") or "").strip(),
                "app_version": (row.get("App Version Name") or "").strip(),
                "device": (row.get("Device") or "").strip(),
                "reviewer_language": (row.get("Reviewer Language") or "").strip(),
                "title": (row.get("Review Title") or "").strip(),
                "text": (row.get("Review Text") or "").strip(),
                "responded": bool(reply),
                "reply_text": reply,
            }
    return out
