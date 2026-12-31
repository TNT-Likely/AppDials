"""Receive signed release and repository notifications from their official endpoints."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from sqlalchemy import func, or_, text
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_admin, require_live_instance
from ..models import App, CollectorConfig, Connection, PlatformEvent, Target
from ..services import runner
from ..services.credentials import credentials_for

router = APIRouter(prefix="/api/events", tags=["platform events"],
                   dependencies=[Depends(require_live_instance)])

_MAX_PAYLOAD = 1024 * 1024
_GITHUB_OBJECTS = {
    "release": "release",
    "workflow_run": "workflow_run",
    "workflow_job": "workflow_job",
    "deployment": "deployment",
    "deployment_status": "deployment_status",
    "issues": "issue",
    "issue_comment": "comment",
    "pull_request": "pull_request",
    "pull_request_review": "review",
    "discussion": "discussion",
    "discussion_comment": "comment",
    "milestone": "milestone",
}
_APPLE_EVENTS = {
    "appStoreVersionAppVersionStateUpdated": "newValue",
    "buildBetaDetailExternalBuildStateUpdated": "newExternalBuildState",
    "buildUploadStateUpdated": "newState",
    "betaFeedbackScreenshotSubmissionCreated": None,
    "betaFeedbackCrashSubmissionCreated": None,
    "backgroundAssetVersionStateUpdated": "newState",
    "backgroundAssetVersionInternalBetaReleaseCreated": None,
    "backgroundAssetVersionExternalBetaReleaseStateUpdated": "newState",
    "backgroundAssetVersionAppStoreReleaseStateUpdated": "newState",
}


async def _body(request: Request) -> bytes:
    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > _MAX_PAYLOAD:
            raise HTTPException(413, "Platform event exceeds the maximum accepted size.")
        data.extend(part)
    return bytes(data)


def _verify(body: bytes, secret: str | None, header: str, prefix: str) -> None:
    if not secret or not re.fullmatch(rf"{prefix}=[0-9a-f]{{64}}", header):
        raise HTTPException(401, "Webhook signature could not be verified.")
    expected = f"{prefix}={hmac.digest(secret.encode('utf-8'), body, 'sha256').hex()}"
    if not hmac.compare_digest(expected, header):
        raise HTTPException(401, "Webhook signature could not be verified.")


def _apple_phrase(target: Target) -> str | None:
    secret = credentials_for(target.connection).get("ASC_WEBHOOK_SECRET")
    if secret is None:
        return None
    # Most App Store Connect application events have no signed App ID field.
    # Use a separate signing phrase for each target under an ASC connection.
    scope = f"appdials/app-store-connect/webhook/v1:{target.external_id}"
    return hmac.digest(secret.encode("utf-8"), scope.encode("utf-8"), "sha256").hex()


def _payload(body: bytes) -> dict:
    try:
        data = json.loads(body)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise HTTPException(400, "Invalid webhook JSON.") from None
    if not isinstance(data, dict):
        raise HTTPException(400, "Invalid webhook JSON.")
    return data


def _object(value) -> dict:
    return value if isinstance(value, dict) else {}


def _event_id(value) -> str:
    try:
        return str(UUID(value))
    except (AttributeError, TypeError, ValueError):
        raise HTTPException(400, "Webhook has no valid event identifier.") from None


def _field(value) -> str | None:
    if type(value) is int and value >= 0:
        return str(value)
    return value if isinstance(value, str) and re.fullmatch(r"[-_A-Za-z0-9]{1,128}", value) else None


def _event_time(*values) -> datetime:
    for value in values:
        if isinstance(value, str):
            try:
                time = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if time.tzinfo is not None:
                    return time.astimezone(timezone.utc)
            except ValueError:
                continue
    return datetime.now(timezone.utc)


def _active_target(db: Session):
    return (db.query(Target).join(Target.app).join(Target.connection)
            .filter(Target.enabled.is_(True), App.enabled.is_(True), Connection.enabled.is_(True)))


def _apple_binding(db: Session, target_id: int) -> Target:
    target = _active_target(db).filter(Target.id == target_id, Connection.provider == "apple").first()
    if target is None:
        raise HTTPException(404, "Webhook binding is unavailable.")
    return target


@router.get("/apple/{target_id}/configuration", dependencies=[Depends(get_current_admin)])
def apple_configuration(target_id: int, response: Response, db: Session = Depends(get_db)) -> dict:
    phrase = _apple_phrase(_apple_binding(db, target_id))
    if not phrase:
        raise HTTPException(409, "Configure the App Store Connect webhook base secret first.")
    response.headers["Cache-Control"] = "no-store"
    return {"path": f"/api/events/apple/{target_id}", "secret": phrase}


def _receive(db: Session, background: BackgroundTasks, target: Target, source: str, event_id: str,
             kind: str, occurred_at: datetime, payload: dict, collector_keys: tuple[str, ...]) -> dict:
    """The caller holds the SQLite write lock. Reserve normal reads with the event insert."""
    duplicate = PlatformEvent.event_id == event_id
    if fingerprint := payload.get("delivery_fingerprint"):
        duplicate = or_(duplicate, func.json_extract(PlatformEvent.payload, "$.delivery_fingerprint") == fingerprint)
    event = (db.query(PlatformEvent.id)
             .filter(PlatformEvent.source == source, PlatformEvent.target_id == target.id, duplicate).first())
    if event is not None:
        return {"accepted": True, "duplicate": True}

    db.add(PlatformEvent(source=source, target_id=target.id, event_id=event_id, kind=kind,
                         occurred_at=occurred_at, payload=json.dumps(payload)))
    scope = (CollectorConfig.connection_id == target.connection_id
             if source == "github" else CollectorConfig.target_id == target.id)
    ids = [row[0] for row in db.query(CollectorConfig.id).filter(
        scope, CollectorConfig.enabled.is_(True), CollectorConfig.collector_key.in_(collector_keys),
    ).order_by(CollectorConfig.id)]
    if not ids:
        db.commit()
        return {"accepted": True, "duplicate": False}
    for _, task in runner.prepare_refresh(db, ids):
        if task:
            background.add_task(task)
    return {"accepted": True, "duplicate": False}


@router.post("/github/{connection_id}", status_code=202)
def receive_github(connection_id: int, request: Request, background: BackgroundTasks,
                   body: bytes = Depends(_body), db: Session = Depends(get_db)) -> dict:
    connection = (db.query(Connection).filter_by(id=connection_id, provider="github", enabled=True).first())
    if connection is None:
        raise HTTPException(404, "Webhook binding is unavailable.")
    _verify(body, credentials_for(connection).get("GITHUB_WEBHOOK_SECRET"),
            request.headers.get("x-hub-signature-256", ""), "sha256")
    data = _payload(body)
    kind = request.headers.get("x-github-event", "")
    if kind == "ping" or kind not in _GITHUB_OBJECTS:
        return {"accepted": True, "ignored": True}
    event_id = _event_id(request.headers.get("x-github-delivery"))
    repo_name = _object(data.get("repository")).get("full_name")
    subject = _object(data.get(_GITHUB_OBJECTS[kind]))
    if not isinstance(repo_name, str) or not (reference := _field(subject.get("id"))):
        raise HTTPException(400, "GitHub event is missing its repository or subject.")
    db.rollback()
    db.execute(text("BEGIN IMMEDIATE"))
    target = _active_target(db).filter(
        Target.connection_id == connection_id, Connection.provider == "github",
        func.lower(Target.external_id) == repo_name.lower(),
    ).first()
    if target is None:
        raise HTTPException(404, "Webhook binding is unavailable.")
    _verify(body, credentials_for(target.connection).get("GITHUB_WEBHOOK_SECRET"),
            request.headers.get("x-hub-signature-256", ""), "sha256")
    # The event header is separate from the signed body. Hash the body as well
    # so a repeated signed payload with a different delivery header is idempotent.
    payload = {
        "action": _field(data.get("action")),
        "state": _field(subject.get("conclusion") or subject.get("state") or subject.get("status")),
        "reference": reference,
        "delivery_fingerprint": hashlib.sha256(body).hexdigest(),
    }
    return _receive(db, background, target, "github", event_id, kind,
                    _event_time(subject.get("updated_at"), subject.get("completed_at"), subject.get("created_at")),
                    payload, ("github.repos", "github.extended") if kind == "release" else ("github.extended",))


@router.post("/apple/{target_id}", status_code=202)
def receive_apple(target_id: int, request: Request, background: BackgroundTasks,
                  body: bytes = Depends(_body), db: Session = Depends(get_db)) -> dict:
    _verify(body, _apple_phrase(_apple_binding(db, target_id)),
            request.headers.get("x-apple-signature", ""), "hmacsha256")
    data = _object(_payload(body).get("data"))
    kind = _field(data.get("type"))
    if kind is None:
        raise HTTPException(400, "App Store Connect event type is missing.")
    if kind not in _APPLE_EVENTS:
        return {"accepted": True, "ignored": True}
    event_id = _event_id(data.get("id"))
    attributes = _object(data.get("attributes"))
    state_field = _APPLE_EVENTS[kind]
    instance = _object(_object(data.get("relationships")).get("instance"))
    ref = _object(instance.get("data")) or instance
    reduced = {"state": _field(attributes.get(state_field)) if state_field else None,
               "reference": _field(ref.get("id"))}
    db.rollback()
    db.execute(text("BEGIN IMMEDIATE"))
    target = _apple_binding(db, target_id)
    _verify(body, _apple_phrase(target), request.headers.get("x-apple-signature", ""), "hmacsha256")
    return _receive(db, background, target, "app_store_connect", event_id, kind,
                    _event_time(attributes.get("timestamp")), reduced,
                    ("apple.versions", "apple.extended") if kind == "appStoreVersionAppVersionStateUpdated"
                    else ("apple.extended",))
