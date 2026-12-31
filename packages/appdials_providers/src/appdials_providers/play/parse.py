"""Play 批量报告 CSV → 看板序列。纯函数，离线可测。

由旧 metrics/play.py 的 parse_gcs_reports 迁入，逻辑一行未改。
这里每个口径处理都对应一次踩坑，改动前先读注释。
"""

from __future__ import annotations

import csv
import io
import math
import re
import zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Callable, Iterable
from urllib.parse import unquote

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
                                        if e["visitors"] > 0 else None)}

    out["store_traffic_daily"] = [with_rate(traffic[k]) for k in sorted(traffic)]
    out["store_traffic_by_source"] = sorted((with_rate(s) for s in by_source.values()),
                                            key=lambda x: -x["visitors"])

    # 获客漏斗按国家/地区拆解（取前 30）
    by_country: dict[str, dict] = {}
    for row in read_rows("store_performance", "country"):
        norm = _norm_row(row)
        if norm.get("date", "").lower() == "date":
            continue
        country = _col(norm, "Country", "Country / Region", "Country/Region", "Country Code")
        if country.lower() in _IGNORED_COUNTRY_NAMES:
            continue
        visitors = _parse_int(_col(norm, "Store listing visitors", "Store Listing Visitors", "Visitors"))
        acq = _parse_int(_col(norm, "Store listing acquisitions", "Store Listing Acquisitions", "Acquisitions"))
        c = by_country.setdefault(
            country,
            {"name": country, "visitors": 0, "acquisitions": 0},
        )
        c["visitors"] += visitors
        c["acquisitions"] += acq

    out["store_traffic_by_country"] = sorted(
        (with_rate(c) for c in by_country.values()),
        key=lambda x: (-x["visitors"], -x["acquisitions"], x["name"]),
    )[:30]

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
            link = row.get("Review Link") or ""
            match = re.search(r"[#&?](?:ReviewPlace:id|reviewId)=([^&#]+)", link)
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
                "reply_updated": row.get("Developer Reply Date and Time") or "",
                "_reported_review_id": unquote(match.group(1)) if match else "",
            }
    return out


# ── 收入 / 结算 / 订阅解析 ──────────────────────────────────────────────


def _decode_csv_bytes(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace").lstrip("\ufeff")
    return raw.decode("utf-8-sig", "replace")


def _iter_csv_tables(sources) -> Iterable[tuple[str, list[dict]]]:
    """把 ZIP 原始字节、CSV 文本或 (文件名, 数据) 序列统一展开为 (来源名, 行列表)。"""
    if sources is None:
        return
    items = sources() if callable(sources) else sources
    for entry in items or ():
        if isinstance(entry, tuple) and len(entry) == 2 and isinstance(entry[0], str):
            hint_name, payload = entry
        else:
            hint_name, payload = "", entry

        if isinstance(payload, str):
            yield hint_name, rows_from_csv_text(payload.lstrip("\ufeff"))
        elif isinstance(payload, (bytes, bytearray)):
            raw = bytes(payload)
            if zipfile.is_zipfile(io.BytesIO(raw)):
                try:
                    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                        members = [
                            info.filename for info in zf.infolist()
                            if not info.is_dir() and not info.filename.startswith("__MACOSX/")
                        ]
                        csv_members = [m for m in members if m.lower().endswith(".csv")]
                        for name in sorted(csv_members or members):
                            yield (name or hint_name), rows_from_csv_text(_decode_csv_bytes(zf.read(name)))
                except zipfile.BadZipFile:
                    continue
            else:
                yield hint_name, rows_from_csv_text(_decode_csv_bytes(raw))


def _norm_row(row: dict) -> dict[str, str]:
    return {
        k.strip().lower(): (v.strip() if isinstance(v, str) else str(v).strip())
        for k, v in row.items()
        if k and v is not None
    }


def _col(norm: dict[str, str], *names: str) -> str:
    for name in names:
        val = norm.get(name.lower(), "")
        if val:
            return val
    return ""


def _parse_iso_date(raw: str) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", text)
    if m:
        try:
            return date.fromisoformat(m.group(1)).isoformat()
        except ValueError:
            return None
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%m/%d/%Y", "%Y/%m/%d", "%d %b %Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _parse_month(raw: str) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    m = re.fullmatch(r"(\d{4})-?(0[1-9]|1[0-2])", text)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    day = _parse_iso_date(text)
    return day[:7] if day else None


def _month_from_name(name: str) -> str | None:
    if not name:
        return None
    m = re.search(r"(20\d{2})[-_]?(0[1-9]|1[0-2])", name)
    return f"{m.group(1)}-{m.group(2)}" if m else None


def _parse_decimal(raw: str) -> Decimal | None:
    cleaned = (raw or "").replace(",", "").strip()
    if not cleaned:
        return None
    try:
        val = Decimal(cleaned)
    except InvalidOperation:
        return None
    return val if val.is_finite() else None


def _money_float(val: Decimal) -> float:
    q = val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return 0.0 if q == 0 else float(q)


def _parse_int(raw) -> int:
    if raw is None or raw == "":
        return 0
    if isinstance(raw, bool):
        return int(raw)
    if isinstance(raw, (int, float)):
        return int(round(raw))
    try:
        return int(float(str(raw).replace(",", "").strip()))
    except ValueError:
        return 0


_IGNORED_COUNTRY_NAMES = frozenset({
    "",
    "total",
    "all",
    "all countries",
    "all regions",
    "summary",
    "--",
    "-",
    "country",
    "country / region",
    "country/region",
})


def _expand_rows(source) -> list[dict]:
    raw = source() if callable(source) else (source or ())
    expanded: list[dict] = []
    for item in raw or ():
        if isinstance(item, str):
            expanded.extend(rows_from_csv_text(item.lstrip("\ufeff")))
        elif isinstance(item, dict):
            expanded.append(item)
    return expanded


def _finalize_currencies(totals: dict[str, Decimal]) -> dict[str, float]:
    return {ccy: _money_float(totals[ccy]) for ccy in sorted(totals)}


def parse_play_commerce(
    read_sales_csvs,
    read_earnings_csvs,
    read_sub_rows,
    package: str,
    *,
    permission_denied: bool = False,
    read_buyers_rows=(),
    read_sub_country_rows=(),
) -> dict:
    """解析 Google Play 收入（salesreport ZIP + earnings ZIP）与订阅（stats/subscriptions）。

    纯函数，离线可测：
      · read_sales_csvs / read_earnings_csvs 可为无参 callable 或直接可迭代对象，
        元素支持原始 ZIP 字节（自动兼容内嵌 UTF-8 / UTF-16 CSV）、明文 CSV 或 (文件名, 数据) 元组
      · read_sub_rows 可为无参 callable 或直接行列表（来自 stats/subscriptions/ overview）
      · 严格保留各原始币种明细（sales_by_currency / proceeds_by_currency），绝不臆造汇率；
        sales_usd / proceeds_usd 仅汇总币种明确为 USD 的行，无 USD 交易时为 None
    """
    pkg = (package or "").strip()

    daily: dict[str, dict] = {}
    products: dict[str, dict] = {}

    for _name, rows in _iter_csv_tables(read_sales_csvs):
        for raw_row in rows:
            norm = _norm_row(raw_row)
            row_prod = _col(norm, "Product id", "Product ID")
            row_pkg = _col(norm, "Package ID", "Package id", "Package Name")
            if pkg and pkg not in (row_prod, row_pkg):
                continue

            day = _parse_iso_date(_col(norm, "Order Charged Date", "Transaction Date", "Date"))
            if not day:
                continue

            status = _col(norm, "Financial Status").lower()
            sale_ccy = _col(norm, "Currency of Sale", "Buyer Currency").upper()
            sale_amt = _parse_decimal(_col(norm, "Charged Amount") or _col(norm, "Item Price"))
            merchant_ccy = (_col(norm, "Merchant Currency") or sale_ccy).upper()
            proceeds_amt = _parse_decimal(_col(norm, "Amount (Merchant Currency)"))

            is_refund = (
                (status.startswith("refund") or status.startswith("chargeback"))
                and "reversal" not in status
            )
            is_voided = status == "voided"
            if not status:
                ref_amt = proceeds_amt if proceeds_amt is not None else sale_amt
                is_refund = ref_amt is not None and ref_amt < 0
            is_order = (
                status in ("charged", "charge")
                or (not status and not is_refund)
            )

            sku = _col(norm, "SKU ID", "Sku Id", "Sku ID")
            product_id = sku or (row_prod if (row_prod and row_prod != pkg) else (row_prod or pkg))
            product_name = _col(norm, "Product Title", "Product Name") or product_id or "未知"

            day_entry = daily.setdefault(
                day,
                {
                    "date": day,
                    "orders": 0,
                    "refunds": 0,
                    "sales_by_currency": {},
                    "proceeds_by_currency": {},
                },
            )
            prod_entry = products.setdefault(
                product_id,
                {
                    "product_id": product_id,
                    "name": product_name,
                    "orders": 0,
                    "refunds": 0,
                    "proceeds_by_currency": {},
                },
            )
            if prod_entry["name"] in ("", "未知", product_id) and product_name not in ("", "未知", product_id):
                prod_entry["name"] = product_name

            if not is_voided:
                if is_refund:
                    day_entry["refunds"] += 1
                    prod_entry["refunds"] += 1
                elif is_order:
                    day_entry["orders"] += 1
                    prod_entry["orders"] += 1

            if sale_amt is not None and sale_ccy:
                if is_refund and sale_amt > 0:
                    sale_amt = -sale_amt
                s_map = day_entry["sales_by_currency"]
                s_map[sale_ccy] = s_map.get(sale_ccy, Decimal(0)) + sale_amt

            if proceeds_amt is not None and merchant_ccy:
                if is_refund and proceeds_amt > 0:
                    proceeds_amt = -proceeds_amt
                p_day = day_entry["proceeds_by_currency"]
                p_day[merchant_ccy] = p_day.get(merchant_ccy, Decimal(0)) + proceeds_amt
                p_prod = prod_entry["proceeds_by_currency"]
                p_prod[merchant_ccy] = p_prod.get(merchant_ccy, Decimal(0)) + proceeds_amt

    daily_out: list[dict] = []
    for day in sorted(daily):
        e = daily[day]
        sales_ccy = _finalize_currencies(e["sales_by_currency"])
        proceeds_ccy = _finalize_currencies(e["proceeds_by_currency"])
        daily_out.append({
            "date": day,
            "orders": e["orders"],
            "refunds": e["refunds"],
            "sales_by_currency": sales_ccy,
            "proceeds_by_currency": proceeds_ccy,
            "sales_usd": sales_ccy.get("USD"),
            "proceeds_usd": proceeds_ccy.get("USD"),
        })

    products_out: list[dict] = []
    for p in products.values():
        proceeds_ccy = _finalize_currencies(p["proceeds_by_currency"])
        products_out.append({
            "product_id": p["product_id"],
            "name": p["name"],
            "orders": p["orders"],
            "refunds": p["refunds"],
            "proceeds_by_currency": proceeds_ccy,
            "proceeds_usd": proceeds_ccy.get("USD"),
        })
    products_out.sort(key=lambda x: (-(x["proceeds_usd"] or 0.0), -x["orders"], x["product_id"]))

    # ── 月度结算（earnings/） ──
    earnings: dict[tuple[str, str], Decimal] = {}
    earnings_types: dict[tuple[str, str, str, str], tuple[Decimal, int]] = {}
    pkg_col_keys = ("product id", "package id", "package name")
    for source_name, rows in _iter_csv_tables(read_earnings_csvs):
        fallback_month = _month_from_name(source_name)
        for raw_row in rows:
            norm = _norm_row(raw_row)
            has_pkg_col = any(k in norm for k in pkg_col_keys)
            if pkg and has_pkg_col:
                row_prod = _col(norm, "Product id", "Product ID")
                row_pkg = _col(norm, "Package ID", "Package id", "Package Name")
                if pkg not in (row_prod, row_pkg):
                    continue

            month = (
                _parse_month(_col(norm, "Month"))
                or fallback_month
                or _parse_month(_col(norm, "Transaction Date", "Order Charged Date", "Date"))
            )
            currency = _col(norm, "Merchant Currency", "Currency", "Currency of Sale", "Buyer Currency").upper()
            amount = _parse_decimal(_col(norm, "Amount (Merchant Currency)", "Amount", "Charged Amount"))
            if not month or not currency or amount is None:
                continue
            key = (month, currency)
            earnings[key] = earnings.get(key, Decimal(0)) + amount
            transaction_type = _col(norm, "Transaction Type") or "Unclassified"
            fee_description = _col(norm, "Fee Description")
            type_key = (month, currency, transaction_type, fee_description)
            aggregate, count = earnings_types.get(type_key, (Decimal(0), 0))
            earnings_types[type_key] = (aggregate + amount, count + 1)

    earnings_monthly = [
        {"month": month, "currency": currency, "amount": _money_float(total)}
        for (month, currency), total in sorted(earnings.items())
    ]

    # ── 订阅日序列（stats/subscriptions/ overview） ──
    sub_rows_expanded = _expand_rows(read_sub_rows)

    subs_by_key: dict[tuple[str, str, str, str], tuple[int, int, int]] = {}
    for raw_row in sub_rows_expanded:
        norm = _norm_row(raw_row)
        row_pkg = _col(norm, "Package Name", "Package ID")
        if pkg and row_pkg and row_pkg != pkg:
            continue
        day = _parse_iso_date(_col(norm, "Date"))
        if not day:
            continue
        sub_id = _col(norm, "Subscription ID", "Product ID")
        active = _parse_int(_col(norm, "Active subscriptions", "Active Subscriptions"))
        new = _parse_int(_col(norm, "New subscriptions", "New Subscriptions"))
        cancelled = _parse_int(_col(
            norm,
            "Cancelled subscriptions",
            "Canceled subscriptions",
            "Cancelled Subscriptions",
            "Canceled Subscriptions",
        ))
        base_plan = _col(norm, "Base Plan ID")
        offer = _col(norm, "Offer ID")
        subs_by_key[(day, sub_id, base_plan, offer)] = (active, new, cancelled)

    subs_daily: dict[str, dict[str, int]] = {}
    plans_daily = []
    for (day, sub_id, base_plan, offer), (active, new, cancelled) in sorted(subs_by_key.items()):
        agg = subs_daily.setdefault(day, {"active": 0, "new": 0, "cancelled": 0})
        agg["active"] += active
        agg["new"] += new
        agg["cancelled"] += cancelled
        plans_daily.append({
            "date": day, "product_id": sub_id, "base_plan": base_plan, "offer": offer,
            "active": active, "new": new, "cancelled": cancelled,
        })

    subscriptions_daily = [
        {"date": d, **subs_daily[d]}
        for d in sorted(subs_daily)
    ]

    # ── 买家日序列（stats/buyers_7d/*_overview.csv） ──
    buyers_by_key: dict[tuple[str, str], tuple[int, int, int]] = {}
    for raw_row in _expand_rows(read_buyers_rows):
        norm = _norm_row(raw_row)
        row_pkg = _col(norm, "Package Name", "Package ID")
        if pkg and row_pkg and row_pkg != pkg:
            continue
        day = _parse_iso_date(_col(norm, "Date"))
        if not day:
            continue
        sub_key = _col(norm, "SKU ID", "Product ID")
        buyers_raw = _col(norm, "Buyers", "Total buyers", "Unique buyers", "7-day buyers")
        first_time = _parse_int(_col(
            norm,
            "New buyers",
            "First-time buyers",
            "First time buyers",
        ))
        repeat = _parse_int(_col(
            norm,
            "Returning buyers",
            "Repeat buyers",
        ))
        buyers = _parse_int(buyers_raw) if buyers_raw else (first_time + repeat)
        buyers_by_key[(day, sub_key)] = (buyers, first_time, repeat)

    buyers_agg: dict[str, dict[str, int]] = {}
    for (day, _sub_key), (buyers, first_time, repeat) in buyers_by_key.items():
        agg = buyers_agg.setdefault(day, {"buyers": 0, "first_time": 0, "repeat": 0})
        agg["buyers"] += buyers
        agg["first_time"] += first_time
        agg["repeat"] += repeat

    buyers_daily = [
        {"date": d, **buyers_agg[d]}
        for d in sorted(buyers_agg)
    ]

    # ── 订阅按国家/地区拆解（stats/subscriptions/*_country.csv） ──
    # Active 是存量快照（取最新一天），New / Cancelled 是日流量（近 30 天累加）
    sub_country_by_key: dict[tuple[str, str, str, str, str], tuple[int, int, int]] = {}
    for raw_row in _expand_rows(read_sub_country_rows):
        norm = _norm_row(raw_row)
        row_pkg = _col(norm, "Package Name", "Package ID")
        if pkg and row_pkg and row_pkg != pkg:
            continue
        day = _parse_iso_date(_col(norm, "Date"))
        if not day:
            continue
        country = _col(norm, "Country", "Country / Region", "Country/Region", "Country Code")
        if country.lower() in _IGNORED_COUNTRY_NAMES:
            continue
        sub_id = _col(norm, "Subscription ID", "Product ID")
        active = _parse_int(_col(norm, "Active subscriptions", "Active Subscriptions"))
        new = _parse_int(_col(norm, "New subscriptions", "New Subscriptions"))
        cancelled = _parse_int(_col(
            norm,
            "Cancelled subscriptions",
            "Canceled subscriptions",
            "Cancelled Subscriptions",
            "Canceled Subscriptions",
        ))
        base_plan = _col(norm, "Base Plan ID")
        offer = _col(norm, "Offer ID")
        sub_country_by_key[(day, country, sub_id, base_plan, offer)] = (active, new, cancelled)

    subscriptions_by_country: list[dict] = []
    plans_by_country = []
    if sub_country_by_key:
        latest_day = max(key[0] for key in sub_country_by_key)
        cutoff_day = (date.fromisoformat(latest_day) - timedelta(days=29)).isoformat()
        by_country_sub: dict[str, dict[str, int]] = {}
        for (day, country, sub_id, base_plan, offer), (active, new, cancelled) in sorted(sub_country_by_key.items()):
            if day < cutoff_day or day > latest_day:
                continue
            plans_by_country.append({
                "date": day, "country": country, "product_id": sub_id, "base_plan": base_plan,
                "offer": offer, "active": active, "new": new, "cancelled": cancelled,
            })
            entry = by_country_sub.setdefault(country, {"active": 0, "new": 0, "cancelled": 0})
            if day == latest_day:
                entry["active"] += active
            entry["new"] += new
            entry["cancelled"] += cancelled

        subscriptions_by_country = sorted(
            (
                {"country": country, **vals}
                for country, vals in by_country_sub.items()
                if vals["active"] or vals["new"] or vals["cancelled"]
            ),
            key=lambda x: (-x["active"], -x["new"], x["country"]),
        )[:20]

    return {
        "_updated_at": now_iso(),
        "permission_denied": bool(permission_denied),
        "daily": daily_out,
        "products": products_out,
        "earnings_monthly": earnings_monthly,
        "earnings_by_transaction_type": [
            {"date": f"{month}-01", "currency": currency, "transaction_type": kind,
             "fee_description": fee, "amount": _money_float(amount), "count": count}
            for (month, currency, kind, fee), (amount, count) in sorted(earnings_types.items())
        ],
        "subscriptions_daily": subscriptions_daily,
        "subscriptions_plans_daily": plans_daily,
        "buyers_daily": buyers_daily,
        "subscriptions_by_country": subscriptions_by_country,
        "subscriptions_plans_by_country": plans_by_country,
    }


# ── Android vitals 解析 ──────────────────────────────────────────────────


def _vitals_metric_value(metric_entry: dict) -> float | None:
    dv = metric_entry.get("decimalValue")
    raw = dv.get("value") if isinstance(dv, dict) else (dv if dv is not None else metric_entry.get("value"))
    if raw is None or raw == "":
        return None
    try:
        value = float(raw)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def _vitals_row_date(start_time) -> str | None:
    if isinstance(start_time, str):
        return _parse_iso_date(start_time)
    if isinstance(start_time, dict):
        y, m, d = start_time.get("year"), start_time.get("month"), start_time.get("day")
        if y and m and d:
            try:
                return date(int(y), int(m), int(d)).isoformat()
            except ValueError:
                return None
    return None


def _vitals_row_dimensions(row: dict) -> dict[str, str]:
    dimensions: dict[str, str] = {}
    for entry in row.get("dimensions") or ():
        if isinstance(entry, dict) and entry.get("dimension"):
            value = entry.get("stringValue", entry.get("int64Value"))
            if value is not None:
                dimensions[entry["dimension"]] = str(value)
    return dimensions


def _extract_version(val) -> str | None:
    if isinstance(val, dict):
        code = val.get("versionCode")
        return str(code) if code is not None and code != "" else None
    if val is not None and val != "":
        return str(val)
    return None


def parse_vitals(vitals_state: dict) -> dict:
    """把 Play Developer Reporting API 的原始响应整理为日序列 + 异常问题清单。

    纯函数，离线可测：
      · 合并 crashRateMetricSet / anrRateMetricSet / slowStartRateMetricSet /
        slowRenderingRateMetricSet，按 startTime（YYYY-MM-DD）对齐
      · 比率（0..1）统一转为百分比（round(val * 100, 3)），缺失保留 None 不补 0
      · 解析 errorIssues.errorIssues 为精简的问题列表
    """
    state = vitals_state if isinstance(vitals_state, dict) else {}
    by_date: dict[str, dict] = {}

    metric_specs = {
        "crashRateMetricSet": {
            "crashRate": "crash_rate_pct",
            "userPerceivedCrashRate": "user_perceived_crash_rate_pct",
            "userPerceivedCrashRate7dUserWeighted": "user_perceived_crash_rate_7d_pct",
            "userPerceivedCrashRate28dUserWeighted": "user_perceived_crash_rate_28d_pct",
        },
        "anrRateMetricSet": {
            "anrRate": "anr_rate_pct",
            "userPerceivedAnrRate": "user_perceived_anr_rate_pct",
            "userPerceivedAnrRate7dUserWeighted": "user_perceived_anr_rate_7d_pct",
            "userPerceivedAnrRate28dUserWeighted": "user_perceived_anr_rate_28d_pct",
        },
        "slowStartRateMetricSet": {"slowStartRate": "slow_start_pct"},
        "slowRenderingRateMetricSet": {
            "slowRenderingRate": "slow_rendering_pct",
            "slowRenderingRate20Fps": "slow_rendering_20fps_pct",
            "slowRenderingRate30Fps": "slow_rendering_30fps_pct",
        },
        "excessiveWakeupRateMetricSet": {"excessiveWakeupRate": "excessive_wakeup_pct"},
        "stuckBackgroundWakelockRateMetricSet": {
            "stuckBackgroundWakelockRate": "stuck_wakelock_pct",
            "stuckBgWakelockRate": "stuck_wakelock_pct",
        },
        "lmkRateMetricSet": {"lmkRate": "lmk_rate_pct", "userPerceivedLmkRate": "lmk_rate_pct"},
    }

    for set_key, fields in metric_specs.items():
        payload = state.get(set_key)
        if not isinstance(payload, dict):
            continue
        for row in payload.get("rows") or ():
            if not isinstance(row, dict):
                continue
            day = _vitals_row_date(row.get("startTime"))
            if not day:
                continue
            dimensions = _vitals_row_dimensions(row)
            if dimensions and (set_key != "slowStartRateMetricSet" or set(dimensions) != {"startType"}):
                continue
            m_map: dict[str, float] = {}
            for m in row.get("metrics") or ():
                if not isinstance(m, dict) or not m.get("metric"):
                    continue
                val = _vitals_metric_value(m)
                if val is not None:
                    m_map[m["metric"]] = val

            entry = by_date.setdefault(
                day,
                {
                    "date": day,
                    "crash_rate_pct": None,
                    "anr_rate_pct": None,
                    "slow_start_pct": None,
                    "slow_rendering_pct": None,
                    "excessive_wakeup_pct": None,
                    "stuck_wakelock_pct": None,
                    "lmk_rate_pct": None,
                    "distinct_users": None,
                },
            )

            for metric, out_field in fields.items():
                if metric not in m_map:
                    continue
                if start_type := dimensions.get("startType"):
                    if start_type not in {"COLD", "WARM", "HOT"}:
                        continue
                    out_field = f"slow_start_{start_type.lower()}_pct"
                entry[out_field] = round(m_map[metric] * 100, 3)

            if set_key == "crashRateMetricSet" and "distinctUsers" in m_map:
                entry["distinct_users"] = round(m_map["distinctUsers"])

    vitals_daily = [by_date[d] for d in sorted(by_date)]

    raw_issues = state.get("errorIssues")
    if isinstance(raw_issues, dict):
        issues_list = raw_issues.get("errorIssues") or ()
    elif isinstance(raw_issues, list):
        issues_list = raw_issues
    else:
        issues_list = ()

    error_issues: list[dict] = []
    for issue in issues_list:
        if not isinstance(issue, dict):
            continue
        name = str(issue.get("name") or "")
        issue_id = str(issue.get("id") or (name.rsplit("/", 1)[-1] if name else ""))
        reports_raw = issue.get("errorReportCount")
        if reports_raw is None:
            reports_raw = issue.get("errorReports")
        first_ver = issue.get("firstAppVersion")
        if first_ver is None:
            first_ver = issue.get("firstVersion")
        last_ver = issue.get("lastAppVersion")
        if last_ver is None:
            last_ver = issue.get("lastVersion")

        error_issues.append({
            "id": issue_id,
            "type": str(issue.get("type") or ""),
            "cause": str(issue.get("cause") or ""),
            "location": str(issue.get("location") or ""),
            "distinct_users": _parse_int(issue.get("distinctUsers")),
            "error_reports": _parse_int(reports_raw),
            "first_version": _extract_version(first_ver),
            "last_version": _extract_version(last_ver),
        })

    raw_anomalies = state.get("anomalies")
    if isinstance(raw_anomalies, dict):
        anomalies_list = raw_anomalies.get("anomalies") or ()
    elif isinstance(raw_anomalies, list):
        anomalies_list = raw_anomalies
    else:
        anomalies_list = ()

    vitals_anomalies: list[dict] = []
    for item in anomalies_list:
        if not isinstance(item, dict):
            continue
        raw_ms = str(item.get("metricSet") or item.get("metric_set") or "")
        metric_set = raw_ms.rsplit("/", 1)[-1] if raw_ms else ""
        metric_raw = item.get("metric")
        if isinstance(metric_raw, dict):
            metric_name = str(metric_raw.get("metric") or "")
        else:
            metric_name = str(metric_raw or "")

        timeline = item.get("timelineSpec") if isinstance(item.get("timelineSpec"), dict) else {}
        start_date = _vitals_row_date(
            timeline.get("startTime") or item.get("startTime") or item.get("startDate")
        )
        end_date = _vitals_row_date(
            timeline.get("endTime") or item.get("endTime") or item.get("endDate")
        )

        raw_dims = item.get("dimensions")
        dims: dict[str, str] = {}
        if isinstance(raw_dims, dict):
            for k, v in raw_dims.items():
                if k and v is not None and str(v) != "":
                    dims[str(k)] = str(v)
        elif isinstance(raw_dims, list):
            for d in raw_dims:
                if not isinstance(d, dict):
                    continue
                dim_key = str(d.get("dimension") or d.get("name") or "").strip()
                if not dim_key:
                    continue
                val = None
                for vk in ("stringValue", "int64Value", "valueLabel", "value"):
                    cand = d.get(vk)
                    if cand is not None and str(cand) != "":
                        val = str(cand)
                        break
                if val is not None:
                    dims[dim_key] = val

        vitals_anomalies.append({
            "name": str(item.get("name") or ""),
            "metric_set": metric_set,
            "metric": metric_name,
            "start_date": start_date,
            "end_date": end_date,
            "dimensions": dims,
        })

    return {
        "vitals_daily": vitals_daily,
        "error_issues": error_issues,
        "vitals_anomalies": vitals_anomalies,
    }
