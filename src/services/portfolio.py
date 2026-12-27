"""The All apps view: each app's own latest numbers, signals and like-for-like rankings.

Browsing keeps every app on its own latest reported week, because stores publish
at different speeds. Sorting may not mix those weeks: a ranking only compares
apps on the same platform, the same metric and one week that every ranked app
has reported in full. Apps that cannot join are listed with the reason.
"""

from __future__ import annotations

from datetime import date, timedelta

from . import signals
from .dashboard.build import now_iso
from .dashboard.insights import days_since
from .dashboard.reader import StateReader

# metric → (platform, kind). Window metrics need a common complete week; snapshots do not.
RANKINGS = {
    "attention": (None, "order"),
    "downloads": ("ios", "window"),
    "installs": ("play", "window"),
    "ios_rating": ("ios", "snapshot"),
    "play_rating": ("play", "snapshot"),
    "stars": ("github", "snapshot"),
}
WINDOW = 7
# An app more than this many days behind the freshest one is not ranked on an old week.
TOLERANCE = 14
WEEKS = ("downloads", "installs", "active", "play_active", "crashes")
SNAPSHOTS = {"ios_rating": lambda row: row["ratings"]["ios"],
             "play_rating": lambda row: row["ratings"]["play"],
             "stars": lambda row: row["stars"]}


def common_window(series: dict[str, dict[str, float]], *, size: int = WINDOW,
                  tolerance: int = TOLERANCE):
    """Latest week that every remaining app reported in full.

    `series` maps an app key to {date: value} and holds reported days only.
    Returns (days, ranked keys, excluded rows). The week is anchored on the
    oldest "latest day" so nobody is compared on days it has not published.
    """
    latest = {key: max(values) for key, values in series.items() if values}
    members = sorted(latest)
    excluded = [{"key": key, "reason": "empty"} for key, values in series.items() if not values]
    while members:
        newest = max(date.fromisoformat(latest[key]) for key in members)
        oldest = min(date.fromisoformat(latest[key]) for key in members)
        if newest - oldest > timedelta(days=tolerance):
            # One stale app would drag the whole comparison weeks back. Leave it out
            # and say so instead of ranking everybody on a month-old week.
            stale = [key for key in members if latest[key] == oldest.isoformat()]
            for key in stale:
                members.remove(key)
                excluded.append({"key": key, "reason": "stale", "latest": latest[key],
                                 "behind": (newest - oldest).days})
            continue
        window = days_since(oldest - timedelta(days=size - 1), size)
        gaps = {key: [day for day in window if day not in series[key]] for key in members}
        incomplete = [key for key, days in gaps.items() if days]
        if not incomplete:
            return window, members, _in_app_order(excluded, series)
        for key in incomplete:
            members.remove(key)
            excluded.append({"key": key, "reason": "gaps", "days": gaps[key]})
    return None, [], _in_app_order(excluded, series)


def _in_app_order(excluded: list[dict], series: dict) -> list[dict]:
    """Reasons are listed in the order the apps were passed in, not in the order they dropped out."""
    position = {key: index for index, key in enumerate(series)}
    return sorted(excluded, key=lambda row: position[row["key"]])


def rank_window(series: dict[str, dict[str, float]]):
    window, members, excluded = common_window(series)
    rows = []
    for key in members:
        values = series[key]
        current = sum(values[day] for day in window)
        prior = days_since(date.fromisoformat(window[0]) - timedelta(days=WINDOW), WINDOW)
        previous = (sum(values[day] for day in prior)
                    if all(day in values for day in prior) else None)
        rows.append({"key": key, "value": current, "previous": previous, "latest": max(values),
                     "delta": round((current / previous - 1) * 100, 1) if previous else None})
    rows.sort(key=lambda row: (-row["value"], row["key"]))
    return {"window": {"start": window[0], "end": window[-1], "days": len(window)} if window else None,
            "rows": rows, "excluded": excluded}


def rank_snapshot(values: dict[str, float | None]):
    """Latest reported value per app. No week is involved, so nobody is excluded for gaps."""
    rows = [{"key": key, "value": value} for key, value in values.items() if value is not None]
    rows.sort(key=lambda row: (-row["value"], row["key"]))
    return {"window": None, "rows": rows,
            "excluded": [{"key": key, "reason": "empty"} for key, value in values.items()
                         if value is None]}


def _platforms(db, app) -> dict[str, bool]:
    """From the bindings themselves, so an app that has not been collected yet still
    shows which stores it belongs to instead of looking unconnected."""
    reader = StateReader(db, app)
    return {"ios": bool(reader.apple_id), "play": bool(reader.play_package),
            "github": bool(reader.main_repo)}


def _app_row(app, boards: dict[str, dict], platforms: dict[str, bool]) -> dict:
    meta = boards.get("meta") or {}
    health = boards.get("health") or {}
    overview = boards.get("overview") or {}
    summary = meta.get("summary") or {}
    feeds = [{"key": row["key"], "platform": row["platform"], "metric": row["metric"],
              "latest": row.get("latest"), "lag_days": row.get("lag_days"),
              "expected": row.get("expected"), "late": bool(row.get("late")),
              "realtime": bool(row.get("realtime"))}
             for row in health.get("freshness") or []]
    latest = {}
    for platform, code in (("ios", "iOS"), ("play", "Android"), ("github", "GitHub")):
        # Store reports set "data through". Reviews and repository snapshots arrive at
        # any hour and would make a month-old sales report look current.
        dated = [row["latest"] for row in feeds
                 if row["platform"] == code and row["latest"] and not (row["realtime"] and platform != "github")]
        if dated:
            latest[platform] = max(dated)
    return {
        "key": app.key, "name": app.name, "icon": app.icon,
        "platforms": platforms, "built": bool(meta),
        "weeks": {metric: summary.get(metric) for metric in WEEKS},
        "ratings": {"ios": summary.get("ios_rating"), "play": summary.get("play_rating")},
        "stars": summary.get("stars"),
        "pending": (meta.get("reviews") or {}).get("pending_count", 0),
        "feeds": feeds, "through": latest,
        "series": {
            "downloads": {row["date"]: row["value"] for row in overview.get("daily_downloads") or []
                          if row.get("value") is not None},
            "installs": {row["date"]: row["installs"] for row in overview.get("play_installs_daily") or []
                         if row.get("installs") is not None},
        },
    }


def build(db, today: date | None = None) -> dict:
    today = today or signals.utc_today()
    apps = signals.ordered_apps(db)
    slices = signals.load_slices(db)
    rows = [_app_row(app, slices.get(app.id, {}), _platforms(db, app)) for app in apps]
    summary = signals.digest(signals.collect(db, today, apps=apps, slices=slices))
    for row in rows:
        own = [item for group in summary["groups"] for item in group["items"] if row["key"] in item["apps"]]
        row["signals"] = [item["key"] for item in own]
        row["attention"] = {"alerts": sum(item["level"] == "alert" for item in own),
                            "notices": sum(item["level"] == "notice" for item in own)}
        # Low ratings of the last seven days, per store, taken from the same groups as the brief.
        row["low"] = {source: sum(item.get("count", 0) for item in own if item["category"] == signals.REVIEW
                                  and item["source"] == source) for source in ("ios", "play")}

    def rank(metric):
        platform, kind = RANKINGS[metric]
        members = [row for row in rows if platform is None or row["platforms"][platform]]
        if kind == "order":
            members.sort(key=lambda row: (-row["attention"]["alerts"], -row["attention"]["notices"], row["key"]))
            return {"window": None, "excluded": [], "rows": [
                {"key": row["key"], "value": row["attention"]["alerts"] + row["attention"]["notices"]}
                for row in members]}
        if kind == "window":
            return rank_window({row["key"]: row["series"][metric] for row in members})
        return rank_snapshot({row["key"]: SNAPSHOTS[metric](row) for row in members})

    ranking = {metric: rank(metric) for metric in RANKINGS}
    for row in rows:
        del row["series"]  # only needed to rank; the page reads weeks and rankings
    return {"generated_at": now_iso(), "today": today.isoformat(), "apps": rows,
            "digest": summary, "ranking": ranking}
