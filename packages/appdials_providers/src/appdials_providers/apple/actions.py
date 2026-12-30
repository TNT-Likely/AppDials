"""App Store Connect 写操作辅助函数（评论回复、分阶段发布控制）。

刻意零第三方依赖，仅通过统一 HTTP 基建调用 App Store Connect API v1。
"""

from __future__ import annotations

from urllib.parse import quote

from .._http import PermissionDenied, http_delete, http_patch_json, http_post_json
from ..types import CollectContext
from .client import API, asc_headers

_PHASED_RELEASE_ACTIONS = {
    "PAUSE": "PAUSED",
    "RESUME": "ACTIVE",
    "COMPLETE": "COMPLETE",
}


def reply_review(
    ctx: CollectContext,
    review_id: str,
    response_body: str,
    existing_response_id: str | None = None,
) -> dict:
    """回复 App Store 评论；若已有旧回复（existing_response_id），先删后建以实现覆盖更新。"""
    if not review_id:
        raise ValueError("review_id is required")
    if not response_body or not response_body.strip():
        raise ValueError("response_body is required")

    headers = asc_headers(ctx)
    if existing_response_id:
        resp_id = quote(existing_response_id, safe="")
        try:
            http_delete(f"{API}/customerReviewResponses/{resp_id}", headers)
        except PermissionDenied:
            raise
        except RuntimeError as exc:
            if "HTTP 404" not in str(exc):
                raise

    payload = {
        "data": {
            "type": "customerReviewResponses",
            "attributes": {"responseBody": response_body},
            "relationships": {
                "review": {
                    "data": {"type": "customerReviews", "id": review_id},
                },
            },
        },
    }
    resp = http_post_json(f"{API}/customerReviewResponses", payload, headers)
    data = resp.get("data") or {}
    attrs = data.get("attributes") or {}
    return {
        "response_id": data.get("id"),
        "response_body": attrs.get("responseBody", response_body),
        "response_date": attrs.get("lastModifiedDate"),
        "state": attrs.get("state"),
    }


def update_phased_release(
    ctx: CollectContext,
    phased_release_id: str,
    action: str,
) -> dict:
    """控制 App Store 分阶段发布状态（PAUSE / RESUME / COMPLETE）。"""
    if not phased_release_id:
        raise ValueError("phased_release_id is required")
    key = (action or "").strip().upper()
    target_state = _PHASED_RELEASE_ACTIONS.get(key)
    if not target_state:
        raise ValueError(
            f"Unsupported phased release action: {action!r} "
            f"(expected one of {', '.join(_PHASED_RELEASE_ACTIONS)})"
        )

    pr_id = quote(phased_release_id, safe="")
    payload = {
        "data": {
            "type": "appStoreVersionPhasedReleases",
            "id": phased_release_id,
            "attributes": {"phasedReleaseState": target_state},
        },
    }
    resp = http_patch_json(
        f"{API}/appStoreVersionPhasedReleases/{pr_id}",
        payload,
        asc_headers(ctx),
    )
    data = resp.get("data") or {}
    attrs = data.get("attributes") or {}
    return {
        "id": data.get("id") or phased_release_id,
        "state": attrs.get("phasedReleaseState") or target_state,
        "start_date": attrs.get("startDate"),
        "current_day": attrs.get("currentDayNumber"),
        "pause_duration": attrs.get("totalPauseDuration"),
    }
