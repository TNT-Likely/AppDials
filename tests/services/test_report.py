"""周报/月报：周期数学、分享 token、渠道 payload、建议规则、报告构建全链路。"""

from __future__ import annotations

import json
from datetime import date

import pytest


# ── 周期数学 ────────────────────────────────────────────────────────────


def test_weekly_period_math():
    from src.services.report import (
        last_completed_period,
        period_key_for,
        period_range,
        prev_period_key,
    )

    # ISO 周一~周日
    start, end = period_range("weekly", "2026-W31")
    assert start == date(2026, 7, 27) and end == date(2026, 8, 2)
    assert start.weekday() == 0 and end.weekday() == 6

    assert period_key_for("weekly", date(2026, 8, 2)) == "2026-W31"
    assert prev_period_key("weekly", "2026-W31") == "2026-W30"
    # 跨年：2026-W01 的上一周是 2025-W53？——由 isocalendar 说了算，别手推
    prev = prev_period_key("weekly", "2026-W01")
    assert period_range("weekly", prev)[1] == period_range("weekly", "2026-W01")[0].fromordinal(
        period_range("weekly", "2026-W01")[0].toordinal() - 1)

    # 周三看报告 → 上一个完结周是上周
    assert last_completed_period("weekly", today=date(2026, 8, 5)) == "2026-W31"
    # 周一也一样（本周还没过完）
    assert last_completed_period("weekly", today=date(2026, 8, 3)) == "2026-W31"


def test_monthly_period_math():
    from src.services.report import (
        last_completed_period,
        period_range,
        prev_period_key,
        recent_periods,
    )

    start, end = period_range("monthly", "2026-07")
    assert start == date(2026, 7, 1) and end == date(2026, 7, 31)
    # 12 月 → 次年 1 月的边界
    assert period_range("monthly", "2026-12")[1] == date(2026, 12, 31)
    assert prev_period_key("monthly", "2026-01") == "2025-12"
    assert last_completed_period("monthly", today=date(2026, 8, 9)) == "2026-07"

    periods = recent_periods("monthly", 3, today=date(2026, 8, 9))
    assert [p["key"] for p in periods] == ["2026-07", "2026-06", "2026-05"]
    # 周期首尾相接、无缝无重叠
    assert periods[1]["end"] == "2026-06-30" and periods[0]["start"] == "2026-07-01"


# ── 分享 token ──────────────────────────────────────────────────────────


def test_report_token_scoped_to_one_period():
    from src.security import report_token, verify_report_token

    token = report_token("Orbit", "weekly", "2026-W31")
    assert verify_report_token(token, "Orbit", "weekly", "2026-W31")
    # 换周期 / 换 App / 换节奏，同一个 token 一律失效
    assert not verify_report_token(token, "Orbit", "weekly", "2026-W32")
    assert not verify_report_token(token, "OtherApp", "weekly", "2026-W31")
    assert not verify_report_token(token, "Orbit", "monthly", "2026-W31")
    assert not verify_report_token("", "Orbit", "weekly", "2026-W31")
    assert not verify_report_token(None, "Orbit", "weekly", "2026-W31")


# ── 渠道 payload（纯函数，逐渠道断言）───────────────────────────────────


def test_build_request_per_channel():
    from src.services.notify import CHANNEL_TYPES, build_request

    title, body, link = "AppDials 周报", "下载 100（↑20%）", "http://nas:8866/#/reports?rt=x"

    url, data, headers = build_request(
        "telegram", {"bot_token": "T", "chat_id": "42"}, title, body, link)
    payload = json.loads(data)
    assert url == "https://api.telegram.org/botT/sendMessage"
    assert payload["chat_id"] == "42" and title in payload["text"] and link in payload["text"]

    url, data, _ = build_request("bark", {"device_key": "K"}, title, body, link)
    payload = json.loads(data)
    assert url == "https://api.day.app/K"
    assert payload["url"] == link, "Bark 点通知要能直接跳转"
    # 自建 server 尾斜杠要归一
    url, _, _ = build_request("bark", {"device_key": "K", "server": "https://b.me/"},
                              title, body, None)
    assert url == "https://b.me/K"

    for kind, root in (("feishu", "content"), ("dingtalk", "text"), ("wecom", "text")):
        url, data, _ = build_request(kind, {"webhook_url": "https://hook"}, title, body, link)
        payload = json.loads(data)
        text = payload[root]["text"] if kind == "feishu" else payload["text"]["content"]
        assert title in text and link in text

    url, data, _ = build_request("webhook", {"url": "https://ntfy/x"}, title, body, None)
    payload = json.loads(data)
    assert payload == {"title": title, "body": body, "url": None}

    with pytest.raises(ValueError):
        build_request("nope", {}, title, body, None)
    # 声明与实现不脱节：每个声明的类型都能构造请求
    for kind in CHANNEL_TYPES:
        cfg = {"bot_token": "t", "chat_id": "c", "device_key": "k",
               "webhook_url": "https://h", "url": "https://h"}
        build_request(kind, cfg, title, body, None)


# ── 建议规则 ────────────────────────────────────────────────────────────


def _base_metrics(**over) -> dict:
    m = {"downloads": (100, 100), "installs": (80, 80), "deletes": (20, 20),
         "sessions": (500, 500), "impressions": (1000, 1000), "page_views": (200, 200),
         "ios_active": (50.0, 50.0), "cvr": (10.0, 10.0),
         "opt_in_rate": (24.0, 24.0), "install_fail_rate": 1.0, "install_fail_n": 2,
         "worst_version": None, "referrer_top": None, "purchases": (0, 0),
         "new_ratings": 3, "new_bad_reviews": 0, "stars_delta": 2, "play_crashes": 0,
         "play_active_delta": 5, "play_deletes": 5, "play_installs_win": 50,
         "coverage_full": True, "cadence": "weekly"}
    m.update(over)
    return m


def test_insights_rules():
    from src.services.report import build_insights

    # 全平稳 → 不凑数
    assert build_insights(_base_metrics()) == []

    # 下载大涨 + 曝光没动 → 归因到转化
    out = build_insights(_base_metrics(downloads=(130, 100), cvr=(13.0, 10.0)))
    assert out[0]["level"] == "good" and "30" in out[0]["text"] and "转化" in out[0]["text"]

    # 下载大跌 + 曝光同跌 → 归因到流量
    out = build_insights(_base_metrics(downloads=(70, 100), impressions=(700, 1000)))
    assert out[0]["level"] == "warn" and "流量" in out[0]["text"]

    # 转化率掉超过 1.5pp → warn
    out = build_insights(_base_metrics(cvr=(8.0, 10.0)))
    assert any("转化率" in i["text"] and i["level"] == "warn" for i in out)

    # 卸载/安装比过高
    out = build_insights(_base_metrics(deletes=(60, 55), installs=(80, 80)))
    assert any("卸载/安装比" in i["text"] for i in out)

    # iOS 日均活跃掉 10% → warn
    out = build_insights(_base_metrics(ios_active=(45.0, 50.0)))
    assert any("日均活跃" in i["text"] and i["level"] == "warn" for i in out)

    # 差评 ≥2 条 → warn
    out = build_insights(_base_metrics(new_bad_reviews=3))
    assert any("差评" in i["text"] and i["level"] == "warn" for i in out)

    # 有下载但零新评分 → info
    out = build_insights(_base_metrics(new_ratings=0))
    assert any(i["level"] == "info" and "评分" in i["text"] for i in out)

    # 覆盖率跳变 ≥3pp → 提示 opt-in 指标的环比含此混杂；不到 3pp 不提
    out = build_insights(_base_metrics(opt_in_rate=(25.0, 19.0)))
    assert any("数据覆盖率" in i["text"] and "+6.0pp" in i["text"] for i in out)
    assert not any("数据覆盖率" in i["text"]
                   for i in build_insights(_base_metrics(opt_in_rate=(25.0, 23.0))))

    # 安装失败率 ≥3% → warn（装不上的人不留评也不算卸载）
    out = build_insights(_base_metrics(install_fail_rate=6.0, install_fail_n=30))
    assert any("安装失败率" in i["text"] and i["level"] == "warn" for i in out)
    assert not any("安装失败率" in i["text"]
                   for i in build_insights(_base_metrics(install_fail_rate=1.2)))

    # 版本均分跌破 2 → warn，且提醒先确认样本量
    out = build_insights(_base_metrics(worst_version="178"))
    assert any("178" in i["text"] and "评分数" in i["text"] for i in out)

    # 口碑入口 ≥10 次下载 → good，bundle id 要翻成人话
    out = build_insights(_base_metrics(referrer_top=("com.tencent.xin", 42)))
    assert any("微信" in i["text"] and "42" in i["text"] for i in out)
    assert not any("口碑入口" in i["text"] or "微信" in i["text"]
                   for i in build_insights(_base_metrics(referrer_top=("com.tencent.xin", 4))))

    # 排序 warn 在前、最多 6 条
    out = build_insights(_base_metrics(
        downloads=(50, 100), deletes=(70, 40), sessions=(300, 500),
        ios_active=(40.0, 50.0), play_crashes=9, play_active_delta=-30,
        new_ratings=0, new_bad_reviews=2, stars_delta=20, coverage_full=False))
    assert len(out) <= 6
    levels = [i["level"] for i in out]
    assert levels == sorted(levels, key={"warn": 0, "good": 1, "info": 2}.get)
    assert levels[0] == "warn"


# ── 报告构建全链路（合成 Series 数据）───────────────────────────────────


APPLE_ID = "999001"


@pytest.fixture
def report_app(db):
    from src.models import App, Connection, Series, Target

    app = App(key="TestReport", name="测试App")
    conn_apple = Connection(provider="apple", key="rpt", name="ASC", credentials_enc="")
    conn_play = Connection(provider="play", key="rpt", name="Play", credentials_enc="")
    conn_gh = Connection(provider="github", key="rpt", name="GH", credentials_enc="")
    db.add_all([app, conn_apple, conn_play, conn_gh])
    db.flush()
    db.add_all([
        Target(app_id=app.id, connection_id=conn_apple.id, external_id=APPLE_ID),
        Target(app_id=app.id, connection_id=conn_play.id, external_id="com.test.rpt"),
        Target(app_id=app.id, connection_id=conn_gh.id, external_id="me/repo",
               config='{"main": true}'),
    ])

    # 目标周期 2026-W31（07-27 ~ 08-02），上期 W30（07-20 ~ 07-26）
    def days(start: date, n: int):
        return [date.fromordinal(start.toordinal() + i).isoformat() for i in range(n)]

    w30_w31 = days(date(2026, 7, 20), 14)

    sales = {"days": {d: {APPLE_ID: {"units": 10 if d < "2026-07-27" else 13,
                                     "updates": 5}} for d in w30_w31}}
    analytics = {
        "install_delete_daily": [
            {"date": d, "install": 8 if d < "2026-07-27" else 10, "reinstall": 1,
             "delete": 4 if d < "2026-07-27" else 3} for d in w30_w31],
        "sessions_daily": [
            {"date": d, "sessions": 50 if d < "2026-07-27" else 60,
             "duration": 1500, "max_unique": 20} for d in w30_w31],
        "discovery_daily": [
            {"date": d, "impressions": 100, "page_views": 30, "Tap": 40}
            for d in w30_w31],
        # 覆盖率取「截至期末近 90 天累计」，所以要给足历史；W31 期末落在 25% 段
        "opt_in_daily": [
            {"date": d, "downloading": 40,
             "opting_in": 8 if d < "2026-07-20" else 10}
            for d in days(date(2026, 5, 1), 95)],
        "install_perf_daily": [
            {"date": d, "success": 20, "delete": 0,
             "failure": 5 if d >= "2026-07-27" else 1} for d in w30_w31],
        "web_preview_daily": [{"date": d, "page_views": 12, "taps": 2} for d in w30_w31],
        "purchases_daily": [
            {"date": "2026-07-22", "purchases": 1, "proceeds_usd": 2.50,
             "sales_usd": 3.00, "paying_users": 1},
            {"date": "2026-07-29", "purchases": 2, "proceeds_usd": 7.25,
             "sales_usd": 8.50, "paying_users": 2}],
        "purchase_items": [{"name": "示例主题包", "purchases": 2, "proceeds_usd": 7.25}],
        "referrer_daily": [
            {"date": "2026-07-28", "source": "com.tencent.xin", "downloads": 9},
            {"date": "2026-07-30", "source": "com.tencent.xin", "downloads": 4},
            {"date": "2026-07-30", "source": "com.bot.doubao", "downloads": 2},
            {"date": "2026-07-21", "source": "com.tencent.xin", "downloads": 6}],
        "download_type_daily": [
            {"date": d, "First-time download": 9, "Redownload": 2, "Auto-update": 4}
            for d in w30_w31],
        "active_aging": [
            {"date": d, "当天": 5, "1-6 天": 10,
             "35 天前（含更早）": 25 if d < "2026-07-27" else 30} for d in w30_w31],
    }
    # Play 滞后：只给到 07-29（周期没走完 → 等长滞后窗口 + 显式标注）
    play = {
        "installs_daily": [{"date": d, "installs": 6, "uninstalls": 2, "upgrades": 3,
                            "active_devices": 900 + i}
                           for i, d in enumerate(days(date(2026, 7, 10), 20))],
        "crashes_daily": [{"date": d, "crashes": 1, "anrs": 0}
                          for d in days(date(2026, 7, 10), 20)],
        "store_traffic_daily": [{"date": d, "visitors": 10, "acquisitions": 4}
                                for d in days(date(2026, 7, 10), 20)],
        "ratings_daily": [{"date": d, "total_avg": 4.7}
                          for d in days(date(2026, 7, 10), 20)],
        "rating_dimensions": {                      # parse 侧已按均分升序
            "app_version": [{"name": "178", "avg": 1.0, "days": 100},
                            {"name": "209", "avg": 5.0, "days": 20}],
            "language": [{"name": "en", "avg": 4.5, "days": 104},
                         {"name": "zh-Hans", "avg": 4.8, "days": 175}],
        },
    }
    repos = {"history": {
        "2026-07-19": {"me/repo": {"stars": 100, "release_downloads_total": 1000,
                                   "forks": 10, "open_issues": 5}},
        "2026-07-26": {"me/repo": {"stars": 110, "release_downloads_total": 1100,
                                   "forks": 11, "open_issues": 5}},
        "2026-08-02": {"me/repo": {"stars": 125, "release_downloads_total": 1300,
                                   "forks": 12, "open_issues": 4}},
    }}
    ratings = {"history": {
        "2026-07-26": {"TestReport": {"CN": {"count": 40, "avg": 4.5}}},
        "2026-08-02": {"TestReport": {"CN": {"count": 46, "avg": 4.6}}},
    }}
    reviews = {"reviews": {
        "r1": {"created": "2026-07-28T10:00:00Z", "rating": 1, "title": "闪退"},
        "r2": {"created": "2026-08-01T10:00:00Z", "rating": 5, "title": "好用"},
        "r3": {"created": "2026-07-01T10:00:00Z", "rating": 2, "title": "上期的"},
    }}

    db.add_all([
        Series(key="apple:rpt:sales_daily", payload=json.dumps(sales)),
        Series(key=f"apple:rpt:{APPLE_ID}:analytics_series", payload=json.dumps(analytics),
               app_id=app.id),
        Series(key="play:rpt:com.test.rpt:series", payload=json.dumps(play), app_id=app.id),
        Series(key="github:rpt:repos", payload=json.dumps(repos)),
        Series(key=f"apple:rpt:{APPLE_ID}:ratings_summary", payload=json.dumps(ratings),
               app_id=app.id),
        Series(key=f"apple:rpt:{APPLE_ID}:reviews", payload=json.dumps(reviews),
               app_id=app.id),
        Series(key=f"apple:rpt:{APPLE_ID}:sessions_period", payload=json.dumps({
            "weekly": [
                {"period_start": "2026-07-20", "unique_devices": 60, "sessions": 350},
                {"period_start": "2026-07-27", "unique_devices": 66, "sessions": 420},
            ],
            "monthly": [
                {"period_start": "2026-07-01", "unique_devices": 150, "sessions": 1500},
            ],
        }), app_id=app.id),
    ])
    db.commit()
    yield app
    # 清理，别污染同库的其他用例
    db.delete(app)
    for c in (conn_apple, conn_play, conn_gh):
        db.delete(c)
    from src.models import Series as S2
    db.query(S2).filter(S2.key.like("%:rpt:%")).delete(synchronize_session=False)
    db.commit()


def test_build_report_end_to_end(db, report_app):
    from src.services.report import build_report, summary_text

    r = build_report(db, report_app, "weekly", "2026-W31")
    assert r["range"] == {"start": "2026-07-27", "end": "2026-08-02"}
    by_title = {s["title"]: s for s in r["sections"]}

    # 下载：13×7=91 对 10×7=70，环比 +30%；重新下载 2×7
    rows = {x["label"]: x for x in by_title["iOS · 下载与更新"]["rows"]}
    row = rows["首次下载"]
    assert (row["value"], row["prev"], row["delta_pct"]) == (91, 70, 30.0)
    assert row["coverage"] == "", "覆盖满 7 天不该有标注"
    assert rows["重新下载"]["value"] == 14

    # 安装/重装/卸载/净增
    rows = {x["label"]: x for x in by_title["iOS · 安装与卸载"]["rows"]}
    assert rows["重装"]["value"] == 7
    assert rows["净增"]["value"] == 70 - 21 and rows["净增"]["delta_abs"] == 49 - 28

    # 日均活跃设备：账龄桶合计 45 对 40。周期去重活跃刻意不出现——
    # 苹果不经 API 提供，行和/估算都对不上后台（见 report.py 注释）
    rows = {x["label"]: x for x in by_title["iOS · 活跃与使用"]["rows"]}
    assert rows["日均活跃设备"]["value"] == 45.0
    assert rows["日均活跃设备"]["prev"] == 40.0
    assert "累积活跃设备" not in rows

    # 覆盖率：近 90 天累计，期末落在 8/40→10/40 的过渡段，且以 pp 差展示不是百分比环比
    cov = rows["数据覆盖率"]
    assert 20.0 <= cov["value"] <= 25.0 and cov["delta_pct"] is None
    assert cov["value"] > cov["prev"], "10/40 的新段在窗口里占比更大，覆盖率应升"
    assert f"{cov['value']}%" in by_title["iOS · 活跃与使用"]["note"]

    # 曝光：点击 + 转化率（91/700=13.0% 对 70/700=10.0%，差 3pp）
    rows = {x["label"]: x for x in by_title["iOS · 商店曝光"]["rows"]}
    assert rows["点击"]["value"] == 280
    assert (rows["展示→下载转化率"]["value"], rows["展示→下载转化率"]["prev"],
            rows["展示→下载转化率"]["delta_abs"]) == (13.0, 10.0, 3.0)

    # 口碑：快照差 +6、加权均分 +0.1、本期评论 2 条（1 条差评；上期的不算）
    rows = {x["label"]: x for x in by_title["口碑（iOS）"]["rows"]}
    assert rows["累计评分数"]["value"] == 46 and rows["累计评分数"]["delta_abs"] == 6
    assert rows["加权均分"]["value"] == 4.6 and rows["加权均分"]["delta_abs"] == 0.1
    assert rows["新增评论"]["value"] == 2
    assert rows["其中差评（≤2 星）"]["value"] == 1

    # Play 滞后窗口必须显式标注，绝不假装覆盖了本周期
    sec = by_title["Android · 安装与活跃"]
    assert "07-29" in sec["note"]
    rows = {x["label"]: x for x in sec["rows"]}
    assert rows["商店安装"]["value"] == 6 * 7
    assert rows["卸载"]["value"] == 2 * 7
    assert rows["更新"]["value"] == 3 * 7
    assert rows["活跃设备"]["value"] == 919   # 07-29 快照

    rows = {x["label"]: x for x in by_title["Android · 商店与稳定"]["rows"]}
    assert rows["商店访客"]["value"] == 70
    assert rows["访客→安装转化率"]["value"] == 40.0
    assert rows["崩溃次数"]["value"] == 7
    assert rows["累计均分"]["value"] == 4.7

    # 安装失败率：本期 5×7=35 失败 / (20×7+35)=175 → 20%；上期 1×7 / 147 → 4.8%
    rows = {x["label"]: x for x in by_title["iOS · 安装与卸载"]["rows"]}
    assert rows["安装失败率"]["value"] == 20.0
    assert rows["安装失败率"]["prev"] == 4.8

    # 网页版商店页独立于 App 内曝光
    rows = {x["label"]: x for x in by_title["iOS · 商店曝光"]["rows"]}
    assert rows["网页版商店页"]["value"] == 12 * 7

    # 口碑来源：bundle id 翻成人话，按本期下载量排序，且带上期对比
    ref = by_title["iOS · 口碑来源"]["rows"]
    assert [r["label"] for r in ref] == ["微信", "豆包"]
    assert (ref[0]["value"], ref[0]["prev"]) == (13, 6)
    assert ref[1]["prev"] is None, "上期没有的来源不该凭空造出 0"

    # 分别验证本期与累计内购收入
    rows = {x["label"]: x for x in by_title["iOS · 购买收入"]["rows"]}
    assert (rows["本期笔数"]["value"], rows["开发者收益"]["value"]) == (2, 7.25)
    assert (rows["截至本期期末的购买笔数"]["value"], rows["截至本期期末的开发者收益"]["value"]) == (3, 9.75)
    assert rows["本期笔数"]["delta_pct"] is None
    assert rows["开发者收益"]["delta_abs"] is None

    # Android 评分归因：给最低分那个值，并把最高分放进注释做对照
    rows = {x["label"]: x for x in by_title["Android · 评分归因"]["rows"]}
    assert rows["最低分版本"]["value"] == 1.0 and "178" in rows["最低分版本"]["note"]
    assert "209" in rows["最低分版本"]["note"], "要给出最高分做对照"
    assert rows["最低分语言"]["value"] == 4.5
    assert "评分数" in by_title["Android · 评分归因"]["note"], "必须标注 Google 不给评分数"

    # GitHub 主仓快照差
    rows = {x["label"]: x for x in by_title["GitHub（社区 / 直装）"]["rows"]}
    assert rows["Star 累计"]["value"] == 125 and rows["Star 累计"]["delta_abs"] == 15
    assert rows["Fork 累计"]["value"] == 12
    assert rows["未关闭 issue"]["delta_abs"] == -1

    # 趋势：iOS 类 8 个窗口；Play 类只画完整覆盖的窗口（W31 没盖满 → 不画）
    by_key = {t["key"]: t for t in r["trends"]}
    assert len(by_key["downloads"]["series"]) == 8
    assert by_key["downloads"]["series"][-1] == {"period": "2026-W31", "value": 91}
    assert by_key["ios_active"]["series"][-1]["value"] == 45.0
    play_series = by_key["play_installs"]["series"]
    assert play_series[-1]["period"] == "2026-W30", "半截窗口画出来会被读成暴跌"
    assert play_series[-1]["value"] == 42
    assert by_key["play_active"]["series"][-1]["value"] == 916   # 07-26 快照

    # 建议由数字驱动：+30% 下载在曝光平稳下归因到转化
    assert any("30" in i["text"] for i in r["insights"])

    # 推送文本：标题带 App 名和周期，正文带关键数字
    title, body = summary_text(r)
    assert "测试App" in title and "2026-W31" in title
    assert "91" in body and "↑" in body and "日活" in body

    english = build_report(db, report_app, "weekly", "2026-W31", lang="en")
    for original, translated in zip(r["sections"], english["sections"], strict=True):
        assert original["source"] == translated["source"]
        for before, after in zip(original["rows"], translated["rows"], strict=True):
            for key in ("value", "prev", "delta_pct", "delta_abs"):
                assert before[key] == after[key]
    assert [item["series"] for item in english["trends"]] == [item["series"] for item in r["trends"]]
    assert [item["level"] for item in english["insights"]] == [item["level"] for item in r["insights"]]
    assert any("iOS downloads rose 30" in item["text"] for item in english["insights"])
    sections = {section["title"]: section for section in english["sections"]}
    assert sections["iOS · App referrals"]["rows"][0]["label"] == "WeChat"
    assert sections["iOS · Purchases"]["rows"][1]["value"] == 7.25
    title, body = summary_text(english)
    assert title == "测试App · Weekly report 2026-W31"
    assert "Downloads 91 (↑30.0%)" in body and "Daily active devices 45" in body
    assert "Active devices 919" in body and "Installs 42" in body and "Play data is delayed" in body
    assert "Stars 125 (+15)" in body


def test_purchase_report_compares_only_complete_periods(db, report_app):
    from src.models import Series
    from src.services.dashboard.insights import days_since
    from src.services.report import build_report

    series = db.query(Series).filter_by(key=f"apple:rpt:{APPLE_ID}:analytics_series").one()
    days = days_since(date(2026, 7, 20), 14)
    payload = json.loads(series.payload)
    payload["purchases_daily"] = [
        {"date": day, "purchases": 1, "proceeds_usd": 2} for day in days[:12]
    ] + [{"date": "2026-08-03", "purchases": 10, "proceeds_usd": 20}]

    def report_rows(covered_days):
        series.payload = json.dumps({**payload, "purchases_complete_days": covered_days})
        db.commit()
        report = build_report(db, report_app, "weekly", "2026-W31", lang="en")
        section = next(group for group in report["sections"] if group["title"] == "iOS · Purchases")
        return {row["label"]: row for row in section["rows"]}

    partial = report_rows(days[:12])
    assert (partial["Purchases"]["value"], partial["Purchases"]["prev"]) == (5, 7)
    assert partial["Developer proceeds"]["value"] == 10
    assert partial["Purchases"]["coverage"] == "5/7 days"
    assert partial["Purchases"]["delta_pct"] is partial["Developer proceeds"]["delta_abs"] is None
    assert partial["Purchases through this period"]["value"] == 12

    # Finalized days without rows contribute zero. Refunds still affect proceeds.
    payload["purchases_daily"].append({"date": days[-1], "purchases": 0, "proceeds_usd": -2})
    complete = report_rows(days)
    assert complete["Purchases"]["coverage"] == ""
    assert complete["Purchases"]["delta_pct"] == -28.6
    assert complete["Developer proceeds"]["delta_abs"] == -6
    assert complete["Proceeds through this period"]["value"] == 22

    # A delivered row can be missing its currency column. Keep purchases usable
    # without treating the absent proceeds as a zero in reports or shared snapshots.
    payload["purchases_daily"][-1]["proceeds_usd"] = None
    missing = report_rows(days)
    assert missing["Purchases"]["value"] == 5
    assert missing["Developer proceeds"]["value"] is None
    assert missing["Developer proceeds"]["delta_abs"] is None
    assert missing["Proceeds through this period"]["value"] is None


def test_report_api_dual_auth(db, report_app):
    from fastapi.testclient import TestClient

    from src.main import app as fastapi_app
    from src.security import report_token

    client = TestClient(fastapi_app)
    path = "/api/reports/weekly/2026-W31?app=TestReport"

    # 未登录、无 token → 401
    assert client.get(path).status_code == 401
    # 错 token → 401；对的 token → 200，且不带分享凭据
    assert client.get(path + "&rt=bogus").status_code == 401
    ok = client.get(path + "&rt=" + report_token("TestReport", "weekly", "2026-W31"))
    assert ok.status_code == 200
    assert "share_token" not in ok.json(), "token 持有者不能拿到分享凭据"
    assert "daily" not in ok.json(), "分享链接只展示报告汇总，不能扩展为逐日明细"
    assert ok.json()["sections"][0]["rows"][0]["label"] == "首次下载"

    # 管理员登录 → 200 且带 share_token；periods 接口也通
    client.post("/api/auth/login", json={"password": "test-password-123"})
    r = client.get(path)
    assert r.status_code == 200 and r.json()["share_token"]
    shared = client.get(path + "&lang=en&rt=" + r.json()["share_token"])
    assert shared.status_code == 200
    assert shared.json()["sections"][0]["rows"][0]["label"] == "First-time downloads"
    assert not {"daily", "share_token", "share_url"}.intersection(shared.json())
    assert client.get(path + "&lang=fr").status_code == 422
    daily = r.json()["daily"]
    assert daily["source"] == "ios"
    assert daily["current"][0] == {"date": "2026-07-27", "value": 13}
    assert daily["previous"][-1] == {"date": "2026-07-26", "value": 10}
    periods = client.get("/api/reports/periods?cadence=weekly").json()
    assert len(periods) == 12 and periods[0]["key"] > periods[1]["key"]

    # 周期格式不合法 → 400 而不是 500
    assert client.get("/api/reports/weekly/garbage?app=TestReport").status_code == 400
    assert client.get("/api/reports/daily/2026-W31?app=TestReport").status_code == 400


def _share_token(url):
    from urllib.parse import parse_qs, urlsplit

    return parse_qs(urlsplit(url).fragment.split("?", 1)[1])["rt"][0]


def test_controlled_report_snapshot_and_revocation(db, report_app):
    from datetime import timedelta

    from fastapi.testclient import TestClient

    from src.main import app as api
    from src.models import ReportShare, Series, utcnow

    owner, guest = TestClient(api), TestClient(api)
    path = "/api/reports/weekly/2026-W31?app=TestReport"
    shares = "/api/reports/shares"
    selection = {"app": report_app.key, "cadence": "weekly", "period": "2026-W31",
                 "sections": ["ios_downloads"], "include_trends": True}
    assert guest.get(shares + "?app=TestReport").status_code == 401
    assert guest.post(shares + "/preview", json=selection).status_code == 401
    assert guest.post(shares, json=selection).status_code == 401
    assert owner.post("/api/auth/login", json={"password": "test-password-123"}).status_code == 200
    full = owner.get(path + "&legacy=false").json()
    assert not {"share_url", "share_token"}.intersection(full)
    defaults = {field["key"] for field in full["share_fields"] if field["selected"]}
    assert "ios_downloads" in defaults
    assert not defaults.intersection({"ios_purchases", "ios_ratings", "play_store", "ios_referrals"})
    for bad in ({"sections": []}, {"sections": ["daily"]}, {"days": 0}, {"days": 91}, {"unknown": True}):
        assert owner.post(shares, json={**selection, **bad}).status_code == 422
    result = owner.post(shares + "/preview?lang=en", json=selection).json()
    preview = result["report"]
    assert [s["key"] for s in preview["sections"]] == ["ios_downloads"]
    assert [trend["key"] for trend in preview["trends"]] == ["downloads"]
    assert not {"share_url", "share_token", "daily", "share_fields"}.intersection(preview)
    assert preview["insights"] == []
    request = {**selection, "name": "Internal recipient", "preview_revision": result["revision"]}
    first = owner.post(shares + "?lang=en", json=request).json()
    second = owner.post(shares, json={**selection, "sections": ["ios_purchases"], "days": 1}).json()
    token = _share_token(first["url"])
    other = _share_token(second["url"])
    assert first["id"] != second["id"] and token != other
    assert len(owner.get(shares + "?app=TestReport").json()["links"]) == 2
    assert guest.get(path + "&rt=" + first["id"]).status_code == 401
    assert guest.get(path + "&rt=错").status_code == 401
    assert guest.get(path.replace("W31", "W30") + "&rt=" + token).status_code == 401
    assert guest.get(path.replace("TestReport", "Other") + "&rt=" + token).status_code == 401
    # A signed-in visitor following the same link must see the same cropped snapshot.
    shared = owner.get(path + "&lang=en", headers={"X-Report-Token": token})
    assert "no-store" in shared.headers["Cache-Control"]
    assert {k: v for k, v in shared.json().items() if k != "generated_at"} == {
        k: v for k, v in preview.items() if k != "generated_at"}
    assert "Internal recipient" not in shared.text
    assert guest.get(path + "&rt=" + token).json()["sections"][0]["rows"][0]["label"] == "首次下载"
    sales = db.query(Series).filter_by(key="apple:rpt:sales_daily").one()
    sales.payload = "{}"
    db.commit()
    assert owner.post(shares + "?lang=en", json=request).status_code == 409
    assert guest.get(path + "&lang=en&rt=" + token).json() == shared.json()
    delete_path = f"{shares}/{first['id']}"
    assert guest.delete(delete_path).status_code == 401
    assert owner.delete(delete_path).status_code == owner.delete(delete_path).status_code == 200
    assert owner.get(path + "&rt=" + token).status_code == 401
    assert guest.get(path + "&rt=" + other).json()["sections"][0]["key"] == "ios_purchases"
    db.get(ReportShare, second["id"]).expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    assert guest.get(path + "&rt=" + other).status_code == 401
    assert owner.get(shares + "?app=TestReport").json()["links"] == []


def test_legacy_window_and_subscription_links(db, report_app, monkeypatch):
    from fastapi.testclient import TestClient

    from src.main import app as api
    from src.models import NotifyChannel, ReportShare, Setting, Subscription
    from src.security import report_token
    from src.services import report_sender, report_shares

    owner, guest = TestClient(api), TestClient(api)
    owner.post("/api/auth/login", json={"password": "test-password-123"})
    path = "/api/reports/weekly/2026-W31?app=TestReport"
    legacy = path + "&rt=" + report_token("TestReport", "weekly", "2026-W31")
    config = db.get(Setting, report_shares.LEGACY_UNTIL)
    previous = config.value
    channel = NotifyChannel(name="Lab", type="webhook")
    db.add(channel)
    db.flush()
    sub = Subscription(app_id=report_app.id, cadence="weekly", channel_id=channel.id)
    db.add(sub)
    db.commit()
    sent = []
    monkeypatch.setattr(report_sender.report, "_today_local", lambda: date(2026, 8, 3))
    monkeypatch.setattr(report_sender, "public_url", lambda db: "https://reports.example")
    monkeypatch.setattr(report_sender.notify, "send", lambda *args: sent.append(args[-1]))
    endpoint = "/api/reports/shares/legacy"
    try:
        assert guest.put(endpoint, json={"days": 0}).status_code == 401
        assert owner.put(endpoint, json={"days": 0}).json()["legacy_until"] is None
        assert guest.get(legacy).status_code == 401
        report_sender.send_subscription(sub.id)
        assert sent[0].startswith("https://reports.example/#/reports?")
        link = path + "&rt=" + _share_token(sent[0])
        public = guest.get(link).json()
        assert {s["key"] for s in public["sections"]} == report_shares.DEFAULT_SECTIONS
        assert not public["insights"] and "daily" not in public
        record = db.query(ReportShare).filter_by(subscription_id=sub.id).one()
        assert (record.expires_at - record.created_at).days == 7
        assert owner.put(endpoint, json={"days": 7}).json()["legacy_until"]
        assert guest.get(legacy).status_code == 200
        assert owner.delete(f"/api/reports/shares/{record.id}").status_code == 200
        assert guest.get(link).status_code == 401

        def fail(*args):
            raise RuntimeError("Delivery failed.")

        monkeypatch.setattr(report_sender.notify, "send", fail)
        report_sender.send_subscription(sub.id)
        db.refresh(sub)
        assert sub.last_status == "failed"
        assert not db.query(ReportShare).filter_by(subscription_id=sub.id).count()
    finally:
        db.refresh(config)
        config.value = previous
        db.delete(channel)
        db.commit()


def test_delayed_sales_suppresses_only_incomplete_metrics(db, report_app):
    from src.models import Series
    from src.services.report import build_report, summary_text

    record = db.query(Series).filter_by(key="apple:rpt:sales_daily").one()
    sales = json.loads(record.payload)
    for item in sales["days"].values():
        item[APPLE_ID]["units"] = 10
    for d in ("2026-08-01", "2026-08-02"):
        sales["days"][d] = {"_empty": True}
    record.payload = json.dumps(sales)
    db.commit()
    partial = build_report(db, report_app, "weekly", "2026-W31")
    row = partial["sections"][0]["rows"][0]
    assert row["value"] == 50 and row["delta_pct"] is None
    assert "5/7 天" in summary_text(partial)[1] and "28.6%" not in summary_text(partial)[1]
    english = build_report(db, report_app, "weekly", "2026-W31", lang="en")
    assert "Downloads 50 (5/7 days)" in summary_text(english)[1]
    assert english["sections"][0]["rows"][0]["delta_pct"] is None
    assert partial["trends"][0]["series"][-1]["value"] is None
    rows = {r["label"]: r for s in partial["sections"] for r in s["rows"]}
    assert rows["展示→下载转化率"]["value"] is None
    assert rows["会话数"]["delta_pct"] == 20
    assert not any("iOS 下载环比" in i["text"] for i in partial["insights"])

    for d in ("2026-08-01", "2026-08-02"):
        sales["days"][d] = {APPLE_ID: {"units": 10}}
    record.payload = json.dumps(sales)
    db.commit()
    full = build_report(db, report_app, "weekly", "2026-W31")
    assert full["sections"][0]["rows"][0]["delta_pct"] == 0
    assert full["trends"][0]["series"][-1]["value"] == 70

    del sales["days"]["2026-07-21"]
    sales["days"]["2026-08-02"] = {APPLE_ID: {"units": 0}}
    record.payload = json.dumps(sales)
    db.commit()
    previous_late = build_report(db, report_app, "weekly", "2026-W31")
    row = previous_late["sections"][0]["rows"][0]
    assert (row["value"], row["delta_pct"], row["coverage"]) == (60, None, "上期 6/7 天")


def test_months_with_different_day_counts(db, report_app):
    from datetime import timedelta
    from src.models import Series
    from src.services.report import build_report

    row = db.query(Series).filter_by(key="apple:rpt:sales_daily").one()
    row.payload = json.dumps({"days": {
        (date(2026, 1, 1) + timedelta(days=i)).isoformat(): {APPLE_ID: {"units": 1}}
        for i in range(59)}})
    db.commit()
    result = build_report(db, report_app, "monthly", "2026-02", include_daily=True)
    assert len(result["daily"]["current"]) == 28
    assert len(result["daily"]["previous"]) == 31
    first = result["sections"][0]["rows"][0]
    assert (first["value"], first["prev"], first["coverage"]) == (28, 31, "")
    assert first["delta_pct"] == -9.7
