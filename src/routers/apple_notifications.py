"""Opt-in App Store Server Notifications V2 and authorized history lookups."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from appstoreserverlibrary.api_client import APIException, AppStoreServerAPIClient, GetTransactionHistoryVersion
from appstoreserverlibrary.models.Environment import Environment
from appstoreserverlibrary.models.NotificationHistoryRequest import NotificationHistoryRequest
from appstoreserverlibrary.models.TransactionHistoryRequest import TransactionHistoryRequest
from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier, VerificationException
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..config import get_settings
from ..database import get_db
from ..deps import get_current_admin, require_live_instance
from ..models import Connection, PlatformEvent, Series, Target
from ..services.credentials import credentials_for
from .boards import _resolve_app

router = APIRouter(tags=["App Store Server"])
StoreEnvironment = Literal["production", "sandbox"]
SIGNATURE_MAX_BYTES = 100_000


def _environment(value: StoreEnvironment) -> Environment:
    return Environment.PRODUCTION if value == "production" else Environment.SANDBOX


def _verifier(db: Session, target: Target, environment: StoreEnvironment) -> tuple[SignedDataVerifier, str]:
    settings = get_settings()
    cert_dir = settings.apple_root_cert_dir or settings.data_dir / "apple-root-certificates"
    if not cert_dir.is_dir():
        raise HTTPException(404, "App Store Server Notifications are not configured.")
    state_key = f"apple:{target.connection.key}:{target.external_id}:extended"
    stored = db.query(Series.payload).filter_by(key=state_key, app_id=target.app_id).scalar()
    data = (json.loads(stored) if stored else {}).get("datasets", {}).get("apple_app_metadata", {}).get("records") or []
    bundle_id = data[0].get("bundle_id") if data else None
    if not bundle_id or not target.external_id.isdigit():
        raise HTTPException(409, "Sync App Store app metadata before enabling server notifications.")
    try:
        roots = [path.read_bytes() for path in sorted(cert_dir.glob("*.cer")) if path.is_file()]
        if not roots:
            raise ValueError("No trusted certificates")
        verifier = SignedDataVerifier(roots, True, _environment(environment), bundle_id, int(target.external_id))
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "Apple trust certificates are unavailable.") from exc
    return verifier, bundle_id


def _client(target: Target, bundle_id: str, environment: StoreEnvironment) -> AppStoreServerAPIClient:
    cred = credentials_for(target.connection)
    key_id = cred.get("ASC_SERVER_KEY_ID")
    key = cred.get("ASC_SERVER_P8")
    issuer = cred.get("ASC_SERVER_ISSUER_ID") or cred.get("ASC_ISSUER_ID")
    if not key_id or not key or not issuer:
        raise HTTPException(409, "Configure the App Store Server API issuer and In-App Purchase key.")
    try:
        return AppStoreServerAPIClient(key.encode(), key_id, issuer, bundle_id, _environment(environment))
    except (ValueError, TypeError) as exc:
        raise HTTPException(409, "The App Store Server API key is invalid.") from exc


def _timestamp(millis: int | None) -> datetime | None:
    if millis is None:
        return None
    try:
        return datetime.fromtimestamp(millis / 1000, timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def _transaction_fields(transaction) -> dict:
    def iso(value: int | None) -> str | None:
        instant = _timestamp(value)
        return instant.isoformat() if instant else None

    return {
        "product_id": transaction.productId, "product_type": transaction.rawType,
        "purchased_at": iso(transaction.purchaseDate), "expires_at": iso(transaction.expiresDate),
        "revoked_at": iso(transaction.revocationDate), "storefront": transaction.storefront,
        "currency": transaction.currency, "price_milliunits": transaction.price,
    }


def _notification(verifier: SignedDataVerifier, value: str, target_id: int, environment: StoreEnvironment):
    message = verifier.verify_and_decode_notification(value)
    signed = _timestamp(message.signedDate)
    if signed is None or not message.notificationUUID or not message.rawNotificationType:
        raise ValueError("Missing verified notification metadata")
    fields = {"environment": environment, "subtype": message.rawSubtype}
    if message.data and message.data.signedTransactionInfo:
        transaction = verifier.verify_and_decode_signed_transaction(message.data.signedTransactionInfo)
        fields.update(_transaction_fields(transaction))
    return {
        "source": "app_store_server", "target_id": target_id,
        "event_id": str(UUID(message.notificationUUID)), "kind": message.rawNotificationType,
        "occurred_at": signed, "payload": json.dumps(fields, ensure_ascii=False),
    }


def _save(db: Session, rows: list[dict]) -> int:
    if not rows:
        return 0
    statement = insert(PlatformEvent).values(rows).on_conflict_do_nothing(
        index_elements=["source", "target_id", "event_id"],
    )
    saved = db.execute(statement).rowcount
    db.commit()
    return saved


@router.post("/api/events/app-store-server/{target_id}/{environment}", status_code=202,
             dependencies=[Depends(require_live_instance)])
async def receive_notification(target_id: int, environment: StoreEnvironment, request: Request,
                               db: Session = Depends(get_db)):
    target = db.get(Target, target_id)
    if (not target or target.connection.provider != "apple" or not target.enabled
            or not target.connection.enabled or not target.app.enabled):
        raise HTTPException(404, "App Store target not found.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > SIGNATURE_MAX_BYTES:
            raise HTTPException(413, "Notification too large.")
        body.extend(chunk)
    try:
        parsed = json.loads(body)
        signed = parsed.get("signedPayload") if isinstance(parsed, dict) else None
        if not isinstance(signed, str) or not signed:
            raise ValueError("Invalid signedPayload")
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(400, "Invalid App Store notification.") from exc
    verifier, _ = _verifier(db, target, environment)
    try:
        row = await run_in_threadpool(_notification, verifier, signed, target_id, environment)
    except (VerificationException, ValueError) as exc:
        raise HTTPException(400, "App Store notification verification failed.") from exc
    return {"accepted": bool(_save(db, [row]))}


def _linked_target(db: Session, app: str) -> Target:
    selected = _resolve_app(db, app)
    target = (db.query(Target).join(Connection)
              .filter(Target.app_id == selected.id, Connection.provider == "apple",
                      Target.enabled.is_(True), Connection.enabled.is_(True))
              .order_by(Target.id).first())
    if target is None:
        raise HTTPException(404, "No active App Store connection.")
    return target


class Replay(BaseModel):
    app: str = Field(min_length=1, max_length=200)
    environment: StoreEnvironment = "production"
    start: datetime
    end: datetime
    cursor: str | None = Field(default=None, max_length=4096)


@router.post("/api/data/app-store-server/replay", dependencies=[Depends(get_current_admin), Depends(require_live_instance)])
def replay_notifications(body: Replay, db: Session = Depends(get_db)):
    if body.start.tzinfo is None or body.end.tzinfo is None or body.start >= body.end:
        raise HTTPException(422, "Provide a valid notification time range with a time zone.")
    max_days = 30 if body.environment == "sandbox" else 180
    now = datetime.now(timezone.utc)
    if body.start < now - timedelta(days=max_days) or body.end > now:
        raise HTTPException(422, "The time range is outside Apple's available notification history.")
    target = _linked_target(db, body.app)
    verifier, bundle_id = _verifier(db, target, body.environment)
    client = _client(target, bundle_id, body.environment)
    try:
        page = client.get_notification_history(body.cursor, NotificationHistoryRequest(
            startDate=int(body.start.timestamp() * 1000), endDate=int(body.end.timestamp() * 1000),
        ))
        rows = [_notification(verifier, item.signedPayload, target.id, body.environment)
                for item in page.notificationHistory or [] if item.signedPayload]
    except (APIException, OSError, VerificationException, ValueError) as exc:
        raise HTTPException(502, "Could not read verified notification history from Apple.") from exc
    return {"received": len(rows), "saved": _save(db, rows),
            "cursor": page.paginationToken if page.hasMore else None}


class Lookup(BaseModel):
    app: str = Field(min_length=1, max_length=200)
    environment: StoreEnvironment = "production"
    transaction_id: str = Field(pattern=r"^[A-Za-z0-9._-]{1,120}$")
    cursor: str | None = Field(default=None, max_length=4096)


@router.post("/api/data/app-store-server/transactions",
             dependencies=[Depends(get_current_admin), Depends(require_live_instance)])
def lookup_transaction(body: Lookup, db: Session = Depends(get_db)):
    target = _linked_target(db, body.app)
    verifier, bundle_id = _verifier(db, target, body.environment)
    client = _client(target, bundle_id, body.environment)
    try:
        page = client.get_transaction_history(
            body.transaction_id, body.cursor, TransactionHistoryRequest(), GetTransactionHistoryVersion.V2,
        )
        rows = [_transaction_fields(verifier.verify_and_decode_signed_transaction(value))
                for value in page.signedTransactions or []]
    except (APIException, OSError, VerificationException, ValueError) as exc:
        raise HTTPException(502, "Could not read verified transaction history from Apple.") from exc
    return {"records": rows, "cursor": page.revision if page.hasMore else None}
