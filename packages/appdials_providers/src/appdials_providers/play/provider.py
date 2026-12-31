"""Google Play 的 ProviderSpec。"""

from __future__ import annotations

import json
import time
from urllib.parse import quote, urlencode

from .._http import PermissionDenied, http_get
from ..types import CollectContext, CollectorSpec, DataLine, Field, ProviderSpec, TestResult
from . import collectors, publisher, rtdn
from .client import explain_denied, google_token

CREDENTIAL_FIELDS = (
    Field("PLAY_SA_JSON", "Service Account JSON", type="file", required=True,
          help="Google Cloud Console 建 service account 后下载的密钥 JSON。"
               "还需去 Play Console →「用户和权限」邀请该邮箱，授予"
               "「查看应用信息和下载批量报告」（授权后 GCS 同步最多 24 小时）"),
    Field("PLAY_GCS_BUCKET", "GCS 报告桶名", type="text", required=True,
          help="Play Console →「下载报告」页面可见，形如 pubsite_prod_<数字>",
          placeholder="pubsite_prod_..."),
    Field(rtdn.SUBSCRIPTIONS_CREDENTIAL, "Play RTDN Pub/Sub subscriptions", type="text",
          help="Optional: map each package to a dedicated Pub/Sub pull subscription in JSON. "
               "Grant the service account subscriber and purchase-read permissions.",
          placeholder='{"com.example.app":"projects/project/subscriptions/play-app"}'),
)

ERROR_HINTS = (
    ("SERVICE_DISABLED", "GCP 项目还没启用对应 API——去控制台网页点一次「启用」，无法用 API 代劳"),
    ("has not been used in project", "GCP 项目还没启用对应 API——去控制台网页点一次「启用」"),
    ("storage.objects.list",
     "GCS 桶权限还没生效——Play Console 授予「查看应用信息和批量下载报告」后，"
     "Google 侧同步最多 24 小时；也注意 GCS 对「桶不存在」和「无权限」都返回 403"),
    ("does not have storage",
     "GCS 桶权限还没生效（或桶名写错）——GCS 对「桶不存在」和「无权限」都返回 403，"
     "先核对桶名是否与 Play Console「下载报告」页一致"),
    ("Reply to reviews",
     "请在 GCP 启用 Google Play Android Developer API，并在 Play Console →「用户和权限」"
     "为该 service account 授予「回复评价（Reply to reviews）」权限"),
)


def test_connection(ctx: CollectContext) -> TestResult:
    """换 token（验证 SA JSON）+ 列桶 1 个对象（验证批量报告权限）。"""
    started = time.monotonic()
    try:
        token = google_token(ctx, "https://www.googleapis.com/auth/devstorage.read_only")
    except Exception as exc:  # noqa: BLE001
        return TestResult(False, f"service account 换取 token 失败：{str(exc)[:300]}",
                          int((time.monotonic() - started) * 1000))
    bucket = ctx.cred.get("PLAY_GCS_BUCKET")
    if not bucket:
        if ctx.external_id:
            return TestResult(False, "Enter the Play Console bulk reports bucket.",
                              int((time.monotonic() - started) * 1000))
        return TestResult(True, "token 获取成功（未填桶名，批量报告不可用）",
                          int((time.monotonic() - started) * 1000))
    prefix = f"stats/installs/installs_{ctx.external_id}_" if ctx.external_id else "stats"
    query = urlencode({"prefix": prefix, "maxResults": 1, "fields": "items(name)"})
    try:
        body = json.loads(http_get(
            f"https://storage.googleapis.com/storage/v1/b/{quote(bucket, safe='')}/o?{query}",
            {"Authorization": f"Bearer {token}"}, retries=1, timeout=20))
    except (PermissionDenied, RuntimeError) as exc:
        return TestResult(False, explain_denied(exc), int((time.monotonic() - started) * 1000))
    n = len(body.get("items") or [])
    if ctx.external_id:
        detail = {"reports": "available" if n else "waiting"}
        return TestResult(True, "Play reports bucket is readable.", int((time.monotonic() - started) * 1000),
                          detail)
    return TestResult(True, "连接成功，批量报告桶可读" + ("" if n else "（桶暂时是空的）"),
                      int((time.monotonic() - started) * 1000))


COLLECTORS = (
    CollectorSpec(
        key="play.public_listing", provider="play", name="商店页公开信息",
        scope="target", default_cron="0 12 * * *",
        run=collectors.collect_public_listing,
        produces=(DataLine("listing", "商店页评分/安装档位", 1),),
        description="零凭据网页抓取；页面结构变了会取到 None，不猜值",
    ),
    CollectorSpec(
        key="play.gcs_reports", provider="play", name="批量报告（GCS）",
        scope="target", default_cron="10 12 * * *",
        run=collectors.collect_gcs_reports,
        produces=(
            DataLine("installs_daily", "装机 / 活跃设备", 16),
            DataLine("store_traffic_daily", "获客漏斗", 16),
            DataLine("ratings_daily", "评分", 10),
            DataLine("crashes_daily", "崩溃", 5),
            DataLine("commerce", "收入 / 结算", 5),
            DataLine("subscriptions_daily", "订阅", 5),
        ),
        description="全量非抽样安卓数据（装机、获客、评分、崩溃、订阅与财务销售/结算）。必须比对远端 updated——月度文件每天追加；缺少财务权限时自动跳过收入并保留其余报告",
    ),
    CollectorSpec(
        key="play.vitals", provider="play", name="vitals（性能与崩溃 API）",
        scope="target", default_cron="20 12 * * *",
        run=collectors.collect_vitals,
        produces=(
            DataLine("vitals", "崩溃率 / ANR / 启动与渲染", 4),
            DataLine("error_issues", "异常问题", 4),
        ),
        description="拉取崩溃率、ANR、慢启动、慢渲染、过度唤醒、后台唤醒锁、LMK 与 errorIssues / anomalies；各项独立容错，低量级下部分指标可能为空",
    ),
    CollectorSpec(
        key="play.tracks", provider="play", name="发布轨道与灰度放量",
        scope="target", default_cron="25 12 * * *",
        run=collectors.collect_tracks,
        produces=(DataLine("tracks", "发布轨道 / 灰度比例", 1),),
        description="通过 Android Publisher API 查询各发布轨道（production / beta / alpha / internal）及分阶段灰度比例；缺权限时记录 permission_denied 不中断其余采集",
    ),
    CollectorSpec(
        key="play.reviews", provider="play", name="评论",
        scope="target", default_cron="30 */12 * * *",
        run=collectors.collect_reviews,
        produces=(DataLine("reviews", "评论", 1),),
        description="GCS 月度 CSV 包含历史评论和开发者回复，reviews API 只覆盖近 7 天的活动；直接回复评论需启用 Google Play Android Developer API 并授予回复评价权限",
    ),
    CollectorSpec(
        key="play.publisher", provider="play", name="审核、商品与作废购买",
        scope="target", default_cron="40 12 * * *",
        run=publisher.collect_publisher,
        produces=(
            DataLine("play_release_lifecycle", "发布与审核状态", 1),
            DataLine("play_subscription_catalog", "订阅方案目录", 1),
            DataLine("play_subscription_offers", "订阅优惠", 1),
            DataLine("play_one_time_products", "一次性商品", 1),
            DataLine("play_one_time_offers", "一次性商品优惠", 1),
            DataLine("play_voided_purchases", "作废购买", 2),
            DataLine("play_order_sample", "近期订单核对样本", 5),
        ),
        description="使用只读 Publisher API 获取审核、区域商品与作废购买。",
    ),
    CollectorSpec(
        key="play.rtdn", provider="play", name="Play 实时开发者通知",
        scope="target", default_cron="*/10 * * * *",
        run=rtdn.collect_rtdn,
        produces=(DataLine("play_rtdn", "购买与订阅通知", 1),),
        description="可选：主动拉取独立 Pub/Sub 订阅，核验购买状态，入库后确认投递。",
    ),
)

PROVIDER = ProviderSpec(
    key="play",
    name="Google Play",
    collectors=COLLECTORS,
    credential_fields=CREDENTIAL_FIELDS,
    target_field=Field("external_id", "应用包名", required=True,
                       help="形如 com.example.app", placeholder="com.example.app"),
    error_hints=ERROR_HINTS,
    test=test_connection,
)
