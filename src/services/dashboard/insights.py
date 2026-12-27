"""总览和复盘。窗口按自然日对齐，缺报保留为 None。"""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

from appdials_providers import COLLECTORS

LAGS = {(spec.provider, line.key): line.expected_lag_days
        for spec in COLLECTORS.values() for line in spec.produces}


def days_since(start: date, size: int = 7) -> list[str]:
    return [(start + timedelta(days=i)).isoformat() for i in range(size)]


def week(rows: list, field: str, today: date, *, average=False) -> dict | None:
    values = {r["date"]: r[field] for r in rows if r.get(field) is not None}
    if not values:
        return None
    dates = days_since(date.fromisoformat(max(values)) - timedelta(days=13), 14)

    def total(days):
        if all(day in values for day in days):
            value = sum(values[day] for day in days)
            return round(value / 7, 2) if average else value

    current, previous = total(dates[7:]), total(dates[:7])
    change_day = None
    if current is not None and previous is not None:
        for reference, day in zip(dates[:7], dates[7:]):
            base = values[reference]
            if base and abs(values[day] - base) >= 0.3 * base:
                change_day = day
                break
    return {"change_day": change_day, "start": dates[7], "end": dates[-1], "current": current, "previous": previous,
            "coverage": sum(d in values for d in dates[7:]),
            "yesterday": values.get((today - timedelta(days=1)).isoformat()),
            "delta": (round((current / previous - 1) * 100, 1)
                      if previous and current is not None else None)}


def review_items(apple: dict, play: dict) -> list[dict]:
    out = []
    for source, data in (("ios", apple), ("play", play)):
        for key, r in (data.get("reviews") or {}).items():
            day = (r.get("created") or r.get("submitted") or "")[:10]
            if day and 0 < (r.get("rating") or 0) <= 2:
                out.append({"source": source, "id": key, "date": day, "rating": r["rating"],
                            "title": r.get("title"), "text": r.get("body") or r.get("text"),
                            "version": r.get("app_version"), "code": r.get("version_code"),
                            "device": r.get("device")})
    return sorted(out, key=lambda r: r["date"], reverse=True)


def summary(daily, analytics, play, reviews, freshness, today, stars, ratings, rating_days):
    active = [{"date": r["date"], "active": sum(v for k, v in r.items()
                                               if k != "date" and isinstance(v, (int, float)))}
              for r in analytics.get("active_aging") or []]
    ratings_series = play.get("ratings_daily") or []
    return {
        "downloads": week(daily, "value", today),
        "active": week(active, "active", today, average=True),
        "installs": week(play.get("installs_daily") or [], "installs", today),
        "play_active": week(play.get("installs_daily") or [], "active_devices", today, average=True),
        "crashes": week(play.get("crashes_daily") or [], "crashes", today),
        "ios_rating": ratings.get("weighted_avg"),
        "ios_rating_week": week(rating_days, "rating", today, average=True),
        "play_rating_week": week(ratings_series, "total_avg", today, average=True),
        "play_rating": ratings_series[-1].get("total_avg") if ratings_series else None,
        "stars": stars,
        "late": [r["metric"] for r in freshness if r["late"]],
        "low": [r for r in reviews if r["date"] >= (today - timedelta(days=6)).isoformat()][:10],
    }


# States that are known to precede a public release. Deprecated and future states
# outside this list remain visible as observations with an estimated date.
_UNRELEASED = {
    "PREPARE_FOR_SUBMISSION", "READY_FOR_REVIEW", "WAITING_FOR_REVIEW",
    "IN_REVIEW", "DEVELOPER_REJECTED", "REJECTED", "METADATA_REJECTED",
    "INVALID_BINARY", "WAITING_FOR_EXPORT_COMPLIANCE", "PENDING_DEVELOPER_RELEASE",
    "PENDING_APPLE_RELEASE", "ACCEPTED", "PROCESSING_FOR_APP_STORE",
    "PROCESSING_FOR_DISTRIBUTION", "PREORDER_READY_FOR_SALE",
    "READY_TO_SUBMIT",
}


def is_release_candidate(state):
    return state not in _UNRELEASED


def release_catalog(releases, play):
    """Return observed release candidates and the daily version mix from Play."""
    devices = play.get("version_devices") or {
        r["date"]: {**r["series"], "other": r.get("other", 0)}
        for r in play.get("version_adoption_daily") or []
    }
    first_seen = {}
    for day in sorted(devices):
        for code, count in devices[day].items():
            if isinstance(count, (int, float)) and count > 0 and str(code).isdigit():
                first_seen.setdefault(str(code), day)
    ios = [row for row in releases if is_release_candidate(row.get("state"))]
    return {
        "ios": ios,
        "play": [{"date": day, "version": code} for code, day in first_seen.items()],
    }, devices


class ReleaseSeries:
    """Daily observations for one platform, indexed once per comparison."""

    def __init__(self, source, daily, analytics, play, devices, reviews, crash_rates=None):
        self.ios = source == "ios"
        self.source = source
        self.volume = {r["date"]: r for r in (daily if self.ios else play.get("installs_daily") or [])}
        discovery = analytics.get("discovery_daily") if self.ios else play.get("store_traffic_daily")
        self.discovery = {r["date"]: r for r in discovery or []}
        crashes = analytics.get("crashes_daily") if self.ios else play.get("crashes_daily")
        self.crashes = {r["date"]: r.get("crashes") for r in crashes or []}
        if self.ios:
            self.crash_details = {
                d: {"app_version": counts}
                for d, counts in (analytics.get("crash_days_by_version") or {}).items()
            }
        else:
            self.crash_details = play.get("crash_days_by_dimension") or {}
        self.crash_rates = crash_rates or {}
        self.devices = devices if not self.ios else {}
        self.reviews = [r for r in reviews if r["source"] == source]

    def points(self, start, size, version):
        rows = []
        for day in days_since(start, size):
            volume = self.volume.get(day, {})
            discovery = self.discovery.get(day, {})
            distribution = self.devices.get(day) or {}
            total = sum(distribution.values())
            count = volume.get("value" if self.ios else "installs")
            denominator = discovery.get("impressions" if self.ios else "visitors")
            numerator = count if self.ios else discovery.get("acquisitions")
            rate, users = self.crash_rates.get(day, (None, None))
            rows.append({
                "date": day, "count": count, "numerator": numerator, "denominator": denominator,
                "updates": volume.get("updates" if self.ios else "upgrades"),
                "share": round(distribution[version] / total * 100, 1) if total and version in distribution else None,
                "crashes": self.crashes.get(day),
                "version_crashes": self.crash_details.get(day, {}).get("app_version", {}).get(version),
                "crash_rate": rate, "crash_users": users,
                "active_devices": volume.get("active_devices") if not self.ios else None,
            })
        return rows

    def feedback(self, first, last, version):
        rows = []
        for review in self.reviews:
            if not first <= review["date"] <= last:
                continue
            identified = review.get("version") if self.ios else review.get("code")
            if identified is None or identified == "" or str(identified) == version:
                rows.append({**review, "attribution": "version" if identified else "concurrent"})
        return rows

    def breakdown(self, points):
        counts = {}
        for dim in ("device", "os_version", "app_version"):
            counter = Counter()
            for point in points:
                counter.update(self.crash_details.get(point["date"], {}).get(dim, {}))
            counts[dim] = counter.most_common(5)
        return counts


def _period(points, *, detailed=False):
    def total(key):
        if all(p[key] is not None for p in points):
            return sum(p[key] for p in points)

    numerator = total("numerator")
    denominator = total("denominator")
    result = {
        "count": total("count"), "updates": total("updates"), "crashes": total("crashes"),
        "conversion": (round(100 * numerator / denominator, 2)
                       if numerator is not None and denominator else None),
        "share": points[-1]["share"],
        "coverage": sum(r["count"] is not None for r in points),
    }
    if detailed:
        keys = {
            "count": "count", "updates": "updates", "crashes": "crashes",
            "version_crashes": "version_crashes", "impressions": "denominator",
            "acquisitions": "numerator", "crash_rate": "crash_rate", "share": "share",
        }
        observed = {key: [p[field] for p in points if p[field] is not None]
                    for key, field in keys.items()}
        paired = [p for p in points if p["numerator"] is not None and p["denominator"] is not None]
        weighted = total("crash_users")
        device_days = total("active_devices")
        device_coverage = [p for p in points if p["crashes"] is not None and p["active_devices"] is not None]
        result.update(
            version_crashes=total("version_crashes"), impressions=denominator, acquisitions=numerator,
            crash_rate=(round(sum(p["crash_rate"] * p["crash_users"] for p in points) / weighted, 4)
                        if weighted and total("crash_rate") is not None else None),
            crashes_per_1000_devices=(round(1000 * result["crashes"] / device_days, 4)
                                      if device_days and result["crashes"] is not None else None),
            observed={key: sum(values) if values and key not in ("crash_rate", "share") else None
                      for key, values in observed.items()},
            latest={key: next((p["date"] for p in reversed(points) if p[field] is not None), None)
                    for key, field in keys.items()}
            | {"conversion": paired[-1]["date"] if paired else None,
               "crashes_per_1000_devices": device_coverage[-1]["date"] if device_coverage else None},
            metric_coverage={key: len(values) for key, values in observed.items()}
            | {"conversion": len(paired), "crashes_per_1000_devices": len(device_coverage)},
        )
    return result


def retrospect(releases, daily, analytics, play, reviews, overrides=None):
    """Build the existing seven-day summaries, applying saved rollout anchors."""
    catalog, devices = release_catalog(releases, play)
    overrides = overrides or {}
    rows = []
    for source, entries in catalog.items():
        series = ReleaseSeries(source, daily, analytics, play, devices, reviews)
        adjusted = [{**row, "observed_date": row["date"],
                     "date": overrides.get((source, row["version"])) or row["date"]}
                    for row in entries]
        for row in adjusted:
            start = date.fromisoformat(row["date"])
            points = series.points(start - timedelta(days=7), 14, row["version"])
            first, last = points[0]["date"], points[-1]["date"]
            overlaps = [other["version"] for other in adjusted if other is not row
                        and first <= other["date"] <= last]
            rows.append({
                **row, "source": source, "state": row.get("state"), "overlaps": overlaps, "days": points,
                "before": _period(points[:7]), "after": _period(points[7:]),
                "breakdown": series.breakdown(points[7:]),
                "reviews": series.feedback(first, last, row["version"]),
            })
    return sorted(rows, key=lambda r: r["date"], reverse=True)
