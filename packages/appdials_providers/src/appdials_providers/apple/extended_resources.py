"""Read app-scoped App Store Connect data with explicit field projections."""

from __future__ import annotations

import json
from collections import Counter
from urllib.parse import quote, urlencode

from .._http import http_get, today_utc
from ..types import CollectContext
from .analytics_extended import business_day
from .client import API, asc_headers, paged


def segment(value: object) -> str:
    return quote(str(value), safe="")


def app_url(ctx: CollectContext, relationship: str = "") -> str:
    return f"{API}/apps/{segment(ctx.external_id)}{relationship}"


def request_json(ctx: CollectContext, url: str, accept: str = "application/json") -> dict:
    body = json.loads(http_get(url, {**asc_headers(ctx), "Accept": accept}))
    if not isinstance(body, dict):
        raise ValueError("Invalid App Store Connect object")
    return body


def fields(value: dict, names: dict[str, str]) -> dict:
    return {dest: val for source, dest in names.items()
            if (val := value.get(source)) is not None and isinstance(val, (str, int, float, bool))}


def relationship(row: dict, key: str):
    return ((row.get("relationships") or {}).get(key) or {}).get("data")


def relation_id(row: dict, name: str) -> str | None:
    linked = relationship(row, name)
    return linked.get("id") if isinstance(linked, dict) else None


def app_metadata(ctx: CollectContext) -> list[dict]:
    payload = request_json(ctx, app_url(ctx) + "?fields[apps]=name,bundleId,sku,primaryLocale")
    app = payload["data"]
    return [{"app_id": app["id"], **fields(app.get("attributes") or {}, {
        "name": "name", "bundleId": "bundle_id", "sku": "sku", "primaryLocale": "primary_locale",
    })}]


def testflight_builds(ctx: CollectContext) -> list[dict]:
    included: dict[tuple[str, str], dict] = {}
    query = urlencode({
        "filter[app]": ctx.external_id,
        "include": "preReleaseVersion,betaGroups,buildBetaDetail,betaAppReviewSubmission,appStoreVersion",
        "fields[builds]": (
            "version,uploadedDate,expirationDate,expired,processingState,minOsVersion,preReleaseVersion,"
            "betaGroups,buildBetaDetail,betaAppReviewSubmission,appStoreVersion"
        ),
        "fields[betaGroups]": "name",
        "fields[appStoreVersions]": "versionString",
        "sort": "-uploadedDate",
    })
    builds = paged(ctx, f"{API}/builds?{query}", limit=50, included=included, max_items=200)
    records = []
    for build in builds:
        attrs = build.get("attributes") or {}
        prerelease = included.get(("preReleaseVersions", relation_id(build, "preReleaseVersion")), {})
        detail = included.get(("buildBetaDetails", relation_id(build, "buildBetaDetail")), {})
        beta_review = included.get(("betaAppReviewSubmissions", relation_id(build, "betaAppReviewSubmission")), {})
        store_version = included.get(("appStoreVersions", relation_id(build, "appStoreVersion")), {})
        groups = relationship(build, "betaGroups") or []
        group_names = [included.get(("betaGroups", group.get("id")), {}).get("name") for group in groups]
        records.append({
            "build_id": build["id"], "date": business_day(attrs.get("uploadedDate")),
            "groups": ", ".join(name for name in group_names if name),
            **fields(attrs, {"version": "build", "processingState": "processing_state",
                             "uploadedDate": "uploaded_at", "expirationDate": "expires_at",
                             "expired": "expired", "minOsVersion": "min_os"}),
            **fields(prerelease, {"version": "version", "platform": "platform"}),
            **fields(detail, {"internalBuildState": "internal_state", "externalBuildState": "external_state"}),
            **fields(beta_review, {"betaReviewState": "beta_review_state", "submittedDate": "beta_review_at"}),
            **fields(store_version, {"versionString": "store_version"}),
        })
    return records


def testflight_groups(ctx: CollectContext) -> list[dict]:
    fields_by_key = {"name": "group", "isInternalGroup": "internal",
                     "hasAccessToAllBuilds": "all_builds", "feedbackEnabled": "feedback_enabled"}
    query = urlencode({"fields[betaGroups]": ",".join(fields_by_key)})
    return [fields(row.get("attributes") or {}, fields_by_key)
            for row in paged(ctx, app_url(ctx, f"/betaGroups?{query}"))]


def testflight_feedback(ctx: CollectContext, kind: str) -> list[dict]:
    collection = f"betaFeedback{kind.title()}Submissions"
    query = urlencode({
        f"fields[{collection}]": "createdDate,deviceModel,osVersion,appPlatform,build",
        "fields[builds]": "version",
        "include": "build",
        "sort": "-createdDate",
    })
    items = paged(ctx, app_url(ctx, f"/{collection}?{query}"), limit=100, max_items=1000)
    counts = Counter()
    for item in items:
        attrs = item.get("attributes") or {}
        if day := business_day(attrs.get("createdDate")):
            keys = (day, relation_id(item, "build"), attrs.get("deviceModel"),
                    attrs.get("osVersion"), attrs.get("appPlatform"))
            counts[keys] += 1
    return [
        {"date": day, "kind": kind, "build_id": build, "device": device, "os_version": os_version,
         "platform": platform, "count": count}
        for (day, build, device, os_version, platform), count in counts.items()
    ]


def review_submissions(ctx: CollectContext) -> list[dict]:
    included: dict[tuple[str, str], dict] = {}
    query = urlencode({
        "include": "appStoreVersionForReview",
        "fields[appStoreVersions]": "versionString,platform",
        "fields[reviewSubmissions]": "state,platform,submittedDate,appStoreVersionForReview",
    })
    records = []
    for row in paged(ctx, app_url(ctx, f"/reviewSubmissions?{query}"), included=included):
        attrs = row.get("attributes") or {}
        version_id = relation_id(row, "appStoreVersionForReview")
        version = included.get(("appStoreVersions", version_id), {})
        records.append({
            "submission_id": row["id"], "version_id": version_id,
            "date": business_day(attrs.get("submittedDate")),
            **fields(attrs, {"platform": "platform", "state": "status", "submittedDate": "submitted_at"}),
            **fields(version, {"versionString": "version"}),
        })
    return records


def performance_overview(ctx: CollectContext) -> list[dict]:
    payload = request_json(ctx, app_url(ctx, "/performanceOverviews"),
                           "application/vnd.apple.xcode-overview+json")
    if "insights" not in payload and "categories" not in payload and "version" not in payload:
        raise ValueError("Invalid App Store Connect performance overview")
    rows = []
    for direction in ("regressions", "trendingUp"):
        for insight in (payload.get("insights") or {}).get(direction) or []:
            base = {
                "direction": direction,
                "version": insight.get("latestVersion") or payload.get("version"),
                **fields(insight, {"metricCategory": "category", "metric": "metric",
                                    "highImpact": "high_impact", "maxLatestVersionValue": "max_latest_value"}),
            }
            for population in insight.get("populations") or [{}]:
                rows.append({**base, **fields(population, {
                    "device": "device", "deltaPercentage": "change_percent",
                    "latestVersionValue": "value", "referenceAverageValue": "reference_average",
                    "percentile": "percentile",
                })})
    for category in payload.get("categories") or []:
        for section in category.get("sections") or []:
            base = {
                "direction": "measurement",
                "category": category.get("displayName"),
                **fields(section, {"displayName": "metric", "identifier": "metric_id", "unit": "unit"}),
            }
            for dataset in section.get("datasets") or []:
                population = fields(dataset.get("filterCriteria") or {}, {
                    "device": "device", "deviceMarketingName": "device_name", "percentile": "percentile",
                })
                for point in dataset.get("points") or []:
                    if point.get("value") is not None:
                        rows.append({**base, **population, **fields(point, {
                            "version": "version", "value": "value", "errorMargin": "error_margin",
                        })})
    for kind in ("topHangPoint", "topLaunchPoint", "topDiskWritePoint"):
        for signature in (payload.get("signatures") or {}).get(kind) or []:
            rows.append({
                "direction": kind, "version": payload.get("version"),
                **fields(signature, {"signatureId": "signature_id", "count": "count",
                                      "weight": "weight", "trendInfo": "trend"}),
            })
    return rows


def in_app_purchases(ctx: CollectContext) -> list[dict]:
    includes = "iapPriceSchedule,inAppPurchaseAvailability"
    rows = paged(ctx, app_url(ctx, f"/inAppPurchasesV2?include={includes}"))
    return [
        {"type": "in_app_purchase", "resource_id": row["id"],
         "price_schedule_id": relation_id(row, "iapPriceSchedule"),
         "availability_id": relation_id(row, "inAppPurchaseAvailability"),
         **fields(row.get("attributes") or {}, {
            "referenceName": "product", "name": "product", "productId": "product_id", "state": "status",
            "inAppPurchaseType": "purchase_type", "familySharable": "family_sharable",
        })}
        for row in rows
    ]


def subscriptions(ctx: CollectContext) -> list[dict]:
    records = []
    for group in paged(ctx, app_url(ctx, "/subscriptionGroups")):
        group_id = segment(group["id"])
        rows = paged(ctx, f"{API}/subscriptionGroups/{group_id}/subscriptions")
        records.extend(
            {"type": "subscription", "resource_id": row["id"],
             "group": (group.get("attributes") or {}).get("referenceName"),
             **fields(row.get("attributes") or {}, {
                 "name": "product", "productId": "product_id", "state": "status",
                 "subscriptionPeriod": "duration", "familySharable": "family_sharable",
             })}
            for row in rows
        )
    return records


def subscription_prices(ctx: CollectContext, products: list[dict]) -> list[dict]:
    query = urlencode({"include": "subscriptionPricePoint,territory", "fields[territories]": "currency"})
    rows = []
    for product in products:
        included: dict[tuple[str, str], dict] = {}
        resource_id = segment(product["resource_id"])
        prices = paged(ctx, f"{API}/subscriptions/{resource_id}/prices?{query}", included=included)
        for price in prices:
            territory = relation_id(price, "territory")
            point_id = relation_id(price, "subscriptionPricePoint")
            point = included.get(("subscriptionPricePoints", point_id), {})
            rows.append({
                "product_id": product.get("product_id"), "product": product.get("product"),
                "territory": territory, "currency": included.get(("territories", territory), {}).get("currency"),
                **fields(point, {"customerPrice": "customer_price", "proceeds": "proceeds"}),
                **fields(price.get("attributes") or {}, {
                    "startDate": "start_date", "preserved": "preserved_price", "planType": "billing_plan",
                }),
            })
    return rows


def subscription_offers(ctx: CollectContext, products: list[dict]) -> list[dict]:
    rows = []
    for product in products:
        resource_id = segment(product["resource_id"])
        for kind in ("introductoryOffers", "promotionalOffers", "winBackOffers", "offerCodes"):
            for offer in paged(ctx, f"{API}/subscriptions/{resource_id}/{kind}"):
                rows.append({
                    "product_id": product.get("product_id"), "product": product.get("product"),
                    "offer_type": kind, "offer_id": offer["id"], "territory": relation_id(offer, "territory"),
                    **fields(offer.get("attributes") or {}, {
                        "name": "offer", "offerCode": "offer_code", "duration": "duration",
                        "startDate": "start_date", "endDate": "end_date", "offerMode": "mode",
                        "numberOfPeriods": "period_count", "active": "active",
                    }),
                })
    return rows


def purchase_prices(ctx: CollectContext, products: list[dict]) -> list[dict]:
    query = urlencode({"include": "inAppPurchasePricePoint,territory", "fields[territories]": "currency"})
    records = []
    for product in products:
        schedule = product.get("price_schedule_id")
        if not schedule:
            continue
        for kind in ("manualPrices", "automaticPrices"):
            included: dict[tuple[str, str], dict] = {}
            prices = paged(ctx, f"{API}/inAppPurchasePriceSchedules/{segment(schedule)}/{kind}?{query}",
                           included=included)
            for price in prices:
                territory = relation_id(price, "territory")
                point = included.get(("inAppPurchasePricePoints", relation_id(price, "inAppPurchasePricePoint")), {})
                records.append({
                    "product_id": product.get("product_id"), "product": product.get("product"),
                    "territory": territory, "currency": included.get(("territories", territory), {}).get("currency"),
                    "manual": kind == "manualPrices",
                    **fields(point, {"customerPrice": "customer_price", "proceeds": "proceeds"}),
                    **fields(price.get("attributes") or {}, {"startDate": "start_date", "endDate": "end_date"}),
                })
    return records


def product_availability(ctx: CollectContext, products: list[dict]) -> list[dict]:
    records = []
    for product in products:
        if product["type"] == "subscription":
            resource = segment(product["resource_id"])
            definition = request_json(ctx, f"{API}/subscriptions/{resource}/subscriptionAvailability").get("data")
            resource = definition.get("id") if definition else None
            collection = "subscriptionAvailabilities"
        else:
            resource = product.get("availability_id")
            collection = "inAppPurchaseAvailabilities"
        if not resource:
            continue
        query = "fields[territories]=currency"
        territories = paged(ctx, f"{API}/{collection}/{segment(resource)}/availableTerritories?{query}")
        records.extend({
            "product_id": product.get("product_id"), "product": product.get("product"),
            "territory": territory["id"], "type": product["type"],
            **fields(territory.get("attributes") or {}, {"currency": "currency"}),
        } for territory in territories)
    return records


def app_availability(ctx: CollectContext) -> list[dict]:
    source = request_json(ctx, app_url(ctx, "/relationships/appAvailabilityV2"))["data"]
    if not source:
        return []
    resource_id = segment(source["id"])
    rows = paged(ctx, f"{API.replace('/v1', '/v2')}/appAvailabilities/{resource_id}/territoryAvailabilities?include=territory")
    return [
        {"territory": relation_id(row, "territory"), "observed": today_utc().isoformat(),
         **fields(row.get("attributes") or {}, {
             "available": "available", "releaseDate": "release_date",
             "preOrderEnabled": "preorder_enabled", "preOrderPublishDate": "preorder_published_at",
         })}
        for row in rows
    ]
