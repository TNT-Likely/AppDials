"""App Store Connect 的 ProviderSpec：凭据字段、错误映射、测试连接。

help 文本是资产不是装饰——每一条都对应一次实际踩过的坑，别为了简洁删掉。
"""

from __future__ import annotations

import json
import time
from datetime import timedelta

from .._http import PermissionDenied, http_get, today_utc
from ..types import CollectContext, CollectorSpec, DataLine, Field, ProviderSpec, TestResult
from . import collectors, extended
from .client import API, asc_headers, paged

CREDENTIAL_FIELDS = (
    Field("ASC_ISSUER_ID", "Issuer ID", type="text", required=True,
          help="App Store Connect →「用户和访问 → 集成」页面顶部，整个团队共用一个"),
    Field("ASC_KEY_ID", "Key ID", type="text", required=True,
          help="团队密钥列表里那一列"),
    Field("ASC_P8", "私钥 .p8 文件", type="file", required=True,
          help="只能下载一次。读取报表需有相应权限；创建缺少的 Analytics 报表请求需要管理员角色"),
    Field("ASC_VENDOR_NUMBER", "Vendor Number", type="text", required=True,
          help="在「销售和趋势报告」页面上，形如「your name - 12345678」的数字部分。"
               "不是右上角账号名后那串（那是 Team/Provider ID，填进去报 PARAMETER_ERROR）"),
    Field("ASC_WEBHOOK_SECRET", "App Store Connect Webhook Secret", type="secret",
          help="可选。保存基础密钥，然后在「管理 → 应用 → 平台回调」获取该应用专用的签名短语。"),
    Field("ASC_SERVER_KEY_ID", "App Store Server API Key ID", type="text",
          help="可选。用于读取 App Store Server API 的内购密钥 ID。"),
    Field("ASC_SERVER_P8", "App Store Server API 私钥 .p8 文件", type="file",
          help="可选。与 App Store Server API Key ID 配套，用于回补通知及查询交易。"),
)

ERROR_HINTS = (
    ("FORBIDDEN_ERROR",
     "密钥角色不够——销售报告和 Analytics 都要求「管理员」角色，且角色生成后无法修改。"
     "去「用户和访问 → 集成 → 团队密钥」新建一个管理员密钥（.p8 当场下载），再更新此连接"),
    ("PARAMETER_ERROR",
     "Vendor Number 大概率填错了：不是右上角那串（那是 Team ID），"
     "去「销售和趋势报告」页面找形如「your name - 12345678」的数字"),
    ("CERTIFICATE_VERIFY_FAILED",
     "本机 SSL 信任库不完整（Zscaler 单证书环境）。包内已自动补系统 CA bundle，"
     "若仍失败，确认 /etc/ssl/cert.pem 或 Homebrew 的 cert.pem 存在"),
    ("NOT_AUTHORIZED",
     "JWT 无效：检查 Issuer ID / Key ID / .p8 是否来自同一把密钥"),
)


def test_connection(ctx: CollectContext) -> TestResult:
    """最轻量的真实调用：列 App。顺带把账号下的 App 列出来给「发现」用。"""
    started = time.monotonic()
    if ctx.external_id:
        return _test_app(ctx, started)
    try:
        items = paged(ctx, f"{API}/apps?fields[apps]=name,bundleId")
    except PermissionDenied as exc:
        hint = PROVIDER.explain(str(exc)) or "403 权限不足"
        return TestResult(False, hint, int((time.monotonic() - started) * 1000))
    except Exception as exc:  # noqa: BLE001
        hint = PROVIDER.explain(str(exc)) or str(exc)[:300]
        return TestResult(False, hint, int((time.monotonic() - started) * 1000))
    apps = [{"id": a["id"], "name": a["attributes"].get("name"),
             "bundle_id": a["attributes"].get("bundleId")} for a in items]
    return TestResult(True, f"连接成功，账号下 {len(apps)} 个 App",
                      int((time.monotonic() - started) * 1000), {"apps": apps})


def _test_app(ctx: CollectContext, started: float) -> TestResult:
    """Probe app access, Sales and Analytics independently without creating requests."""
    app_id = ctx.external_id
    try:
        result = json.loads(http_get(f"{API}/apps/{app_id}?fields[apps]=name",
                                     asc_headers(ctx), retries=1, timeout=20))
        name = result["data"]["attributes"]["name"]
    except (RuntimeError, KeyError, ValueError) as exc:
        message = PROVIDER.explain(str(exc)) or "Check that the key can read this Apple App ID."
        return TestResult(False, message, int((time.monotonic() - started) * 1000))
    detail = {"name": name}
    if not (ctx.cred.get("ASC_VENDOR_NUMBER") or "").isdigit():
        detail["sales"] = "invalid_vendor"
    else:
        try:
            day = today_utc() - timedelta(days=3)
            raw = collectors._fetch_sales(ctx, "DAILY", day.isoformat())
            detail["sales"] = "available" if raw is not None else "waiting"
        except PermissionDenied:
            detail["sales"] = "denied"
        except RuntimeError as exc:
            detail["sales"] = "invalid_vendor" if "PARAMETER_ERROR" in str(exc) else "unavailable"
    try:
        requests = paged(ctx, f"{API}/apps/{app_id}/analyticsReportRequests")
        active = any(not item.get("attributes", {}).get("stoppedDueToInactivity") for item in requests)
        detail["analytics"] = "readable" if active else "no_request"
    except PermissionDenied:
        detail["analytics"] = "denied"
    except RuntimeError:
        detail["analytics"] = "unavailable"
    return TestResult(True, "App access verified.", int((time.monotonic() - started) * 1000), detail)


COLLECTORS = (
    CollectorSpec(
        key="apple.sales", provider="apple", name="销售报告（每日下载）",
        scope="connection", default_cron="0 11 * * *",
        run=collectors.collect_sales,
        produces=(DataLine("downloads_daily", "每日下载", 2),),
        description="回填每日销售 TSV；苹果只保留 365 天，_empty 记录 10 天内自动重试",
    ),
    CollectorSpec(
        key="apple.sales_periodic", provider="apple", name="销售报告（周/月/年）",
        scope="connection", default_cron="30 11 * * 1",
        run=collectors.collect_sales_periodic,
        produces=(DataLine("downloads_periodic", "周/月/年下载", 9),),
        description="双轨备份：周报告保留 52 周、月报告 12 个月，过期不可追",
    ),
    CollectorSpec(
        key="apple.subscriptions", provider="apple", name="订阅报告（每日）",
        scope="connection", default_cron="45 11 * * *",
        run=collectors.collect_subscriptions,
        produces=(DataLine("subscriptions", "订阅与事件", 2),),
        description="每日订阅存量与订阅事件 TSV（version=1_3）；403 无权时静默跳过",
    ),
    CollectorSpec(
        key="apple.finance", provider="apple", name="财务报告（月度）",
        scope="connection", default_cron="15 12 5 * *",
        run=collectors.collect_finance,
        produces=(DataLine("finance_monthly", "月度财务结算", 35),),
        description="过去 12 个完整月的财务结算 TSV（ZZ/Z1 回退）；403 无权时静默跳过",
    ),
    CollectorSpec(
        key="apple.win_back", provider="apple", name="订阅回流资格",
        scope="connection", default_cron="25 12 * * *",
        run=extended.collect_win_back,
        produces=(DataLine("apple_win_back_eligibility", "订阅回流资格报告", 3),),
        description="按账号归档 Win-back Eligibility 合计并按应用投影。报告保留退订规模及回流资格维度。",
    ),
    CollectorSpec(
        key="apple.analytics", provider="apple", name="Analytics 报告",
        scope="target", default_cron="30 12 * * *",
        run=collectors.collect_analytics,
        produces=(
            DataLine("sessions_daily", "会话 / DAU", 2),
            DataLine("install_delete_daily", "安装与删除", 2),
            DataLine("discovery_daily", "展示与产品页浏览", 3),
            DataLine("opt_in_daily", "分享数据同意率", 3),
        ),
        description="自动创建报告请求并下载基础看板使用的 Analytics 报表。首次可能需要等待平台生成。",
    ),
    CollectorSpec(
        key="apple.extended", provider="apple", name="App Store 报表与应用资料",
        scope="target", default_cron="15 13 * * *",
        run=extended.collect_extended,
        produces=tuple(DataLine(key, name, lag) for key, name, lag in extended.DATA_LINES),
        description="订阅来源、TestFlight、审核、性能、商品和地区。发现更多 Analytics 后下载已验证的报表。",
    ),
    CollectorSpec(
        key="apple.diagnostics", provider="apple", name="性能与诊断",
        scope="target", default_cron="45 12 * * *",
        run=collectors.collect_diagnostics,
        produces=(DataLine("diagnostics", "性能指标与诊断签名", 3),),
        description="Xcode 性能/功耗指标（perfPowerMetrics）与最新 2 个上线版本的诊断签名",
    ),
    CollectorSpec(
        key="apple.reviews", provider="apple", name="评论",
        scope="target", default_cron="0 */12 * * *",
        run=collectors.collect_reviews,
        produces=(DataLine("reviews", "评论", 1),),
    ),
    CollectorSpec(
        key="apple.ratings", provider="apple", name="各国星级",
        scope="target", default_cron="20 11 * * *",
        run=collectors.collect_ratings_summary,
        produces=(DataLine("ratings", "评分", 1),),
        description="iTunes lookup 公开接口；商店清单从销售数据动态取（写死会漏国家）",
    ),
    CollectorSpec(
        key="apple.versions", provider="apple", name="版本时间轴",
        scope="target", default_cron="40 11 * * *",
        run=collectors.collect_versions,
        produces=(DataLine("versions", "版本记录", 1),),
        description="createdDate 比实际放量早一两天，看趋势够用",
    ),
    CollectorSpec(
        key="apple.aso", provider="apple", name="ASO 与商店实验",
        scope="target", default_cron="50 11 * * *",
        run=collectors.collect_aso,
        produces=(DataLine("aso_ranks", "ASO 排名与商店实验", 1),),
        description="ASC 商店实验元数据（CPP/PPO/App Events）与零鉴权公开榜单/关键词排名追踪",
    ),
)

PROVIDER = ProviderSpec(
    key="apple",
    name="App Store Connect",
    collectors=COLLECTORS,
    credential_fields=CREDENTIAL_FIELDS,
    target_field=Field("external_id", "Apple App ID", required=True,
                       help="App Store Connect 里 App 信息页 URL 中的那串数字，"
                            "或用连接的「测试」结果里列出的 App 直接选"),
    error_hints=ERROR_HINTS,
    test=test_connection,
)
