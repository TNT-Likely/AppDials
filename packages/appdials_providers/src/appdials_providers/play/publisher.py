"""Read-only Publisher API projections for lifecycle, monetization and reviews."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import quote

from .._http import now_iso
from ..types import CollectContext, RunResult
from .actions import ANDROIDPUBLISHER_SCOPE, _format_last_edited
from .client import google_token
from .datasets import get_json, paged_rows, record_dataset
from .parse import _col, _iter_csv_tables, _norm_row, _parse_iso_date

PUBLISHER_API = "https://androidpublisher.googleapis.com/androidpublisher/v3"


def publisher_base(package: str) -> str:
    return f"{PUBLISHER_API}/applications/{quote(package, safe='')}"


def _current_tracks(ctx: CollectContext) -> list[str]:
    current = (ctx.state.load("tracks", {}) or {}).get("tracks") or []
    return list(dict.fromkeys(
        str(row["track"]) for row in current if isinstance(row, dict) and row.get("track")
    )) or ["production", "beta", "alpha", "internal"]


def _release_lifecycle(base: str, headers: dict, tracks: list[str], prior: list[dict],
                       observed: str) -> list[dict]:
    known = {
        (row["track"], row["release_name"], row["version_codes"]): row["lifecycle_state"]
        for row in sorted(prior, key=lambda row: row["observed_at"])
    }
    records = list(prior)
    readable = False
    for track in tracks:
        try:
            result = get_json(f"{base}/tracks/{quote(track, safe='')}/releases", headers)
        except RuntimeError as exc:
            if str(exc).startswith("HTTP 404 "):
                continue
            raise
        readable = True
        for release in result.get("releases") or ():
            release_name = release.get("releaseName") or ""
            versions = ", ".join(sorted(
                str(item["versionCode"]) for item in release.get("activeArtifacts") or ()
                if item.get("versionCode") is not None
            ))
            lifecycle = release.get("releaseLifecycleState") or ""
            key = (track, release_name, versions)
            if lifecycle and known.get(key) != lifecycle:
                records.append({
                    "track": track, "release_name": release_name, "version_codes": versions,
                    "lifecycle_state": lifecycle, "observed_at": observed,
                })
                known[key] = lifecycle
    return records[-500:] if readable else []


def _list(base: str, path: str, name: str, headers: dict) -> list[dict]:
    return paged_rows(
        lambda token: get_json(base + path, headers, {
            "pageSize": 100, **({"pageToken": token} if token else {}),
        }),
        name,
    )


def _price(row: dict) -> dict:
    price = row.get("price") or {}
    if not price.get("currencyCode"):
        return {}
    amount = Decimal(int(price.get("units") or 0)) + Decimal(int(price.get("nanos") or 0)).scaleb(-9)
    return {"currency": price["currencyCode"], "amount": format(amount.normalize(), "f")}


def _catalog(base: str, headers: dict, *, subscriptions: bool) -> list[dict]:
    field = "subscriptions" if subscriptions else "oneTimeProducts"
    plan_key = "basePlans" if subscriptions else "purchaseOptions"
    plan_id = "basePlanId" if subscriptions else "purchaseOptionId"
    regions_key = "regionalConfigs" if subscriptions else "regionalPricingAndAvailabilityConfigs"
    records = []
    for product in _list(base, f"/{field}", field, headers):
        for plan in product.get(plan_key) or [{}]:
            common = {"product_id": product.get("productId"), "plan_id": plan.get(plan_id), "state": plan.get("state")}
            for region in plan.get(regions_key) or [{}]:
                available = region.get("newSubscriberAvailability") if subscriptions else region.get("availability")
                records.append({**common, "region": region.get("regionCode"), "availability": available, **_price(region)})
    return records


def _offers(base: str, headers: dict, *, subscriptions: bool) -> list[dict]:
    path = "/subscriptions/-/basePlans/-/offers" if subscriptions else "/oneTimeProducts/-/purchaseOptions/-/offers"
    field = "subscriptionOffers" if subscriptions else "oneTimeProductOffers"
    records = []
    for offer in _list(base, path, field, headers):
        common = {
            "product_id": offer.get("productId"), "state": offer.get("state"),
            "plan_id": offer.get("basePlanId" if subscriptions else "purchaseOptionId"),
            "offer_id": offer.get("offerId"),
        }
        regions = offer.get("regionalConfigs") or offer.get("regionalPricingAndAvailabilityConfigs") or [{}]
        for region in regions:
            available = region.get("newSubscriberAvailability") if subscriptions else region.get("availability")
            records.append({**common, "region": region.get("regionCode"), "availability": available})
        if subscriptions:
            for stage_no, phase in enumerate(offer.get("phases") or (), start=1):
                for region in phase.get("regionalConfigs") or ():
                    records.append({
                        **common, "region": region.get("regionCode"), "phase": stage_no,
                        "duration": phase.get("duration"), "recurrences": phase.get("recurrenceCount"),
                        "free": "free" in region, **_price(region),
                    })
    return records


def timestamp_day(value) -> str | None:
    try:
        return datetime.fromtimestamp(int(value) / 1000, timezone.utc).date().isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _voided(base: str, headers: dict) -> list[dict]:
    start = datetime.now(timezone.utc) - timedelta(days=29)
    purchases = paged_rows(
        lambda token: get_json(base + "/purchases/voidedpurchases", headers, {
            "startTime": round(start.timestamp() * 1000), "maxResults": 200,
            "type": 1, "includeQuantityBasedPartialRefund": "true",
            **({"token": token} if token else {}),
        }),
        "voidedPurchases",
        next_page=lambda body: (body.get("tokenPagination") or {}).get("nextPageToken", ""),
    )
    totals: dict[tuple[str, str, str], list[int]] = defaultdict(lambda: [0, 0])
    for purchase in purchases:
        day = timestamp_day(purchase.get("voidedTimeMillis"))
        if not day:
            continue
        key = (day, str(purchase.get("voidedReason", "")), str(purchase.get("voidedSource", "")))
        totals[key][0] += 1
        totals[key][1] += int(purchase.get("voidedQuantity") or 0)
    return [
        {"date": day, "reason": reason, "source": source, "count": total, "partial_quantity": quantity}
        for (day, reason, source), (total, quantity) in sorted(totals.items())
    ]


def _order_sample(ctx: CollectContext, package: str, base: str, headers: dict) -> list[dict]:
    """Check a bounded sample of recent orders whose IDs came from sales reports."""
    cutoff = (date.fromisoformat(now_iso()[:10]) - timedelta(days=35)).isoformat()
    keys = sorted(key for key in ctx.raw.list("sales/") if key.endswith(".zip"))[-2:]
    dates: dict[str, str] = {}
    for _, rows in _iter_csv_tables([(key, ctx.raw.read(key)) for key in keys]):
        for row in rows:
            norm = _norm_row(row)
            row_package = _col(norm, "Package ID", "Package Name") or _col(norm, "Product ID")
            order_id = _col(norm, "Order Number", "Order ID")
            day = _parse_iso_date(_col(norm, "Order Charged Date", "Date"))
            if row_package == package and order_id and day and day >= cutoff:
                dates[order_id] = max(day, dates.get(order_id, ""))
    order_ids = sorted(dates, key=lambda order: (dates[order], order), reverse=True)[:50]
    if not order_ids:
        return []
    result = get_json(base + "/orders:batchGet", headers, {
        "orderIds": order_ids, "fields": "orders(createTime,salesChannel,state,total,tax,developerRevenueInBuyerCurrency)",
    })
    totals: dict[tuple[str, str, str, str], dict] = {}
    for order in result.get("orders") or ():
        day = _parse_iso_date(str(order.get("createTime") or "")[:10])
        charged = _price({"price": order.get("total")})
        if not day:
            continue
        currency = charged.get("currency") or ""
        key = (day, currency, order.get("state") or "", order.get("salesChannel") or "")
        values = totals.setdefault(key, {"count": 0, "charged": None, "tax": None, "developer_revenue": None})
        values["count"] += 1
        for field, price in (
            ("charged", charged), ("tax", _price({"price": order.get("tax")})),
            ("developer_revenue", _price({"price": order.get("developerRevenueInBuyerCurrency")})),
        ):
            if currency and price.get("currency") == currency:
                values[field] = (values[field] or Decimal(0)) + Decimal(price["amount"])
    return [
        {"date": day, "currency": currency, "order_state": state, "sales_channel": channel,
         "count": values["count"],
         **{key: format(values[key], "f") if values[key] is not None else None
            for key in ("charged", "tax", "developer_revenue")}}
        for (day, currency, state, channel), values in sorted(totals.items())
    ]


def collect_publisher(ctx: CollectContext) -> RunResult:
    package = ctx.external_id or ctx.require("PLAY_PACKAGE")
    base = publisher_base(package)
    token = google_token(ctx, ANDROIDPUBLISHER_SCOPE)
    headers = {"Authorization": f"Bearer {token}"}
    observed = now_iso()
    prior = ctx.state.load("extended", {}) or {}
    datasets = dict(prior.get("datasets") or {})
    readers = {
        "play_release_lifecycle": (
            lambda: _release_lifecycle(
                base, headers, _current_tracks(ctx),
                (datasets.get("play_release_lifecycle") or {}).get("records") or [],
                observed,
            ), "Lifecycle transitions observed through Play's read-only API.",
        ),
        "play_subscription_catalog": (
            lambda: _catalog(base, headers, subscriptions=True), "Regional prices and availability by base plan.",
        ),
        "play_subscription_offers": (
            lambda: _offers(base, headers, subscriptions=True), "Regional availability and reported trial prices.",
        ),
        "play_one_time_products": (
            lambda: _catalog(base, headers, subscriptions=False), "Regional prices by purchase option.",
        ),
        "play_one_time_offers": (
            lambda: _offers(base, headers, subscriptions=False), "Offer and purchase-option metadata.",
        ),
        "play_voided_purchases": (
            lambda: _voided(base, headers), "Rolling 29-day voided purchases by reason and source.",
        ),
        "play_order_sample": (
            lambda: _order_sample(ctx, package, base, headers),
            "Aggregated details for up to 50 recent orders found in local sales reports.",
        ),
    }
    fetched = 0
    for dataset, (read, detail) in readers.items():
        fetched += len(record_dataset(
            datasets, dataset, read, observed, detail=detail, retain_empty=dataset == "play_release_lifecycle",
        ) or [])
    failed = sum(value["state"] in {"denied", "error"} for value in datasets.values())
    ctx.state.save("extended", {"_updated_at": observed, "datasets": datasets})
    return RunResult(
        fetched=fetched, stats={"datasets": len(readers), "partial_datasets": failed},
        partial_error=f"{failed} Play Publisher data lines could not be refreshed." if failed else None,
    )


def recent_reviews(ctx: CollectContext, package: str) -> dict[str, dict]:
    token = google_token(ctx, ANDROIDPUBLISHER_SCOPE)
    headers = {"Authorization": f"Bearer {token}"}
    reviews = paged_rows(
        lambda page: get_json(publisher_base(package) + "/reviews", headers, {
            "maxResults": 100, **({"token": page} if page else {}),
        }),
        "reviews",
        next_page=lambda body: (body.get("tokenPagination") or {}).get("nextPageToken", ""),
    )
    records = {}
    for review in reviews:
        user = [item["userComment"] for item in review.get("comments") or () if item.get("userComment")]
        dev = [item["developerComment"] for item in review.get("comments") or () if item.get("developerComment")]
        if not review.get("reviewId") or not user:
            continue
        message = max(user, key=lambda row: _format_last_edited(row.get("lastModified")) or "")
        timestamp = _format_last_edited(message.get("lastModified"))
        first = min((_format_last_edited(row.get("lastModified")) or "" for row in user), default="")
        reply = max(dev, key=lambda row: _format_last_edited(row.get("lastModified")) or "", default={})
        review_id = str(review["reviewId"])
        records[review_id] = {
            "id": review_id, "api_id": review_id,
            "submitted": first or timestamp, "updated": timestamp,
            "rating": message.get("starRating"), "app_version": message.get("appVersionName") or "",
            "version_code": str(message.get("appVersionCode") or ""), "device": message.get("device") or "",
            "text": message.get("originalText") or message.get("text") or "",
            "reviewer_language": message.get("reviewerLanguage"),
            "reply_text": reply.get("text") or "",
            "reply_updated": _format_last_edited(reply.get("lastModified")),
            "responded": bool(reply.get("text")),
        }
    return records
