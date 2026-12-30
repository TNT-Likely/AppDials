"""Google Play 写操作（直接通过 Android Publisher API 执行）。"""

from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import quote

from .._http import PermissionDenied, http_post_json
from ..types import CollectContext
from .client import explain_denied, google_token

ANDROIDPUBLISHER_SCOPE = "https://www.googleapis.com/auth/androidpublisher"


def _format_last_edited(value) -> str | None:
    """把 Android Publisher 的 Timestamp（{seconds, nanos}）规整为 ISO UTC 字符串。"""
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, dict) and value.get("seconds") is not None:
        try:
            secs = int(value["seconds"])
            return datetime.fromtimestamp(secs, timezone.utc).replace(microsecond=0).isoformat()
        except (TypeError, ValueError, OverflowError):
            return None
    return None


def reply_review(
    ctx: CollectContext,
    package: str,
    review_id: str,
    reply_text: str,
) -> dict:
    """直接回复一条 Google Play 用户评论。

    依赖 GCP 启用 Google Play Android Developer API，且 Play Console 中为
    service account 授予「回复评价（Reply to reviews）」权限。
    """
    pkg = (package or "").strip()
    rid = (review_id or "").strip()
    text = (reply_text or "").strip()
    if not pkg:
        raise ValueError("package must not be empty")
    if not rid:
        raise ValueError("review_id must not be empty")
    if not text:
        raise ValueError("reply_text must not be empty")

    token = google_token(ctx, ANDROIDPUBLISHER_SCOPE)
    url = (
        f"https://androidpublisher.googleapis.com/androidpublisher/v3/"
        f"applications/{quote(pkg, safe='')}/reviews/{quote(rid, safe='')}:reply"
    )
    try:
        resp = http_post_json(
            url,
            {"replyText": text},
            {"Authorization": f"Bearer {token}"},
        )
    except PermissionDenied as exc:
        raise PermissionDenied(
            "Google Play 评论回复权限不足：请在 GCP 启用 Google Play Android Developer API，"
            "并在 Play Console →「用户和权限」为该 service account 授予"
            "「回复评价（Reply to reviews）」权限。"
            f"（{explain_denied(exc)}）"
        ) from exc

    result = resp.get("result") if isinstance(resp, dict) and isinstance(resp.get("result"), dict) else (resp or {})
    return {
        "reply_text": result.get("replyText") or text,
        "last_edited": _format_last_edited(result.get("lastEdited")),
    }
