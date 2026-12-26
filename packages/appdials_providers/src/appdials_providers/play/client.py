"""Google API 客户端：service account 换 token + 403 翻译。"""

from __future__ import annotations

import json

from .._http import http_post_form
from .._jwt import rs256_assertion
from ..types import CollectContext

SA_HINT = (
    "去 Google Cloud Console 建 service account 下载 JSON，"
    "再在 Play Console →「用户和权限」邀请该邮箱并授予「查看应用信息和下载批量报告」"
)


def explain_denied(exc: Exception) -> str:
    """把 Google 那一大坨 403 JSON 翻成一句人话。

    这两种「还没配好」的情况会天天遇到，原样打印整段 JSON 会把日志刷得没法看。
    """
    text = str(exc)
    if "SERVICE_DISABLED" in text or "has not been used in project" in text:
        return "GCP 项目还没启用这个 API（网页上点一次「启用」，无法用 API 代劳）"
    if "storage.objects.list" in text or "does not have storage" in text:
        return ("GCS 桶权限还没生效——在 Play Console 授予「查看应用信息和批量下载报告」后，"
                "Google 侧同步最多要 24 小时，明天再跑一次")
    if "403" in text:
        return "权限不足，检查 Play Console 里 service account 的账号权限"
    return text[:200]


def google_token(ctx: CollectContext, scope: str) -> str:
    """service account JWT → access token。RS256 同样借系统 openssl 完成。"""
    sa = json.loads(ctx.require("PLAY_SA_JSON", SA_HINT))
    assertion = rs256_assertion(sa["client_email"], sa["private_key"], scope=scope)
    payload = http_post_form(
        "https://oauth2.googleapis.com/token",
        {"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion},
    )
    return payload["access_token"]
