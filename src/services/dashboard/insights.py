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


def retrospect(releases, daily, analytics, play, reviews):
    """iOS 按版本创建日，Play 按版本首次观测到活跃设备的日期。"""
    devices = play.get("version_devices") or {
        r["date"]: r["series"] for r in play.get("version_adoption_daily") or []}
    first_seen = {}
    for day in sorted(devices):
        for code, count in devices[day].items():
            if count > 0:
                first_seen.setdefault(code, day)
    versions = [{"date": day, "version": code} for code, day in first_seen.items()]
    rows = []
    for source, entries in (("ios", releases), ("play", versions)):
        is_ios = source == "ios"
        installs = daily if is_ios else play.get("installs_daily") or []
        discovery = (analytics.get("discovery_daily") if is_ios else play.get("store_traffic_daily")) or []
        volume = {r["date"]: r for r in installs}
        exposure = {r["date"]: r for r in discovery}
        crashes = {r["date"]: r for r in play.get("crashes_daily") or []}
        crash_details = play.get("crash_days_by_dimension") or {}
        for entry in entries:
            start = date.fromisoformat(entry["date"])
            version = entry["version"]
            dates = days_since(start - timedelta(days=7), 14)
            points = []
            for day in dates:
                v, e = volume.get(day, {}), exposure.get(day, {})
                count = v.get("value" if is_ios else "installs")
                denominator = e.get("impressions" if is_ios else "visitors")
                numerator = count if is_ios else e.get("acquisitions")
                distribution = devices.get(day) or {}
                total = sum(distribution.values())
                share = None
                if not is_ios and total and version in distribution:
                    share = round(distribution[version] / total * 100, 1)
                points.append({"date": day, "count": count, "numerator": numerator,
                               "denominator": denominator, "share": share,
                               "updates": v.get("updates" if is_ios else "upgrades"),
                               "crashes": None if is_ios else crashes.get(day, {}).get("crashes")})

            overlaps = [x["version"] for x in entries if x is not entry
                        and dates[0] <= x["date"] <= dates[-1]]
            feedback = [r for r in reviews if r["source"] == source
                        and dates[0] <= r["date"] <= dates[-1]
                        and (is_ios or not r["code"] or r["code"] == version)]
            breakdown = {}
            if not is_ios:
                for dim in ("device", "os_version", "app_version"):
                    counter = Counter()
                    for day in dates[7:]:
                        counter.update(crash_details.get(day, {}).get(dim, {}))
                    breakdown[dim] = counter.most_common(5)
            rows.append({"source": source, "version": version, "date": entry["date"],
                         "state": entry.get("state"), "overlaps": overlaps, "days": points,
                         "before": _period(points[:7]), "after": _period(points[7:]),
                         "breakdown": breakdown, "reviews": feedback})
    return sorted(rows, key=lambda r: r["date"], reverse=True)


def _period(points):
    def total(key):
        if all(p[key] is not None for p in points):
            return sum(p[key] for p in points)

    numerator = total("numerator")
    denominator = total("denominator")
    return {"count": total("count"), "updates": total("updates"), "crashes": total("crashes"),
            "conversion": (round(100 * numerator / denominator, 2)
                           if numerator is not None and denominator else None),
            "share": points[-1]["share"],
            "coverage": sum(r["count"] is not None for r in points)}
