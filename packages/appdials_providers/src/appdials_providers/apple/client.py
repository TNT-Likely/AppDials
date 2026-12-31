"""App Store Connect API 客户端封装：JWT 头 + 翻页。"""

from __future__ import annotations

import json
from urllib.parse import urlsplit

from .._http import http_get
from .._jwt import es256_jwt
from ..types import CollectContext

API = "https://api.appstoreconnect.apple.com/v1"

P8_HINT = (
    "在 App Store Connect →「用户和访问 → 集成」生成团队密钥，"
    "角色必须选「管理员」（「App 管理」读不了销售报告，且角色生成后无法修改），"
    ".p8 只能当场下载一次"
)


def asc_headers(ctx: CollectContext) -> dict[str, str]:
    issuer = ctx.require("ASC_ISSUER_ID", "「用户和访问 → 集成」页面顶部，整个团队共用一个")
    key_id = ctx.require("ASC_KEY_ID")
    p8 = ctx.require("ASC_P8", P8_HINT)
    token = es256_jwt(issuer, key_id, p8, audience="appstoreconnect-v1")
    return {"Authorization": f"Bearer {token}"}


def paged(ctx: CollectContext, url: str, limit: int = 200, *,
          included: dict[tuple[str, str], dict] | None = None,
          max_items: int | None = None) -> list[dict]:
    """跟着 links.next 把所有页拉完，返回 data 数组的拼接。"""
    out: list[dict] = []
    next_url = f"{url}{'&' if '?' in url else '?'}limit={limit}"
    headers = asc_headers(ctx)
    seen = set()
    while next_url:
        origin = urlsplit(next_url)
        if origin.scheme != "https" or origin.netloc != "api.appstoreconnect.apple.com" or next_url in seen:
            raise RuntimeError("Invalid App Store Connect pagination link")
        seen.add(next_url)
        payload = json.loads(http_get(next_url, headers))
        out.extend(payload.get("data", []))
        if included is not None:
            for item in payload.get("included") or []:
                if item.get("type") and item.get("id"):
                    included[item["type"], item["id"]] = item.get("attributes") or {}
        if max_items is not None and len(out) >= max_items:
            return out[:max_items]
        next_url = payload.get("links", {}).get("next")
    return out
