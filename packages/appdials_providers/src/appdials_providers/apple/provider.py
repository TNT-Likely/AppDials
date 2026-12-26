"""App Store Connect 的 ProviderSpec：凭据字段、错误映射、测试连接。

help 文本是资产不是装饰——每一条都对应一次实际踩过的坑，别为了简洁删掉。
"""

from __future__ import annotations

import json
import time

from .._http import PermissionDenied, http_get
from ..types import CollectContext, CollectorSpec, DataLine, Field, ProviderSpec, TestResult
from . import collectors
from .client import API, asc_headers

CREDENTIAL_FIELDS = (
    Field("ASC_ISSUER_ID", "Issuer ID", type="text", required=True,
          help="App Store Connect →「用户和访问 → 集成」页面顶部，整个团队共用一个"),
    Field("ASC_KEY_ID", "Key ID", type="text", required=True,
          help="团队密钥列表里那一列"),
    Field("ASC_P8", "私钥 .p8 文件", type="file", required=True,
          help="只能下载一次。密钥角色必须选「管理员」——「App 管理」读不了销售报告和 "
               "Analytics（403），且角色生成后无法修改，选错只能重建"),
    Field("ASC_VENDOR_NUMBER", "Vendor Number", type="text", required=True,
          help="在「销售和趋势报告」页面上，形如「your name - 12345678」的数字部分。"
               "不是右上角账号名后那串（那是 Team/Provider ID，填进去报 PARAMETER_ERROR）"),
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
    try:
        payload = json.loads(http_get(
            f"{API}/apps?fields[apps]=name,bundleId&limit=50", asc_headers(ctx)))
    except PermissionDenied as exc:
        hint = PROVIDER.explain(str(exc)) or "403 权限不足"
        return TestResult(False, hint, int((time.monotonic() - started) * 1000))
    except Exception as exc:  # noqa: BLE001
        hint = PROVIDER.explain(str(exc)) or str(exc)[:300]
        return TestResult(False, hint, int((time.monotonic() - started) * 1000))
    apps = [{"id": a["id"], "name": a["attributes"].get("name"),
             "bundle_id": a["attributes"].get("bundleId")} for a in payload.get("data", [])]
    return TestResult(True, f"连接成功，账号下 {len(apps)} 个 App",
                      int((time.monotonic() - started) * 1000), {"apps": apps})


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
        key="apple.analytics", provider="apple", name="Analytics 报告",
        scope="target", default_cron="30 12 * * *",
        run=collectors.collect_analytics,
        produces=(
            DataLine("sessions_daily", "会话 / DAU", 2),
            DataLine("install_delete_daily", "安装与删除", 2),
            DataLine("discovery_daily", "展示与产品页浏览", 3),
            DataLine("opt_in_daily", "分享数据同意率", 3),
        ),
        description="自动创建报告请求（首次要等苹果 1~2 天）；156 种报告只取白名单里的 8 类",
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
