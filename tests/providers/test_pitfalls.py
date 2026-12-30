"""用合成报告验证数据采集和解析的边界情况。"""

from __future__ import annotations

import json
from datetime import date
from unittest.mock import Mock

import pytest

from appdials_providers.apple.parse import parse_sales_tsv, pending_sales_days
from appdials_providers.play.parse import parse_gcs_reports


def test_empty_records_retried_within_10_days():
    """苹果报告可能延迟生成，需要重试近期的 _empty 记录。"""
    end = date(2026, 8, 6)
    days = {
        "2026-08-05": {"_empty": True},   # 1 天前 → 必须重试
        "2026-08-01": {"_empty": True},   # 5 天前 → 必须重试
        "2026-07-20": {"_empty": True},   # 17 天前 → 不再重试（真的没数据）
        "2026-08-04": {"units": 1},       # 有数据 → 不重试
    }
    pending = pending_sales_days(days, end=end, backfill_days=30)
    assert "2026-08-05" in pending
    assert "2026-08-01" in pending
    assert "2026-07-20" not in pending
    assert "2026-08-04" not in pending
    # 没请求过的日期都在
    assert "2026-08-06" in pending


def test_sales_tsv_is_account_level():
    """一份 TSV 含账号下全部 App——这是 apple.sales 必须是 connection 级的原因。"""
    tsv = (
        "Provider\tApple Identifier\tTitle\tProduct Type Identifier\tUnits\tCountry Code\n"
        "APPLE\t111\tAppA\t1F\t3\tCN\n"
        "APPLE\t222\tAppB\t1F\t5\tUS\n"
        "APPLE\t111\tAppA\t7F\t2\tCN\n"      # 更新，不算下载
        "APPLE\t111\tAppA\tIA1\t1\tCN\n"     # 内购
    )
    out = parse_sales_tsv(tsv)
    assert set(out) == {"111", "222"}
    assert out["111"]["units"] == 3
    assert out["111"]["updates"] == 2
    assert out["111"]["in_app"] == 1
    assert out["222"]["by_country"] == {"US": 5}


def _play_rows(installs_overview=None, crashes_overview=None):
    data = {
        ("installs", "overview"): installs_overview or [],
        ("crashes", "overview"): crashes_overview or [],
    }

    def read_rows(kind, dim):
        return data.get((kind, dim), [])

    return read_rows


def test_crash_span_is_contiguous_calendar_days():
    """崩溃序列须覆盖连续自然日，也要保留晚于装机数据的崩溃记录。"""
    out = parse_gcs_reports(_play_rows(
        installs_overview=[
            {"Date": "2026-07-01", "Daily Device Installs": "1",
             "Active Device Installs": "100"},
            {"Date": "2026-07-03", "Daily Device Installs": "2",
             "Active Device Installs": "110"},
        ],
        crashes_overview=[
            {"Date": "2026-07-01", "Daily Crashes": "1", "Daily ANRs": "0"},
            # 07-06 晚于最后一个装机日——crashes 报告比 installs 更新得快
            {"Date": "2026-07-06", "Daily Crashes": "2", "Daily ANRs": "0"},
        ],
    ))
    series = out["crashes_daily"]
    dates = [x["date"] for x in series]
    assert dates == [f"2026-07-0{i}" for i in range(1, 7)], "必须是连续自然日"
    assert sum(x["crashes"] for x in series) == 3, "晚于装机日的崩溃不能丢"
    # 没有活跃设备数的日子，rate 必须是 None 而不是 0——0 会画成「崩溃率 0%」
    by_date = {x["date"]: x for x in series}
    assert by_date["2026-07-06"]["rate_pct"] is None
    assert by_date["2026-07-01"]["rate_pct"] == 1.0


def test_dimension_snapshot_not_summed_across_days():
    """Active Device Installs 是存量：维度拆解取最新一天快照，不能跨天累加。"""
    rows = [
        {"Date": "2026-07-01", "Country": "US", "Active Device Installs": "50",
         "Daily Device Installs": "1"},
        {"Date": "2026-07-02", "Country": "US", "Active Device Installs": "60",
         "Daily Device Installs": "2"},
    ]

    def read_rows(kind, dim):
        if (kind, dim) == ("installs", "country"):
            return rows
        if (kind, dim) == ("installs", "overview"):
            return [{"Date": r["Date"], "Active Device Installs": r["Active Device Installs"]}
                    for r in rows]
        return []

    out = parse_gcs_reports(read_rows)
    us = out["install_dimensions"]["country"][0]
    assert us["value"] == 60, "取最新快照，不是 50+60=110"


def test_install_events_exclude_updates():
    """在 Install 事件中剔除手动和自动更新，并将 Redownload 计为重装。"""
    from appdials_providers.apple.parse import parse_analytics_raw

    rows = [
        {"Date": "2025-01-01", "Event": "Install",
         "Download Type": "First-time download", "Counts": "20"},
        {"Date": "2025-01-01", "Event": "Install",
         "Download Type": "Manual update", "Counts": "30"},
        {"Date": "2025-01-01", "Event": "Install",
         "Download Type": "Auto-update", "Counts": "50"},
        {"Date": "2025-01-01", "Event": "Install",
         "Download Type": "Redownload", "Counts": "8"},
        {"Date": "2025-01-01", "Event": "Install",
         "Download Type": "Restore", "Counts": "2"},
        {"Date": "2025-01-01", "Event": "Delete",
         "Download Type": "", "Counts": "4"},
    ]

    def read_rows(report):
        if report == "App_Store_Installation_and_Deletion_Standard":
            yield from rows

    out = parse_analytics_raw(read_rows)
    day = out["install_delete_daily"][0]
    assert day["install"] == 20 + 8 + 2, "更新不算安装"
    assert day["update_installs"] == 30 + 50
    assert day["reinstall"] == 8
    assert day["delete"] == 4


def test_duplicate_instances_counted_once():
    """ONGOING 的滚动窗口可能重复投递同日快照，须按日取最新修订。"""
    from appdials_providers.apple.parse import newest_rows_per_date

    snapshot = [{"Date": "2025-01-31", "Event": "Install",
                 "Download Type": "First-time download", "Counts": "10"}]
    revised = [{"Date": "2025-01-31", "Event": "Install",
                "Download Type": "First-time download", "Counts": "12"},
               {"Date": "2025-02-01", "Event": "Install",
                "Download Type": "First-time download", "Counts": "5"}]
    rows = newest_rows_per_date([
        ("2025-02-01_0.csv", iter(snapshot)),
        ("2025-02-02_0.csv", iter(snapshot)),   # 同日重复快照 → 不得累加
        ("2025-02-03_0.csv", iter(revised)),    # 更新的实例：修订旧日 + 带新日
    ])
    by_date: dict[str, int] = {}
    for r in rows:
        by_date[r["Date"]] = by_date.get(r["Date"], 0) + int(r["Counts"])
    assert by_date == {"2025-01-31": 12, "2025-02-01": 5}


def test_sessions_period_dedup_semantics():
    """累积活跃设备只能来自周/月粒度实例（日序列跨天没法去重）；
    同期多行（版本 × 地区拆分）求和、坏数字跳过、表头行忽略。"""
    from appdials_providers.apple.parse import parse_sessions_period

    rows = [
        {"Date": "2025-01-13", "Unique Devices": "400", "Sessions": "1,500"},
        {"Date": "2025-01-13", "Unique Devices": "600", "Sessions": "2,000"},
        {"Date": "2025-01-06", "Unique Devices": "100", "Sessions": "bad"},
        {"Date": "Date", "Unique Devices": "99", "Sessions": "99"},   # 拼接表头
    ]
    out = parse_sessions_period(rows)
    assert out == [
        {"period_start": "2025-01-06", "unique_devices": 100, "sessions": 0},
        {"period_start": "2025-01-13", "unique_devices": 1000, "sessions": 3500},
    ]


def test_opt_in_rate_parsed():
    """按日汇总 App Opt In 中的下载用户数及同意共享人数。"""
    from appdials_providers.apple.parse import parse_analytics_raw

    rows = [
        {"Date": "2025-01-01", "Downloading Users": "20", "Users Opting-In": "5"},
        {"Date": "2025-01-01", "Downloading Users": "80", "Users Opting-In": "35"},
        {"Date": "2025-01-02", "Downloading Users": "1,200", "Users Opting-In": "600"},
        {"Date": "Date", "Downloading Users": "99", "Users Opting-In": "99"},
    ]

    def read_rows(report):
        if report == "App_Opt_In":
            yield from rows

    out = parse_analytics_raw(read_rows)
    assert out["opt_in_daily"] == [
        {"date": "2025-01-01", "downloading": 100, "opting_in": 40},
        {"date": "2025-01-02", "downloading": 1200, "opting_in": 600},
    ]


def test_install_day_report_not_dropped():
    """去重时须识别 Platform App Installs 的日期列 Install Day。"""
    from appdials_providers.apple.parse import newest_rows_per_date

    rows = newest_rows_per_date([
        ("a.csv", iter([{"Install Day": "2026-08-01", "Channel": "App Store", "Installs": "5"}])),
        ("b.csv", iter([{"Install Day": "2026-08-02", "Channel": "TestFlight", "Installs": "2"}])),
    ])
    assert [r["Channel"] for r in rows] == ["App Store", "TestFlight"]


def test_purchases_use_purchases_column_not_counts():
    """内购报告以 Purchases 计数，金额保留小数。"""
    from appdials_providers.apple.parse import parse_analytics_raw

    rows = [
        {"Date": "2025-01-01", "Content Name": "示例主题包", "Payment Method": "Visa",
         "Purchases": "2", "Proceeds in USD": "7.25", "Sales in USD": "8.50",
         "Paying Users": "2", "Counts": ""},
        {"Date": "2025-01-02", "Content Name": "示例图标包", "Payment Method": "Alipay",
         "Purchases": "1", "Proceeds in USD": "2.50", "Sales in USD": "3.00",
         "Paying Users": "1", "Counts": ""},
    ]

    def read_rows(report):
        if report == "App_Store_Purchases_Standard":
            yield from rows

    out = parse_analytics_raw(read_rows)
    assert out["purchases_daily"][0] == {
        "date": "2025-01-01", "purchases": 2, "proceeds_usd": 7.25,
        "sales_usd": 8.50}
    assert [i["name"] for i in out["purchase_items"]] == ["示例主题包", "示例图标包"]
    assert [p["name"] for p in out["purchase_methods"]] == ["Visa", "Alipay"]


def test_install_failures_split_and_duration_ignored():
    """安装失败是看不见的流失；Avg Install Duration 有 2^31 附近的溢出值，刻意不取。"""
    from appdials_providers.apple.parse import parse_analytics_raw

    rows = [
        {"Date": "2026-08-01", "Install Status": "Success", "Counts": "100",
         "Avg Install Duration": str(2**31 - 1)},
        {"Date": "2026-08-01", "Install Status": "Failure", "Counts": "3",
         "Avg Install Duration": "9"},
    ]

    def read_rows(report):
        if report == "App_Install_Performance":
            yield from rows

    out = parse_analytics_raw(read_rows)
    assert out["install_perf_daily"] == [
        {"date": "2026-08-01", "success": 100, "failure": 3}]
    assert "duration" not in json.dumps(out["install_perf_daily"])


def test_referrer_only_keeps_real_bundle_ids():
    """引荐来源仅按有效 bundle ID 汇总，排除空值和 Unavailable。"""
    from appdials_providers.apple.parse import parse_analytics_raw

    rows = [
        {"Date": "2025-01-01", "Source Info": "com.example.reader", "Counts": "4"},
        {"Date": "2025-01-01", "Source Info": "", "Counts": "20"},
        {"Date": "2025-01-01", "Source Info": "Unavailable", "Counts": "10"},
        {"Date": "2025-01-01", "Source Info": "com.example.reader", "Counts": "3"},
    ]

    def read_rows(report):
        if report == "App_Downloads_Detailed":
            yield from rows

    out = parse_analytics_raw(read_rows)
    assert out["referrer_daily"] == [
        {"date": "2025-01-01", "source": "com.example.reader", "downloads": 7}]


def test_play_review_csv_dedupe_across_months():
    """同一条 Play 评论会出现在多个月份文件里（提交月一份、被编辑/回复的更新月
    再一份）——按 Submit Millis 去重，保留 Last Update 最新的那份，否则一条评论
    显示两遍且回复状态是旧的。Review Text 含逗号换行，必须走 csv 模块。"""
    from appdials_providers.play.parse import parse_review_csvs

    HDR = ("Package Name,App Version Code,App Version Name,Reviewer Language,Device,"
           "Review Submit Date and Time,Review Submit Millis Since Epoch,"
           "Review Last Update Date and Time,Review Last Update Millis Since Epoch,"
           "Star Rating,Review Title,Review Text,"
           "Developer Reply Date and Time,Developer Reply Text,Review Link")
    jan = HDR + '\n' + ('com.example.app,1,1.0,zh-Hans,DeviceA,2025-01-01T00:00:00Z,1735689600000,'
                        '2025-01-01T00:00:00Z,1735689600000,5,,"第一行,含逗号\n第二行",,,link1')
    mar = HDR + '\n' + ('com.example.app,1,1.0,zh-Hans,DeviceA,2025-01-01T00:00:00Z,1735689600000,'
                        '2025-03-01T00:00:00Z,1740787200000,5,,"第一行,含逗号\n第二行",'
                        '2025-03-01T00:00:00Z,"示例回复",link1') + '\n' + (
                        'com.example.app,2,1.1,en,DeviceB,2025-03-02T00:00:00Z,1740873600000,'
                        '2025-03-02T00:00:00Z,1740873600000,3,,,,,link2')

    out = parse_review_csvs([jan, mar])
    assert len(out) == 2, "跨月重复必须去重"
    r = out["1735689600000"]
    assert r["responded"] is True and r["reply_text"] == "示例回复", "要保留更新月的回复状态"
    assert r["text"] == "第一行,含逗号\n第二行", "带逗号换行的正文不能被截断"
    assert out["1740873600000"]["rating"] == 3 and out["1740873600000"]["responded"] is False


def test_github_rate_limit_keeps_prior_snapshot(monkeypatch):
    from appdials_providers._http import PermissionDenied
    from appdials_providers.github import collectors
    from appdials_providers.types import CollectContext

    ctx = CollectContext(cred={}, state=Mock(), raw=Mock(), log=Mock(),
                         options={"targets": [{"external_id": "example/app"}]})
    monkeypatch.setattr(collectors.shutil, "which", lambda _: None)
    api = Mock(side_effect=[{"stargazers_count": 0}, [], PermissionDenied("rate limit exceeded")])
    monkeypatch.setattr(collectors, "gh_api", api)
    ctx.state.load.side_effect = lambda key, default: default

    assert collectors.collect_repos(ctx).fetched == 1
    assert api.call_count == 2
    saves_before = ctx.state.save.call_count
    assert saves_before >= 1
    with pytest.raises(PermissionDenied, match="rate limit"):
        collectors.collect_repos(ctx)
    assert ctx.state.save.call_count == saves_before
    ctx.raw.write.assert_called_once()


def test_star_history_fold():
    """stargazer 的时间戳按日累计，忽略空时间戳。"""
    from appdials_providers.github.collectors import fold_star_history

    out = fold_star_history([
        "2025-11-20T08:00:00Z", "2025-11-20T09:00:00Z",
        "2025-11-22T10:00:00Z", "", "2026-01-05T00:00:00Z",
    ])
    assert out["events_total"] == 4
    assert out["series"] == [
        {"date": "2025-11-20", "stars": 2},
        {"date": "2025-11-22", "stars": 3},
        {"date": "2026-01-05", "stars": 4},
    ]
