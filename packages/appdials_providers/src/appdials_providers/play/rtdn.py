"""Optional outbound Pub/Sub pull for Google Play purchase notifications."""

from __future__ import annotations

import base64
import json
import re
from datetime import date, timedelta
from urllib.parse import quote

from .._http import PermissionDenied, http_post_json, now_iso
from ..types import CollectContext, RunResult
from .actions import ANDROIDPUBLISHER_SCOPE
from .client import google_token
from .datasets import get_json
from .publisher import publisher_base, timestamp_day

PUBSUB_SCOPE = "https://www.googleapis.com/auth/pubsub"
SUBSCRIPTIONS_CREDENTIAL = "PLAY_RTDN_SUBSCRIPTIONS"
_SUBSCRIPTION_PATH = re.compile(r"^projects/[-a-zA-Z0-9_.]+/subscriptions/[-a-zA-Z0-9_.~+%]+$")


def subscription_path(value: str, package: str) -> str:
    settings = json.loads(value)
    if not isinstance(settings, dict):
        raise ValueError("Configure RTDN as a JSON object mapping Android packages to Pub/Sub subscriptions.")
    mapped = list(settings.values())
    if any(not isinstance(path, str) or not _SUBSCRIPTION_PATH.fullmatch(path) for path in mapped):
        raise ValueError("RTDN subscriptions must use projects/PROJECT/subscriptions/SUBSCRIPTION.")
    if len(set(mapped)) != len(mapped):
        raise ValueError("Use a dedicated RTDN subscription per app.")
    return settings.get(package) or ""


def _event_record(payload: dict, base: str, headers: dict) -> dict:
    day = timestamp_day(payload.get("eventTimeMillis"))
    if not day:
        raise ValueError("RTDN message has no valid event time.")
    for source_field, kind, path, state_field in (
        ("subscriptionNotification", "subscription", "/purchases/subscriptionsv2/tokens/", "subscriptionState"),
        ("oneTimeProductNotification", "one_time_product", "/purchases/productsv2/tokens/", "purchaseStateContext"),
        ("voidedPurchaseNotification", "voided_purchase", "", ""),
        ("testNotification", "test", "", ""),
    ):
        entry = payload.get(source_field)
        if not isinstance(entry, dict):
            continue
        record = {"date": day, "kind": kind, "notification_type": entry.get("notificationType")}
        if kind == "voided_purchase":
            record.update(product_type=entry.get("productType"), refund_type=entry.get("refundType"))
        elif path:
            token = entry.get("purchaseToken")
            if not isinstance(token, str) or not token:
                raise ValueError("RTDN message omitted the purchase token.")
            # Publisher request paths contain tokens. Callers suppress their upstream exception text.
            try:
                current = get_json(base + path + quote(token, safe=""), headers)
            except RuntimeError as exc:
                if not str(exc).startswith(("HTTP 404 ", "HTTP 410 ")):
                    raise
                record["purchase_state"] = "unavailable"
            else:
                state = current.get(state_field)
                record["purchase_state"] = state.get("purchaseState") if isinstance(state, dict) else state
                # A production ledger should not count license-tester transactions.
                record["test_purchase"] = "testPurchase" in current or "testPurchaseContext" in current
        return record
    raise ValueError("Unsupported Play RTDN message.")


def collect_rtdn(ctx: CollectContext) -> RunResult:
    package = ctx.external_id or ctx.require("PLAY_PACKAGE")
    value = ctx.cred.get(SUBSCRIPTIONS_CREDENTIAL)
    subscription = subscription_path(value, package) if value else ""
    observed = now_iso()
    prior = ctx.state.load("rtdn_extended", {}) or {}
    dataset = dict((prior.get("datasets") or {}).get("play_rtdn") or {})
    retained = dict(prior.get("_message_index") or {})

    def save(state: str, detail: str, *, success: bool = False) -> None:
        dataset.update(state=state, detail=detail, observed_at=observed)
        if success:
            dataset["last_success"] = observed
        rows = sorted(retained.values(), key=lambda row: row["date"])
        dataset["records"] = rows[-1000:]
        if rows:
            dataset["latest"] = rows[-1]["date"]
        ctx.state.save("rtdn_extended", {
            "_updated_at": observed, "datasets": {"play_rtdn": dataset}, "_message_index": retained,
        })

    if not subscription:
        save("waiting", "Assign a dedicated Google Play Pub/Sub subscription to this app.")
        return RunResult()

    try:
        headers = {"Authorization": f"Bearer {google_token(ctx, PUBSUB_SCOPE)}"}
        publish_headers = {"Authorization": f"Bearer {google_token(ctx, ANDROIDPUBLISHER_SCOPE)}"}
        url = "https://pubsub.googleapis.com/v1/" + quote(subscription, safe="/")
        pulled = http_post_json(url + ":pull", {"maxMessages": 15}, headers, timeout=40)
    except PermissionDenied:
        save("denied", "Grant the service account permission to pull the configured subscription.")
        return RunResult(partial_error="Play RTDN subscription access was denied.")
    except (RuntimeError, ValueError, OSError):
        save("error", "The Play notification pull could not complete.")
        return RunResult(partial_error="Play RTDN pull did not complete.")

    ack_ids: list[str] = []
    fetched = failed = 0
    for item in pulled.get("receivedMessages") or ():
        message = item.get("message") or {}
        message_id, ack_id = message.get("messageId"), item.get("ackId")
        if not isinstance(message_id, str) or not isinstance(ack_id, str):
            failed += 1
            continue
        try:
            payload = json.loads(base64.b64decode(message.get("data") or "", validate=True))
            if not isinstance(payload, dict) or payload.get("packageName") != package:
                raise ValueError("Play notification package does not match the subscription assignment.")
            publish_time = message.get("publishTime") or ""
            # Namespace by subscription to preserve older observations after remapping an app.
            key = f"{subscription}/{message_id}"
            if key not in retained:
                retained[key] = {
                    **_event_record(payload, publisher_base(package), publish_headers),
                    "published_at": publish_time,
                }
                fetched += 1
            ack_ids.append(ack_id)
        except (ValueError, RuntimeError, TypeError, OSError):
            failed += 1
    cutoff = (date.fromisoformat(observed[:10]) - timedelta(days=90)).isoformat()
    retained = {key: row for key, row in retained.items() if row["date"] >= cutoff}
    # Publish normalized data to durable state first, so ACK can be retried safely.
    detail = "Some notifications are unacknowledged. Check the package mapping and billing permissions."
    save("error" if failed else "ok" if retained else "waiting",
         detail if failed else "Recent purchase events retained for 90 days.", success=not failed)
    if ack_ids:
        try:
            http_post_json(url + ":acknowledge", {"ackIds": ack_ids}, headers, timeout=15)
        except (RuntimeError, ValueError, OSError):
            save("error", "Purchase events were stored, but acknowledgement failed.")
            return RunResult(fetched=fetched, partial_error="Play RTDN acknowledgement did not complete.")
    return RunResult(
        fetched=fetched,
        stats={"unacknowledged": failed},
        partial_error="Some Play notifications could not be verified." if failed else None,
    )
