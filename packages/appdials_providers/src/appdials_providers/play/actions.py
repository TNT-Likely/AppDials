"""Google Play 写操作（直接通过 Android Publisher API 执行）。"""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from threading import Lock
from urllib.parse import quote

from .._http import PermissionDenied, http_delete, http_get, http_post_json, http_put_json
from ..types import CollectContext
from .client import explain_denied, google_token

ANDROIDPUBLISHER_SCOPE = "https://www.googleapis.com/auth/androidpublisher"
_ROLLOUT_ACTIONS = frozenset({"HALT", "RESUME", "UPDATE_FRACTION", "COMPLETE"})
_EDIT_LOCKS_GUARD = Lock()
_EDIT_LOCKS: dict[str, Lock] = {}


def publisher_edit_lock(package: str) -> Lock:
    """A new edit invalidates an existing one, even when reading it."""
    with _EDIT_LOCKS_GUARD:
        return _EDIT_LOCKS.setdefault(package, Lock())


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


def _validate_rollout_fraction(value) -> float:
    if value is None or isinstance(value, bool):
        raise ValueError("user_fraction must be between 0.01 and 0.99")
    try:
        frac = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("user_fraction must be between 0.01 and 0.99") from exc
    if not math.isfinite(frac) or frac < 0.01 or frac > 0.99:
        raise ValueError(f"user_fraction must be between 0.01 and 0.99, got {value!r}")
    return round(frac, 4)


def _normalize_rollout_release(track: str, rel: dict) -> dict:
    frac_raw = rel.get("userFraction")
    user_fraction: float | None = None
    if frac_raw is not None:
        try:
            user_fraction = float(frac_raw)
        except (TypeError, ValueError):
            user_fraction = None
    return {
        "track": track,
        "name": str(rel.get("name") or ""),
        "version_codes": [
            str(vc) for vc in (rel.get("versionCodes") or [])
            if vc is not None and str(vc) != ""
        ],
        "status": str(rel.get("status") or ""),
        "user_fraction": user_fraction,
    }


def update_play_rollout(
    ctx: CollectContext,
    package: str,
    track: str,
    version_code: str,
    action: str,
    user_fraction: float | None = None,
) -> dict:
    """控制 Google Play 分阶段灰度发布（HALT / RESUME / UPDATE_FRACTION / COMPLETE）。

    打开临时 edit → 读取指定轨道 → 修改目标 version_code 对应 release → PUT 更新并 commit；
    commit 前任意环节失败均尽力删除临时 edit。
    """
    pkg = (package or "").strip()
    trk = (track or "").strip()
    vc = str(version_code).strip() if version_code is not None else ""
    act = (action or "").strip().upper()

    if not pkg:
        raise ValueError("package must not be empty")
    if not trk:
        raise ValueError("track must not be empty")
    if not vc:
        raise ValueError("version_code must not be empty")
    if act not in _ROLLOUT_ACTIONS:
        raise ValueError(
            f"Unsupported rollout action: {action!r} "
            f"(expected one of {', '.join(sorted(_ROLLOUT_ACTIONS))})"
        )

    validated_fraction: float | None = None
    if act == "UPDATE_FRACTION":
        validated_fraction = _validate_rollout_fraction(user_fraction)
    elif act == "RESUME" and user_fraction is not None:
        validated_fraction = _validate_rollout_fraction(user_fraction)

    token = google_token(ctx, ANDROIDPUBLISHER_SCOPE)
    headers = {"Authorization": f"Bearer {token}"}
    base_url = (
        f"https://androidpublisher.googleapis.com/androidpublisher/v3/"
        f"applications/{quote(pkg, safe='')}"
    )
    edits_url = f"{base_url}/edits"

    def _wrap_denied(exc: PermissionDenied) -> PermissionDenied:
        return PermissionDenied(
            "Google Play 灰度发布控制权限不足：请在 GCP 启用 Google Play Android Developer API，"
            "并在 Play Console →「用户和权限」为该 service account 授予"
            "「发布到正式版 / 管理测试轨道（Manage production releases / Manage testing track releases）」权限。"
            f"（{explain_denied(exc)}）"
        )

    with publisher_edit_lock(pkg):
        try:
            edit = http_post_json(edits_url, {}, headers)
        except PermissionDenied as exc:
            raise _wrap_denied(exc) from exc

        edit_id = (edit or {}).get("id")
        if not edit_id:
            raise RuntimeError("Android Publisher API 未返回 edit id")

        edit_url = f"{edits_url}/{quote(str(edit_id), safe='')}"
        track_url = f"{edit_url}/tracks/{quote(trk, safe='')}"
        committed = False

        try:
            track_payload = json.loads(http_get(track_url, headers))
            if not isinstance(track_payload, dict):
                raise RuntimeError(f"Unexpected track response for {trk!r}")
            releases = track_payload.get("releases") or []
            target_release: dict | None = None
            for rel in releases:
                if not isinstance(rel, dict):
                    continue
                codes = [str(c) for c in (rel.get("versionCodes") or [])]
                if vc in codes:
                    target_release = rel
                    break
            if target_release is None:
                raise ValueError(f"Version code {vc!r} not found in track {trk!r}")

            if act == "HALT":
                target_release["status"] = "halted"
            elif act == "RESUME":
                frac = (
                    validated_fraction
                    if validated_fraction is not None
                    else _validate_rollout_fraction(target_release.get("userFraction"))
                )
                target_release["status"] = "inProgress"
                target_release["userFraction"] = frac
            elif act == "UPDATE_FRACTION":
                assert validated_fraction is not None
                target_release["status"] = "inProgress"
                target_release["userFraction"] = validated_fraction
            elif act == "COMPLETE":
                target_release["status"] = "completed"
                target_release.pop("userFraction", None)

            track_payload.setdefault("track", trk)
            put_resp = http_put_json(track_url, track_payload, headers)
            http_post_json(f"{edit_url}:commit", {}, headers)
            committed = True
        except PermissionDenied as exc:
            if not committed:
                try:
                    http_delete(edit_url, headers)
                except Exception:  # noqa: BLE001
                    pass
            raise _wrap_denied(exc) from exc
        except Exception:
            if not committed:
                try:
                    http_delete(edit_url, headers)
                except Exception:  # noqa: BLE001
                    pass
            raise

        updated_release = target_release
        if isinstance(put_resp, dict):
            for rel in put_resp.get("releases") or []:
                if isinstance(rel, dict) and vc in [str(c) for c in (rel.get("versionCodes") or [])]:
                    updated_release = rel
                    break
            resp_track = str(put_resp.get("track") or trk)
        else:
            resp_track = trk

        return _normalize_rollout_release(resp_track, updated_release)
