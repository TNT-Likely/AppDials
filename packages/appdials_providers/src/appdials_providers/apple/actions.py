"""App Store Connect 写操作辅助函数（评论回复、分阶段发布控制）。

刻意零第三方依赖，仅通过统一 HTTP 基建调用 App Store Connect API v1。
"""

from __future__ import annotations

import json
from urllib.parse import quote

from .._http import PermissionDenied, http_delete, http_get, http_patch_json, http_post_json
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


_MAX_STACK_FRAMES = 25


def _format_stack_frame(frame: object) -> str | None:
    if isinstance(frame, str):
        cleaned = frame.strip()
        return cleaned or None
    if not isinstance(frame, dict):
        return None
    binary = (
        (frame.get("binaryName") or "").strip()
        or (frame.get("binary") or "").strip()
        or (frame.get("imageName") or "").strip()
    )
    symbol = (
        (frame.get("symbolName") or "").strip()
        or (frame.get("symbol") or "").strip()
    )
    offset = frame.get("offsetIntoBinaryTextSegment")
    if offset is None:
        offset = frame.get("offset")
    address = frame.get("address")

    if binary and symbol:
        base = f"{binary} :: {symbol}"
    elif symbol:
        base = symbol
    elif binary:
        base = binary
    elif address is not None:
        base = hex(address) if isinstance(address, int) else str(address)
    else:
        return None

    if offset is not None and str(offset).strip() != "":
        off_str = str(offset).strip()
        suffix = f" ({off_str})" if off_str.startswith(("+", "-")) else f" (+{off_str})"
        return f"{base}{suffix}"
    return base


def _flatten_call_stack_frames(nodes: object, out: list[str], max_frames: int) -> None:
    if not isinstance(nodes, list) or len(out) >= max_frames:
        return
    # 若存在 sampleCount，优先沿采样占比最高的热路径展开
    ordered = sorted(
        (n for n in nodes if isinstance(n, dict)),
        key=lambda n: -(n.get("sampleCount") or 0) if isinstance(n.get("sampleCount"), (int, float)) else 0,
    )
    for node in ordered:
        if len(out) >= max_frames:
            return
        line = _format_stack_frame(node)
        if line:
            out.append(line)
        sub = node.get("subFrames")
        if sub:
            _flatten_call_stack_frames(sub, out, max_frames)


def _extract_frames(entry: dict, max_frames: int = _MAX_STACK_FRAMES) -> list[str]:
    frames: list[str] = []

    # 1) Apple Xcode Metrics callStackTree 结构
    tree = entry.get("callStackTree")
    trees = tree if isinstance(tree, list) else ([tree] if isinstance(tree, dict) else [])
    for item in trees:
        if not isinstance(item, dict) or len(frames) >= max_frames:
            continue
        stacks = item.get("callStacks")
        if isinstance(stacks, list) and stacks:
            attributed = [s for s in stacks if isinstance(s, dict) and s.get("threadAttributed")]
            chosen = attributed if attributed else [s for s in stacks if isinstance(s, dict)]
            for stack in chosen:
                if len(frames) >= max_frames:
                    break
                _flatten_call_stack_frames(stack.get("callStackRootFrames"), frames, max_frames)
        elif item.get("callStackRootFrames"):
            _flatten_call_stack_frames(item.get("callStackRootFrames"), frames, max_frames)

    if frames:
        return frames[:max_frames]

    # 2) 直接挂在 entry 上的 callStackRootFrames
    if entry.get("callStackRootFrames"):
        _flatten_call_stack_frames(entry.get("callStackRootFrames"), frames, max_frames)
        if frames:
            return frames[:max_frames]

    # 3) 扁平 frames / callStack 列表
    for key in ("frames", "callStack", "stackFrames"):
        raw = entry.get(key)
        if isinstance(raw, list):
            for item in raw:
                if len(frames) >= max_frames:
                    break
                line = _format_stack_frame(item)
                if line:
                    frames.append(line)
            if frames:
                return frames[:max_frames]

    return frames


def _normalize_diagnostic_log(
    entry: dict,
    *,
    product: dict | None = None,
    fallback_insight: str = "",
    max_frames: int = _MAX_STACK_FRAMES,
) -> dict:
    prod = product if isinstance(product, dict) else {}
    meta = entry.get("diagnosticMetaData") or entry.get("metadata") or {}
    if not isinstance(meta, dict):
        meta = {}

    version = str(
        meta.get("appVersion")
        or entry.get("appVersion")
        or entry.get("version")
        or prod.get("appVersion")
        or ""
    ).strip()
    build = str(
        meta.get("buildVersion")
        or meta.get("appBuildVersion")
        or entry.get("buildVersion")
        or entry.get("build")
        or prod.get("buildVersion")
        or ""
    ).strip()
    os_version = str(
        meta.get("osVersion")
        or entry.get("osVersion")
        or entry.get("os_version")
        or ""
    ).strip()
    device = str(
        meta.get("deviceType")
        or meta.get("device")
        or entry.get("deviceType")
        or entry.get("device")
        or ""
    ).strip()

    termination = str(
        meta.get("terminationReason")
        or entry.get("terminationReason")
        or entry.get("termination_reason")
        or ""
    ).strip()
    if not termination:
        exc_type = str(meta.get("exceptionType") or entry.get("exceptionType") or "").strip()
        signal = str(meta.get("signal") or entry.get("signal") or "").strip()
        detail = str(meta.get("eventDetail") or meta.get("event") or entry.get("insightString") or "").strip()
        if exc_type and signal:
            termination = f"{exc_type} ({signal})"
        else:
            termination = exc_type or signal or detail or fallback_insight

    return {
        "version": version,
        "build": build,
        "os_version": os_version,
        "device": device,
        "termination_reason": termination,
        "frames": _extract_frames(entry, max_frames=max_frames),
    }


def parse_diagnostic_logs(payload: dict, *, max_frames: int = _MAX_STACK_FRAMES) -> list[dict]:
    """解析 Apple diagnosticSignatures/{id}/logs 响应 JSON（兼容 productData 与扁平日志）。"""
    if not isinstance(payload, dict):
        return []
    out: list[dict] = []

    product_data = payload.get("productData")
    if isinstance(product_data, list):
        for product in product_data:
            if not isinstance(product, dict):
                continue
            insights = [
                ins for ins in (product.get("diagnosticInsights") or []) if isinstance(ins, dict)
            ]
            fallback_insight = next(
                (str(ins.get("insightString")).strip() for ins in insights if ins.get("insightString")),
                "",
            )
            logs = product.get("diagnosticLogs")
            if isinstance(logs, list) and logs:
                for entry in logs:
                    if isinstance(entry, dict):
                        out.append(
                            _normalize_diagnostic_log(
                                entry,
                                product=product,
                                fallback_insight=fallback_insight,
                                max_frames=max_frames,
                            )
                        )
            elif insights:
                for ins in insights:
                    if ins.get("callStackTree") or ins.get("frames") or ins.get("diagnosticMetaData") or ins.get("insightString"):
                        out.append(
                            _normalize_diagnostic_log(
                                ins,
                                product=product,
                                fallback_insight=fallback_insight,
                                max_frames=max_frames,
                            )
                        )

    if out:
        return out

    # 兼容顶层 diagnosticLogs / logs / data 扁平结构
    for key in ("diagnosticLogs", "logs", "data"):
        items = payload.get(key)
        if isinstance(items, list) and items:
            for item in items:
                if not isinstance(item, dict):
                    continue
                entry = item.get("attributes") if isinstance(item.get("attributes"), dict) else item
                out.append(_normalize_diagnostic_log(entry, max_frames=max_frames))
            if out:
                return out

    return out


def fetch_diagnostic_logs(
    ctx: CollectContext,
    signature_id: str,
    *,
    limit: int = 5,
) -> list[dict]:
    """按需拉取单个 App Store Connect 诊断签名的堆栈日志（默认前 5 条，每条最多 25 帧）。"""
    if not signature_id or not str(signature_id).strip():
        raise ValueError("signature_id is required")
    capped_limit = max(1, int(limit))
    sig_id = quote(str(signature_id).strip(), safe="")
    headers = {
        **asc_headers(ctx),
        "Accept": "application/vnd.apple.xcode-metrics+json, application/json",
    }
    url = f"{API}/diagnosticSignatures/{sig_id}/logs?limit={capped_limit}"
    try:
        raw = http_get(url, headers)
    except PermissionDenied:
        raise
    except RuntimeError as exc:
        if "HTTP 404" in str(exc):
            return []
        raise
    if not raw:
        return []
    payload = json.loads(raw)
    return parse_diagnostic_logs(payload)[:capped_limit]
