"""销售报告 TSV 与 Analytics CSV 的解析。纯函数，离线可测。"""

from __future__ import annotations

import csv
import hashlib
import io
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.parse import unquote

from .crashes import parse_crashes

# App Store Connect Sales and Trends product types. Keep the original codes for replay.
DOWNLOAD_TYPES = {"1", "1-B", "F1-B", "1E", "1EP", "1EU", "1F", "1T", "F1"}
REDOWNLOAD_TYPES = {"3", "3F", "3T", "F3"}
UPDATE_TYPES = {"7", "7F", "7T", "F7"}

# 近多少天内的空记录要反复重试。苹果 T-1 的报告经常要等到当天晚些时候才生成，
# 更早的日期若仍为空，基本就是真的没有下载。
RETRY_EMPTY_DAYS = 10


def _sales_metric(code: str) -> str:
    if code in DOWNLOAD_TYPES:
        return "units"
    if code in REDOWNLOAD_TYPES:
        return "redownloads"
    if code in UPDATE_TYPES:
        return "updates"
    if code.startswith("IA") or code == "FI1":
        return "in_app"
    return "unknown_units"


def sales_entry_metrics(entry: dict) -> dict:
    """Reclassify a legacy parsed row with its original product codes, when available."""
    by_type = entry.get("by_type")
    if not by_type:
        return entry
    metrics = dict.fromkeys(("units", "redownloads", "updates", "in_app", "unknown_units"), 0)
    unknown = {}
    for code, amount in by_type.items():
        metric = _sales_metric(code)
        metrics[metric] += amount
        if metric == "unknown_units":
            unknown[code] = amount
    # A legacy country breakdown could include unclassified codes or Mac purchases.
    # Once reclassified it can be recovered from the raw TSV, since the old row has
    # no country-by-product cross-tabulation.
    countries = entry.get("by_country", {})
    if "unknown_by_type" not in entry and (unknown or "FI1" in by_type):
        countries = {}
    return {**entry, **metrics, "by_country": countries, "unknown_by_type": unknown}


def parse_sales_tsv(tsv: str) -> dict[str, dict]:
    """TSV → account-level units, redownloads, updates, purchases and untouched codes.

    销售报告以 Apple ID 分组。内购行使用商品自己的 Apple ID，
    Parent Identifier 才指向主 App 的 SKU，所以主 App 的 in_app 通常为 0。
    看板按 Analytics 的 Purchases 报告（purchases_daily）统计内购收入。

    注意这是**账号级**数据：一份 TSV 里含该账号下全部 App 的行。
    """
    result: dict[str, dict] = {}
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t"):
        apple_id = (row.get("Apple Identifier") or "").strip()
        if not apple_id:
            continue
        try:
            units = int(row.get("Units") or 0)
        except ValueError:
            continue
        ptype = (row.get("Product Type Identifier") or "").strip()
        country = (row.get("Country Code") or "??").strip()

        entry = result.setdefault(
            apple_id,
            {"title": (row.get("Title") or "").strip(), "units": 0, "updates": 0,
             "redownloads": 0, "in_app": 0, "unknown_units": 0,
             "by_country": {}, "by_type": {}, "unknown_by_type": {}},
        )
        entry["by_type"][ptype] = entry["by_type"].get(ptype, 0) + units
        metric = _sales_metric(ptype)
        entry[metric] += units
        if metric == "units":
            entry["by_country"][country] = entry["by_country"].get(country, 0) + units
        elif metric == "unknown_units":
            totals = entry["unknown_by_type"]
            totals[ptype] = totals.get(ptype, 0) + units
    return result


def pending_sales_days(days: dict, *, end: date, backfill_days: int,
                       retry_empty_days: int = RETRY_EMPTY_DAYS) -> list[str]:
    """算出这一轮要请求哪些日期。抽成纯函数是为了把那个坑固化成测试：

    近期的空记录必须重试——苹果报告是延迟生成的，昨天查还是 404 的日期，
    今天很可能就有了。一旦标了 _empty 就再不回头查，最近几天会永久缺数据。
    """
    from datetime import timedelta

    pending = []
    for offset in range(backfill_days):
        day = (end - timedelta(days=offset)).isoformat()
        existing = days.get(day)
        if existing is None:
            pending.append(day)
        elif existing.get("_empty") and offset < retry_empty_days:
            pending.append(day)
    return pending


def newest_rows_per_date(files, *, date_fields: tuple[str, ...] = ("Date", "Install Day")) -> "list[dict]":
    """多份报告实例覆盖同一数据日时，同一天只取最新实例的行。

    ONGOING 报告使用滚动窗口，同一天可能出现在多个实例中。
    同日记录表示整日快照，跨实例相加会重复计算安装和活跃设备。

    files: (文件名, 行迭代器) 序列，**按文件名升序**（旧→新）；
    同一数据日后出现的（更新的）实例整体覆盖先前的。

    日期列名各报告不统一：多数叫 Date，Platform App Installs 叫 Install Day。
    只检查 Date 会丢掉以 Install Day 为日期列的报告。
    """
    picked: dict[str, list] = {}
    for _name, rows in files:
        by_date: dict[str, list] = {}
        for r in rows:
            d = next((r[c] for c in date_fields if r.get(c)), None)
            if d and d not in date_fields:   # 排除拼接流里的重复表头
                by_date.setdefault(d, []).append(r)
        picked.update(by_date)
    return [r for d in sorted(picked) for r in picked[d]]


def parse_sessions_period(rows) -> list[dict]:
    """周/月粒度的会话报告 → 每期累积（去重）活跃设备。

    「累积活跃设备」只能从周期粒度实例拿：日序列没法跨天去重（同一台设备
    每天都算一次）。去重在苹果侧、单行维度组合内成立；同一台设备期中换版本
    /换地区会出现在多行，跨行求和有轻微重复，口径要在展示处注明。
    """
    by_period: dict[str, dict] = {}
    for row in rows:
        day = row.get("Date")
        if not day or day == "Date":
            continue
        e = by_period.setdefault(day, {"unique_devices": 0, "sessions": 0})
        for key, col in (("unique_devices", "Unique Devices"), ("sessions", "Sessions")):
            try:
                e[key] += int((row.get(col) or "0").replace(",", ""))
            except ValueError:
                pass
    return [{"period_start": d, **v} for d, v in sorted(by_period.items())]


def _purchase_data(rows) -> dict:
    """Keep refunds before netting purchases, including partial refunds with zero units."""
    def amount(row, key):
        value = (row.get(key) or "").replace(",", "").strip()
        if not value:
            return None
        dollars = Decimal(value)
        if not dollars.is_finite():
            raise ValueError(f"Invalid amount in {key}")
        return dollars

    def add(target, key, value):
        # Never turn a missing currency column into an observed zero.
        previous = target.get(key, 0)
        target[key] = previous + value if previous is not None and value is not None else None

    products, daily, methods, items = {}, {}, {}, {}
    for row in rows:
        day = row.get("Date")
        if not day or day == "Date":
            continue
        daily.setdefault(day, {"date": day, "purchases": 0, "proceeds_usd": 0, "sales_usd": 0})
        if row.get("_covered_only"):
            continue
        content_id = (row.get("Content Apple Identifier") or "").strip()
        item_id = unquote((row.get("Item Identifier") or "").strip())
        identifier = ":".join(part for part in (content_id, item_id) if part)
        name = unquote((row.get("Item Name") or "").strip()) or (row.get("Content Name") or "").strip() or "未知"
        product = products.setdefault((day, identifier, name if not identifier else ""),
                                      {"date": day, "product_id": identifier, "name": name})
        count = int((row.get("Purchases") or "0").replace(",", ""))
        sales = amount(row, "Sales in USD")
        proceeds = amount(row, "Proceeds in USD")
        add(product, "purchases", count)
        add(product, "refunds", max(0, -count))
        add(product, "sales_usd", sales)
        add(product, "proceeds_usd", proceeds)
        add(product, "adjustment_sales_usd", min(0, sales) if sales is not None else None)
        add(product, "adjustment_proceeds_usd", min(0, proceeds) if proceeds is not None else None)
        partial = None
        if sales is not None and proceeds is not None:
            partial = sales if count == 0 and sales < 0 and proceeds < 0 else 0
        add(product, "partial_refund_usd", partial)
        method = (row.get("Payment Method") or "").strip() or "未知"
        methods[method] = methods.get(method, 0) + count

    # Round once per product-day, then derive daily and lifetime totals from the same cents.
    for product in products.values():
        for key, value in product.items():
            if isinstance(value, Decimal):
                product[key] = value.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
        totals = daily[product["date"]]
        for key in ("purchases", "sales_usd", "proceeds_usd"):
            add(totals, key, product[key])
        name = product["name"]
        item = items.setdefault(name, {"name": name})
        add(item, "purchases", product["purchases"])
        add(item, "proceeds_usd", product["proceeds_usd"])

    def dollars(entry):
        return {k: float(v) if isinstance(v, Decimal) else v for k, v in entry.items()}

    return {
        "purchases_daily": [dollars(daily[d]) for d in sorted(daily)],
        "purchase_products_daily": [dollars(products[k]) for k in sorted(products)],
        "purchase_items": sorted((dollars(row) for row in items.values()),
                                 key=lambda row: -(row["proceeds_usd"] or 0)),
        "purchase_methods": [{"name": k, "purchases": v}
                             for k, v in sorted(methods.items(), key=lambda kv: -kv[1])],
    }


def parse_analytics_raw(read_rows) -> dict:
    """把 Analytics 原始 CSV 解析成看板要的时间序列。

    read_rows(report_name) 是行迭代器工厂——由调用方绑定到 RawStore，
    这里保持纯函数以便离线测试。

    苹果这些报告是「每行一个维度组合」的明细（日期 × 版本 × 设备 × 地区 × 来源…），
    同一天有几百上千行，必须按日期聚合。Unique Devices 这类去重指标**不能跨维度相加**
    （同一台设备会出现在多行里），所以只对 Sessions / Counts 这类可加的求和，
    去重类指标取当天各行的最大值作为下界并标注清楚。
    """

    def num(row: dict, key: str) -> int:
        try:
            return int((row.get(key) or "0").replace(",", ""))
        except ValueError:
            return 0

    out: dict[str, object] = {}

    # ① 会话 → 真实 DAU（Unique Devices 按天去重不可加，这里取分组最大值，是下界）
    sessions: dict[str, dict] = {}
    sessions_territory_daily: dict[str, dict[str, int]] = {}
    for row in read_rows("App_Sessions_Standard"):
        day = row.get("Date")
        if not day or day == "Date":
            continue
        e = sessions.setdefault(day, {"sessions": 0, "duration": 0, "max_unique": 0})
        e["sessions"] += num(row, "Sessions")
        e["duration"] += num(row, "Total Session Duration")
        uniq = num(row, "Unique Devices")
        e["max_unique"] = max(e["max_unique"], uniq)
        territory = (row.get("Territory") or "").strip()
        if territory:
            td = sessions_territory_daily.setdefault(day, {})
            td[territory] = td.get(territory, 0) + uniq
    out["sessions_daily"] = [
        {"date": d, **v} for d, v in sorted(sessions.items())
    ]

    recent_territory_days = sorted(sessions_territory_daily)[-90:]
    if recent_territory_days:
        num_days = len(recent_territory_days)
        terr_totals: dict[str, int] = {}
        for d in recent_territory_days:
            for terr, val in sessions_territory_daily[d].items():
                terr_totals[terr] = terr_totals.get(terr, 0) + val
        ranked_territories = [
            {"name": terr, "value": avg}
            for terr, total in sorted(terr_totals.items(), key=lambda kv: (-kv[1], kv[0]))
            if (avg := round(total / num_days, 1)) > 0
        ]
        out["active_by_territory_90d"] = ranked_territories[:15]
    else:
        out["active_by_territory_90d"] = []

    # ② 安装与删除 → 卸载
    # 苹果把手动、自动更新也记成 Install，需按 Download Type 单独计数。
    # 重装对应 Install 事件中的 Redownload 类型。
    events: dict[str, dict] = {}
    for row in read_rows("App_Store_Installation_and_Deletion_Standard"):
        day, event = row.get("Date"), (row.get("Event") or "").strip()
        if not day or not event:
            continue
        dtype = (row.get("Download Type") or "").strip()
        n = num(row, "Counts")
        e = events.setdefault(day, {})
        if event == "Install" and dtype.endswith("update"):
            e["update_install"] = e.get("update_install", 0) + n
            continue
        e[event] = e.get(event, 0) + n
        if event == "Install" and dtype == "Redownload":
            e["redownload"] = e.get("redownload", 0) + n
    out["install_delete_daily"] = [
        {"date": d, "install": v.get("Install", 0), "delete": v.get("Delete", 0),
         "reinstall": v.get("redownload", 0),
         "update_installs": v.get("update_install", 0)}
        for d, v in sorted(events.items())
    ]

    # ③ 展示与互动 → 曝光漏斗的真实时间序列（替代写死的 90 天基线）
    disc: dict[str, dict] = {}
    for row in read_rows("App_Store_Discovery_and_Engagement_Standard"):
        day, event = row.get("Date"), (row.get("Event") or "").strip()
        if not day or not event:
            continue
        d = disc.setdefault(day, {})
        d[event] = d.get(event, 0) + num(row, "Counts")
    out["discovery_daily"] = [
        {"date": day, "impressions": v.get("Impression", 0),
         "page_views": v.get("Page view", 0), **{k: n for k, n in v.items()
                                                 if k not in ("Impression", "Page view")}}
        for day, v in sorted(disc.items())
    ]

    # ④ 下载的维度拆解 —— 设备 / iOS 版本 / 下载类型 / 来源，都是直接影响开发决策的
    #    （要不要适配 iPad、最低支持哪个 iOS、多少人是重装回来的）
    dims = {k: {} for k in ("device", "platform", "download_type", "source", "territory")}
    col_map = {
        "device": "Device", "platform": "Platform Version",
        "download_type": "Download Type", "source": "Source Type", "territory": "Territory",
    }
    dl_daily: dict[str, dict] = {}
    acquisition: dict[str, dict] = {}
    download_types = {"first-time download": "first", "redownload": "redownloads",
                      "auto-update": "updates", "manual update": "updates"}
    for row in read_rows("App_Downloads_Standard"):
        n = num(row, "Counts")
        day, dtype = row.get("Date"), (row.get("Download Type") or "").strip()
        if day and day != "Date":
            day_row = acquisition.setdefault(day, {"date": day})
            kind = download_types.get(dtype.casefold(), "other")
            # Independent projections of the same events, never additive.
            split = day_row.setdefault(kind, {"regions": {}, "sources": {}})
            for key, column in (("regions", "Territory"), ("sources", "Source Type")):
                label = (row.get(column) or "").strip() or "未知"
                split[key][label] = split[key].get(label, 0) + n
        if not n:
            continue
        for key, col in col_map.items():
            name = (row.get(col) or "").strip() or "未知"
            dims[key][name] = dims[key].get(name, 0) + n
        if day and dtype:
            e = dl_daily.setdefault(day, {})
            e[dtype] = e.get(dtype, 0) + n

    out["download_dimensions"] = {
        key: [{"name": k, "value": v}
              for k, v in sorted(vals.items(), key=lambda kv: -kv[1])]
        for key, vals in dims.items()
    }
    out["download_type_daily"] = [{"date": d, **v} for d, v in sorted(dl_daily.items())]
    out["acquisition_daily"] = [acquisition[d] for d in sorted(acquisition)]

    # ⑤ Cohort：按「下载日期 → 活跃日期」交叉，算留存
    #
    #    三个必须交代的口径限制：
    #    a. App Sessions 报告只有 ONGOING 版本（ONE_TIME_SNAPSHOT 不含），所以历史
    #       只能从报告请求创建那天开始累积，前期矩阵很小，会逐日变厚。
    #    b. 苹果的 App Download Date 只回溯约 35 天，更早下载的用户该字段为空 ——
    #       这批人单独归到 "35 天前"，是老用户的合计，不参与按天的留存计算。
    #    c. Unique Devices 不能跨维度相加（同一设备一天内经不同来源打开会出现在多行）。
    #       这里对同一 (下载日, 活跃日) 求和作为上界、取最大值作为下界，两个都输出，
    #       并额外给出可加的 Sessions 作为交叉参考。绝不假装它是精确人数。
    cohort: dict[str, dict[str, dict]] = {}
    aging: dict[str, dict[str, int]] = {}
    for row in read_rows("App_Sessions_Standard"):
        active, dl = row.get("Date"), (row.get("App Download Date") or "").strip()
        if not active:
            continue
        key = dl or "unknown"
        cell = cohort.setdefault(key, {}).setdefault(
            active, {"devices_sum": 0, "devices_max": 0, "sessions": 0})
        uniq = num(row, "Unique Devices")
        cell["devices_sum"] += uniq
        cell["devices_max"] = max(cell["devices_max"], uniq)
        cell["sessions"] += num(row, "Sessions")

        # 活跃用户的「年龄」：这一天活跃的人是多久以前下载的
        bucket = "35 天前（含更早）"
        if dl:
            try:
                age = (date.fromisoformat(active) - date.fromisoformat(dl)).days
                bucket = ("当天" if age <= 0 else "1-6 天" if age < 7
                          else "7-13 天" if age < 14 else "14-29 天" if age < 30 else "30-35 天")
            except ValueError:
                pass
        a = aging.setdefault(active, {})
        a[bucket] = a.get(bucket, 0) + uniq

    out["cohorts"] = [
        {"download_date": dl,
         "days": [{"date": d, **v} for d, v in sorted(days.items())]}
        for dl, days in sorted(cohort.items())
    ]
    out["active_aging"] = [{"date": d, **v} for d, v in sorted(aging.items())]

    # ⑦ 分享数据的同意率 —— 会话 / 安装删除 / 活跃这些报告只统计同意共享的设备，
    #    这份报告给出分母（当天下载的人）和分子（其中同意共享的人）。
    #    它是全站唯一能把 opt-in 口径换算回全量的官方系数，也是环比的混杂因子：
    #    覆盖率自己变了，opt-in 指标的环比就含了这部分变化。
    opt: dict[str, dict] = {}
    for row in read_rows("App_Opt_In"):
        day = row.get("Date")
        # 防拼接流里的重复表头（"Date" 这行会造出一个假日期，且字典序排在所有
        # ISO 日期之后，静默混进末尾）——真实路径由 newest_rows_per_date 兜住，
        # 这里再挡一层，因为本函数可以被任意行迭代器喂
        if not day or day == "Date":
            continue
        e = opt.setdefault(day, {"downloading": 0, "opting_in": 0})
        e["downloading"] += num(row, "Downloading Users")
        e["opting_in"] += num(row, "Users Opting-In")
    out["opt_in_daily"] = [{"date": d, **v} for d, v in sorted(opt.items())]

    out.update(_purchase_data(read_rows("App_Store_Purchases_Standard")))
    out.update(parse_crashes(read_rows("App_Crashes")))

    # ⑨ App 引荐来源 —— Detailed 报告独有的 Source Info（是个 bundle id）。
    #    搜索等来源没有引荐 App。此排行仅覆盖有引荐来源的下载，
    #    计算全部下载的占比时需要另取总数。
    ref: dict[tuple, int] = {}
    for row in read_rows("App_Downloads_Detailed"):
        day = row.get("Date")
        src = (row.get("Source Info") or "").strip()
        if not day or day == "Date" or not src or src == "Unavailable":
            continue
        key = (day, src)
        ref[key] = ref.get(key, 0) + num(row, "Counts")
    out["referrer_daily"] = [{"date": d, "source": s, "downloads": v}
                             for (d, s), v in sorted(ref.items())]

    # ⑩ 安装成功 / 失败 —— 装不上是看不见的流失，商店侧完全不体现。
    #    Avg Install Duration 可能出现接近 2^31 的异常值，单位也未确认，暂不采集。
    perf: dict[str, dict] = {}
    for row in read_rows("App_Install_Performance"):
        day = row.get("Date")
        if not day or day == "Date":
            continue
        e = perf.setdefault(day, {"success": 0, "failure": 0})
        status = (row.get("Install Status") or "").strip()
        cnt = num(row, "Counts")
        if status == "Success":
            e["success"] += cnt
        elif status == "Failure":
            e["failure"] += cnt
    out["install_perf_daily"] = [{"date": d, **v} for d, v in sorted(perf.items())]

    # ⑪ 网页版商店页 —— 非 iOS 设备 / 桌面浏览器看到的产品页，App 内的曝光报告不含它。
    #    Browser 维度里 "Chrome Mobile WebView" 就是微信这类 App 内嵌浏览器。
    web: dict[str, dict] = {}
    web_dims: dict[str, dict] = {"device": {}, "browser": {}}
    for row in read_rows("App_Store_Web_Preview_Engagement_Standard"):
        day = row.get("Date")
        if not day or day == "Date":
            continue
        cnt = num(row, "Counts")
        e = web.setdefault(day, {"page_views": 0, "taps": 0})
        event = (row.get("Event") or "").strip()
        if event == "Page view":
            e["page_views"] += cnt
        elif event == "Tap":
            e["taps"] += cnt
        for dim, col in (("device", "Device"), ("browser", "Browser")):
            name = (row.get(col) or "").strip() or "未知"
            web_dims[dim][name] = web_dims[dim].get(name, 0) + cnt
    out["web_preview_daily"] = [{"date": d, **v} for d, v in sorted(web.items())]
    out["web_preview_dims"] = {
        dim: [{"name": k, "value": v}
              for k, v in sorted(vals.items(), key=lambda kv: -kv[1]) if v]
        for dim, vals in web_dims.items()
    }

    # ⑫ 渠道拆分 —— 这份报告的日期列叫 Install Day，且独有 TestFlight 渠道
    chan: dict[str, int] = {}
    for row in read_rows("Platform_App_Installs"):
        day = row.get("Install Day")
        if not day or day == "Install Day":
            continue
        name = (row.get("Channel") or "").strip() or "未知"
        chan[name] = chan.get(name, 0) + num(row, "Installs")
    out["install_channels"] = [{"name": k, "value": v}
                               for k, v in sorted(chan.items(), key=lambda kv: -kv[1])]

    # ⑬ 展示与互动明细（Campaign / Custom Product Page / PPO / In-App Event）—— 近 90 天 Top 20
    disc_detail_rows: list[tuple[str, dict]] = []
    max_disc_day: str | None = None
    for row in read_rows("App_Store_Discovery_and_Engagement_Detailed"):
        day = (row.get("Date") or "").strip()
        if not day or day == "Date":
            continue
        disc_detail_rows.append((day, row))
        if max_disc_day is None or day > max_disc_day:
            max_disc_day = day

    cutoff_disc_day: str | None = None
    if max_disc_day:
        try:
            cutoff_disc_day = (date.fromisoformat(max_disc_day[:10]) - timedelta(days=89)).isoformat()
        except ValueError:
            cutoff_disc_day = None

    campaigns: dict[tuple[str, str], dict] = {}
    for day, row in disc_detail_rows:
        if cutoff_disc_day and day[:10] < cutoff_disc_day:
            continue
        campaign = (row.get("Campaign") or "").strip()
        page_title = (row.get("Page Title") or "").strip()
        page_type = (row.get("Page Type") or "").strip()
        if campaign.casefold() == "unavailable":
            campaign = ""
        if page_title.casefold() == "unavailable":
            page_title = ""
        if page_type.casefold() == "unavailable":
            page_type = ""
        name = campaign or page_title or page_type
        if not name:
            continue
        key = (name, page_type)
        entry = campaigns.setdefault(
            key,
            {"name": name, "page_type": page_type, "impressions": 0, "page_views": 0, "taps": 0},
        )
        cnt = num(row, "Counts")
        ev = (row.get("Event") or "").strip().casefold()
        if ev == "impression":
            entry["impressions"] += cnt
        elif ev == "page view":
            entry["page_views"] += cnt
        elif ev == "tap":
            entry["taps"] += cnt
    out["discovery_campaigns"] = sorted(
        campaigns.values(),
        key=lambda item: (-item["impressions"], -item["page_views"], -item["taps"], item["name"]),
    )[:20]

    # ⑭ 预订报告（App Store Pre-Order Standard）
    preorders: dict[str, dict] = {}
    for row in read_rows("App_Store_Pre-Order_Standard"):
        day = (row.get("Date") or "").strip()
        if not day or day == "Date":
            continue
        entry = preorders.setdefault(day, {"ordered": 0, "canceled": 0, "fulfilled": 0})
        ev = (row.get("Event") or row.get("Action") or "").strip().casefold()
        if ev:
            cnt = num(row, "Counts") if "Counts" in row else num(row, "Count")
            if "cancel" in ev:
                entry["canceled"] += cnt
            elif "fulfill" in ev:
                entry["fulfilled"] += cnt
            elif "order" in ev:
                entry["ordered"] += cnt
        else:
            entry["ordered"] += (
                num(row, "Ordered") or num(row, "Pre-Ordered") or num(row, "Orders")
            )
            entry["canceled"] += num(row, "Canceled") or num(row, "Cancelled")
            entry["fulfilled"] += num(row, "Fulfilled")
    out["preorder_daily"] = [{"date": d, **v} for d, v in sorted(preorders.items())]

    return out


# ── Subscriptions / Finance / Diagnostics 解析 ──────────────────────────


def _safe_int(row: dict, key: str) -> int:
    raw = (row.get(key) or "").replace(",", "").strip()
    if not raw:
        return 0
    try:
        return int(raw)
    except ValueError:
        try:
            return int(float(raw))
        except ValueError:
            return 0


def parse_subscription_tsv(tsv: str) -> dict[str, dict]:
    """SUBSCRIPTION SUMMARY TSV（version=1_3）→ 按 App Apple ID 汇总活跃订阅与产品明细。"""
    result: dict[str, dict] = {}
    products_by_app: dict[str, dict[str, dict]] = {}
    for row in csv.DictReader(io.StringIO(tsv.lstrip("\ufeff")), delimiter="\t"):
        app_id = (row.get("App Apple ID") or row.get("Apple Identifier") or "").strip()
        if not app_id:
            continue
        active_paid = (
            _safe_int(row, "Active Standard Price Subscriptions")
            + _safe_int(row, "Active Pay Up Front Introductory Offer Subscriptions")
            + _safe_int(row, "Active Pay As You Go Introductory Offer Subscriptions")
            + _safe_int(row, "Active Offer Code Subscriptions")
        )
        free_trial = _safe_int(row, "Active Free Trial Introductory Offer Subscriptions")
        billing_retry = _safe_int(row, "Billing Retry")
        grace_period = (
            _safe_int(row, "Grace Period")
            if "Grace Period" in row
            else (
                _safe_int(row, "Billing Grace Period")
                if "Billing Grace Period" in row
                else _safe_int(row, "Active Billing Grace Period Subscriptions")
            )
        )

        entry = result.setdefault(
            app_id,
            {
                "active_paid": 0,
                "free_trial": 0,
                "grace_period": 0,
                "billing_retry": 0,
                "products": [],
            },
        )
        entry["active_paid"] += active_paid
        entry["free_trial"] += free_trial
        entry["grace_period"] += grace_period
        entry["billing_retry"] += billing_retry

        sub_name = (row.get("Subscription Name") or "").strip()
        sub_id = (row.get("Subscription Apple ID") or "").strip()
        prod_key = sub_id or sub_name
        if prod_key:
            prod = products_by_app.setdefault(app_id, {}).setdefault(
                prod_key,
                {"name": sub_name or sub_id, "active_paid": 0, "free_trial": 0},
            )
            if sub_name and prod["name"] == sub_id:
                prod["name"] = sub_name
            prod["active_paid"] += active_paid
            prod["free_trial"] += free_trial

    for app_id, entry in result.items():
        entry["products"] = sorted(
            products_by_app.get(app_id, {}).values(),
            key=lambda p: (-(p["active_paid"] + p["free_trial"]), -p["active_paid"], p["name"]),
        )
    return result


_SUBSCRIPTION_EVENT_MAP = {
    "subscribe": "subscribe",
    "reactivate": "subscribe",
    "resubscribe": "subscribe",
    "start introductory offer": "trial_start",
    "start free trial": "trial_start",
    "free trial": "trial_start",
    "paid subscription from introductory offer": "trial_convert",
    "paid subscription from free trial": "trial_convert",
    "renew": "renew",
    "renewal": "renew",
    "cancel": "cancel",
    "cancel introductory offer": "cancel",
    "cancel free trial": "cancel",
    "refund": "refund",
}


def parse_subscription_event_tsv(tsv: str) -> dict[str, dict]:
    """SUBSCRIPTION_EVENT SUMMARY TSV（version=1_3）→ 按 App Apple ID 统计订阅事件。"""
    result: dict[str, dict] = {}
    for row in csv.DictReader(io.StringIO(tsv.lstrip("\ufeff")), delimiter="\t"):
        app_id = (row.get("App Apple ID") or row.get("Apple Identifier") or "").strip()
        if not app_id:
            continue
        raw_qty = (row.get("Quantity") or row.get("Units") or "").replace(",", "").strip()
        if raw_qty:
            try:
                qty = int(raw_qty)
            except ValueError:
                try:
                    qty = int(float(raw_qty))
                except ValueError:
                    continue
        else:
            qty = 1

        entry = result.setdefault(
            app_id,
            {
                "subscribe": 0,
                "trial_start": 0,
                "trial_convert": 0,
                "renew": 0,
                "cancel": 0,
                "refund": 0,
            },
        )
        event = (row.get("Event") or "").strip().lower()
        bucket = _SUBSCRIPTION_EVENT_MAP.get(event)
        if bucket:
            entry[bucket] += qty
    return result


def parse_finance_tsv(tsv: str) -> dict[str, list[dict]]:
    """FINANCIAL TSV → 按 (App Key, Currency) 聚合月度销量与分成（proceeds）。"""
    def period(row: dict) -> tuple[str, str] | None:
        try:
            start = datetime.strptime((row.get("Start Date") or "").strip(), "%m/%d/%Y").date()
            end = datetime.strptime((row.get("End Date") or "").strip(), "%m/%d/%Y").date()
        except ValueError:
            return None
        return (start.isoformat(), end.isoformat()) if start <= end else None

    by_app: dict[str, dict[str, dict]] = {}
    for row in csv.DictReader(io.StringIO(tsv.lstrip("\ufeff")), delimiter="\t"):
        start_date = (row.get("Start Date") or "").strip()
        if start_date.startswith("Total_"):
            continue
        app_key = (
            (row.get("Apple Identifier") or "").strip()
            or (row.get("SKU") or "").strip()
            or (row.get("Vendor Identifier") or "").strip()
            or (row.get("Title") or "").strip()
        )
        if not app_key:
            continue

        raw_qty = (row.get("Quantity") or row.get("Units") or "").replace(",", "").strip()
        raw_ext = (row.get("Extended Partner Share") or "").replace(",", "").strip()
        try:
            units = int(raw_qty) if raw_qty else 0
        except ValueError:
            try:
                units = int(Decimal(raw_qty))
            except (InvalidOperation, ValueError):
                continue
        try:
            proceeds = Decimal(raw_ext) if raw_ext else Decimal("0")
        except InvalidOperation:
            continue
        if not proceeds.is_finite():
            continue

        currency = (row.get("Partner Share Currency") or "").strip().upper() or "UNKNOWN"
        cur_entry = by_app.setdefault(app_key, {}).setdefault(
            currency, {"units": 0, "proceeds": Decimal("0"), "periods": set()}
        )
        cur_entry["units"] += units
        cur_entry["proceeds"] += proceeds
        cur_entry["periods"].add(period(row))

    out: dict[str, list[dict]] = {}
    for app_key, cur_map in by_app.items():
        items = []
        for cur, vals in cur_map.items():
            item = {
                "currency": cur,
                "units": vals["units"],
                "proceeds": float(vals["proceeds"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            }
            if len(vals["periods"]) == 1 and (bounds := next(iter(vals["periods"]))) is not None:
                item["period_start"], item["period_end"] = bounds
            items.append(item)
        items.sort(key=lambda item: (-item["proceeds"], item["currency"]))
        out[app_key] = items
    return out


DIAGNOSTIC_METRIC_CATEGORIES = {
    "LAUNCH", "HANG", "MEMORY", "DISK", "BATTERY", "TERMINATION",
}


def parse_perf_power_metrics(payload: dict) -> list[dict]:
    """解析 Apple perfPowerMetrics JSON → 按类别提取摘要性能指标。"""
    metrics_out: list[dict] = []
    if not isinstance(payload, dict):
        return metrics_out

    for product in payload.get("productData") or []:
        if not isinstance(product, dict):
            continue
        platform = product.get("platform")
        for category in product.get("metricCategories") or []:
            if not isinstance(category, dict):
                continue
            cat_id = (category.get("identifier") or "").strip().upper()
            if cat_id not in DIAGNOSTIC_METRIC_CATEGORIES:
                continue
            for metric in category.get("metrics") or []:
                if not isinstance(metric, dict):
                    continue
                metric_id = (metric.get("identifier") or "").strip()
                raw_unit = metric.get("unit")
                if isinstance(raw_unit, dict):
                    unit = raw_unit.get("displayName") or raw_unit.get("identifier") or ""
                else:
                    unit = str(raw_unit or "")
                datasets = [ds for ds in (metric.get("datasets") or []) if isinstance(ds, dict)]
                agg = [
                    ds for ds in datasets
                    if not (ds.get("filterCriteria") or {}).get("device")
                    or str((ds.get("filterCriteria") or {}).get("device", "")).startswith("all_")
                ]
                chosen = agg if agg else datasets[:1]
                for ds in chosen:
                    fc = ds.get("filterCriteria") or {}
                    percentile = fc.get("percentile")
                    device = fc.get("device")
                    for point in ds.get("points") or []:
                        if not isinstance(point, dict):
                            continue
                        value = point.get("value")
                        if value is None:
                            continue
                        metrics_out.append({
                            "category": cat_id,
                            "platform": platform,
                            "metric": metric_id,
                            "version": point.get("version"),
                            "value": value,
                            "unit": unit,
                            "percentile": percentile,
                            "device": device,
                        })
    return metrics_out


# ── Subscriber Cohorts / Offer Codes / ASO Helpers ─────────────────────


def _parse_event_date(raw: str | None) -> date | None:
    text = (raw or "").strip()
    if not text or text == "Event Date":
        return None
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            pass
    for fmt in ("%m/%d/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    return None


def _parse_decimal_opt(raw: str | None) -> Decimal | None:
    text = (raw or "").replace(",", "").strip()
    if not text:
        return None
    try:
        val = Decimal(text)
    except InvalidOperation:
        return None
    return val if val.is_finite() else None


def _add_months(ym: tuple[int, int], offset: int) -> tuple[int, int]:
    total = ym[0] * 12 + (ym[1] - 1) + offset
    return (total // 12, total % 12 + 1)


def parse_subscriber_cohorts(
    tsv_texts: Iterable[str],
    *,
    as_of: date | None = None,
) -> dict[str, dict]:
    """解析 Apple SUBSCRIBER DETAILED TSV（version=1_3）为按月留存与试用转化队列。

    隐私保证：Subscriber ID 仅在内存聚合期经 SHA-256 哈希，原始 ID 与哈希值均绝不落盘或输出。
    """
    # app_id -> sub_hash -> {"earliest": date, "had_trial": bool, "paid_months": set[(y, m)]}
    by_app: dict[str, dict[str, dict]] = {}
    global_max_ym: tuple[int, int] | None = None

    for tsv_text in tsv_texts:
        if not tsv_text:
            continue
        for row in csv.DictReader(io.StringIO(tsv_text.lstrip("\ufeff")), delimiter="\t"):
            app_id = (row.get("App Apple ID") or row.get("Apple Identifier") or "").strip()
            if not app_id or app_id == "App Apple ID":
                continue
            ev_date = _parse_event_date(row.get("Event Date"))
            if ev_date is None:
                continue
            raw_sub_id = (row.get("Subscriber ID") or "").strip()
            if not raw_sub_id:
                continue

            sub_hash = hashlib.sha256(raw_sub_id.encode("utf-8")).hexdigest()
            ev_ym = (ev_date.year, ev_date.month)
            if global_max_ym is None or ev_ym > global_max_ym:
                global_max_ym = ev_ym

            sub = by_app.setdefault(app_id, {}).get(sub_hash)
            if sub is None:
                sub = {"earliest": ev_date, "had_trial": False, "paid_months": set()}
                by_app[app_id][sub_hash] = sub
            elif ev_date < sub["earliest"]:
                sub["earliest"] = ev_date

            refund_val = (row.get("Refund") or "").strip().casefold()
            is_refund = refund_val in ("yes", "true", "1")
            qty_raw = row.get("Units") if (row.get("Units") or "").strip() else row.get("Quantity")
            qty_dec = _parse_decimal_opt(qty_raw)
            if qty_dec is not None and qty_dec < 0:
                is_refund = True

            if is_refund:
                continue

            price_val = _parse_decimal_opt(row.get("Customer Price"))
            proceeds_val = _parse_decimal_opt(row.get("Developer Proceeds"))
            intro_type = (row.get("Introductory Price Type") or "").strip()

            is_paid = (
                (proceeds_val is not None and proceeds_val > 0)
                or (price_val is not None and price_val > 0)
            )
            if is_paid:
                sub["paid_months"].add(ev_ym)

            is_trial = (
                "free trial" in intro_type.casefold()
                or (not is_paid and price_val is not None and price_val == 0)
            )
            if is_trial:
                sub["had_trial"] = True

    if not by_app:
        return {}

    max_ym = (as_of.year, as_of.month) if as_of is not None else global_max_ym
    assert max_ym is not None

    out: dict[str, dict] = {}
    for app_id, subs_map in by_app.items():
        cohorts_grouped: dict[tuple[int, int], list[dict]] = {}
        total_paid = 0
        for sub in subs_map.values():
            if sub["paid_months"]:
                total_paid += 1
            earliest: date = sub["earliest"]
            cohorts_grouped.setdefault((earliest.year, earliest.month), []).append(sub)

        cohort_rows: list[dict] = []
        for cohort_ym in sorted(cohorts_grouped)[-18:]:
            cohort_subs = cohorts_grouped[cohort_ym]
            if not cohort_subs:
                continue
            paid_subs = [s for s in cohort_subs if s["paid_months"]]
            paid_count = len(paid_subs)
            trial_starts = sum(1 for s in cohort_subs if s["had_trial"])
            trial_converted = sum(1 for s in cohort_subs if s["had_trial"] and s["paid_months"])
            conversion_pct = (
                round(trial_converted / trial_starts * 100, 1) if trial_starts > 0 else None
            )

            retention: list[float] = []
            if paid_count > 0:
                for offset in range(13):
                    target_ym = _add_months(cohort_ym, offset)
                    if target_ym > max_ym:
                        break
                    if offset == 0:
                        retention.append(100.0)
                    else:
                        retained = sum(1 for s in paid_subs if target_ym in s["paid_months"])
                        retention.append(round(retained / paid_count * 100, 1))

            cohort_rows.append({
                "cohort_month": f"{cohort_ym[0]:04d}-{cohort_ym[1]:02d}",
                "subscribers": len(cohort_subs),
                "paid_subscribers": paid_count,
                "trial_starts": trial_starts,
                "trial_converted": trial_converted,
                "conversion_pct": conversion_pct,
                "retention": retention,
            })

        out[app_id] = {
            "cohorts": cohort_rows,
            "total_subscribers": len(subs_map),
            "paid_subscribers": total_paid,
        }
    return out


def parse_offer_code_tsv(tsv_text: str) -> dict[str, list[dict]]:
    """解析 Apple SUBSCRIPTION_OFFER_CODE_REDEMPTION SUMMARY TSV（version=1_3）。"""
    if not tsv_text:
        return {}
    # app_id -> (code, offer_name, subscription) -> {"redemptions": int, "by_country": dict[str, int]}
    grouped: dict[str, dict[tuple[str, str, str], dict]] = {}

    for row in csv.DictReader(io.StringIO(tsv_text.lstrip("\ufeff")), delimiter="\t"):
        app_id = (row.get("App Apple ID") or row.get("Apple Identifier") or "").strip()
        if not app_id or app_id == "App Apple ID":
            continue
        code = (row.get("Offer Code") or "").strip()
        offer_name = (
            (row.get("Offer Reference Name") or "").strip()
            or (row.get("Offer Name") or "").strip()
        )
        subscription = (row.get("Subscription Name") or "").strip()
        if not code and not offer_name:
            continue

        country = (
            (row.get("Country") or "").strip()
            or (row.get("Territory") or "").strip()
            or (row.get("Country Code") or "").strip()
        )
        redemptions = 0
        for col in ("Redemptions", "Active Standard Price Subscriptions", "Quantity", "Units"):
            if col in row and (row.get(col) or "").strip():
                redemptions = _safe_int(row, col)
                break

        key = (code, offer_name, subscription)
        entry = grouped.setdefault(app_id, {}).setdefault(
            key, {"redemptions": 0, "by_country": {}}
        )
        entry["redemptions"] += redemptions
        if country:
            by_c = entry["by_country"]
            by_c[country] = by_c.get(country, 0) + redemptions

    out: dict[str, list[dict]] = {}
    for app_id, items_map in grouped.items():
        rows: list[dict] = []
        for (code, offer_name, subscription), vals in items_map.items():
            by_c: dict[str, int] = vals["by_country"]
            top_country: str | None = None
            if by_c:
                top_country = min(by_c.items(), key=lambda kv: (-kv[1], kv[0]))[0]
            rows.append({
                "code": code,
                "offer_name": offer_name,
                "subscription": subscription,
                "redemptions": vals["redemptions"],
                "top_country": top_country,
            })
        rows.sort(key=lambda r: (-r["redemptions"], r["code"], r["offer_name"], r["subscription"]))
        out[app_id] = rows
    return out


def merge_aso_snapshot(
    existing: dict | None,
    today_str: str,
    chart_hits: dict[str, dict[str, int | None]],
    keyword_hits: dict[str, dict[str, int | None]],
    *,
    countries: list[str],
    keywords_config: list[str],
    updated_at: str,
) -> dict:
    """将当日 ASO 榜单与关键词排名幂等合并到历史序列中（按日期 upsert，每条序列最多保留 365 天）。"""
    prev = existing if isinstance(existing, dict) else {}

    # 1) 榜单序列（charts: {cc: [{"date", "free_rank", "paid_rank"}]})
    prev_charts = prev.get("charts") if isinstance(prev.get("charts"), dict) else {}
    merged_charts: dict[str, list[dict]] = {}
    all_chart_ccs = list(dict.fromkeys([*prev_charts.keys(), *chart_hits.keys()]))
    for cc in all_chart_ccs:
        by_date: dict[str, dict] = {}
        raw_series = prev_charts.get(cc)
        if isinstance(raw_series, list):
            for item in raw_series:
                if isinstance(item, dict) and item.get("date"):
                    d = str(item["date"])
                    by_date[d] = {
                        "date": d,
                        "free_rank": item.get("free_rank"),
                        "paid_rank": item.get("paid_rank"),
                    }
        if cc in chart_hits and isinstance(chart_hits[cc], dict):
            hit = chart_hits[cc]
            by_date[today_str] = {
                "date": today_str,
                "free_rank": hit.get("free_rank"),
                "paid_rank": hit.get("paid_rank"),
            }
        merged_charts[cc] = [by_date[d] for d in sorted(by_date)[-365:]]

    # 2) 关键词序列（keywords: {cc: {kw: [{"date", "rank"}]}})
    prev_keywords = prev.get("keywords") if isinstance(prev.get("keywords"), dict) else {}
    merged_keywords: dict[str, dict[str, list[dict]]] = {}
    all_kw_ccs = list(dict.fromkeys([*prev_keywords.keys(), *keyword_hits.keys()]))
    for cc in all_kw_ccs:
        prev_cc_kws = prev_keywords.get(cc) if isinstance(prev_keywords.get(cc), dict) else {}
        new_cc_kws = keyword_hits.get(cc) if isinstance(keyword_hits.get(cc), dict) else {}
        all_kws = list(dict.fromkeys([*prev_cc_kws.keys(), *new_cc_kws.keys()]))
        cc_out: dict[str, list[dict]] = {}
        for kw in all_kws:
            by_date = {}
            raw_series = prev_cc_kws.get(kw)
            if isinstance(raw_series, list):
                for item in raw_series:
                    if isinstance(item, dict) and item.get("date"):
                        d = str(item["date"])
                        by_date[d] = {"date": d, "rank": item.get("rank")}
            if kw in new_cc_kws:
                by_date[today_str] = {"date": today_str, "rank": new_cc_kws[kw]}
            cc_out[kw] = [by_date[d] for d in sorted(by_date)[-365:]]
        merged_keywords[cc] = cc_out

    return {
        "countries": list(countries),
        "keywords_config": list(keywords_config),
        "keywords": merged_keywords,
        "charts": merged_charts,
        "_updated_at": updated_at,
    }
