"""The All apps view: each app's own latest numbers, signals and like-for-like rankings.

Browsing keeps every app on its own latest reported week, because stores publish
at different speeds. Sorting may not mix those weeks: a ranking only compares
apps on the same platform, the same metric and one week that every ranked app
has reported in full. Apps that cannot join are listed with the reason.
"""

from __future__ import annotations

from datetime import date, timedelta
from math import isfinite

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
SLICE_KEYS = ("meta", "health", "overview", "revenue", "play-revenue", "engagement", "community")
COMMERCIAL_SLICE_KEYS = ("revenue", "play-revenue", "community")


def _number(value) -> int | float | None:
    return value if type(value) in (int, float) and isfinite(value) else None


def _parse_date(raw) -> date | None:
    if not isinstance(raw, str):
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _opt_int(value) -> int | None:
    num = _number(value)
    return int(num) if num is not None else None


def _latest_int(rows, field: str) -> int | None:
    latest_day: date | None = None
    latest_val: int | None = None
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        day = _parse_date(row.get("date"))
        val = _number(row.get(field))
        if day is not None and val is not None and (latest_day is None or day >= latest_day):
            latest_day = day
            latest_val = int(val)
    return latest_val


def _ios_proceeds_30d_usd(revenue: dict) -> float | None:
    daily = ((revenue or {}).get("purchases") or {}).get("daily") or []
    known: dict[date, float] = {}
    for row in daily:
        if not isinstance(row, dict) or not row.get("complete"):
            continue
        day = _parse_date(row.get("date"))
        val = _number(row.get("proceeds_usd"))
        if day is not None and val is not None:
            known[day] = float(val)
    if not known:
        return None
    end = max(known)
    start = end - timedelta(days=29)
    return round(sum(val for day, val in known.items() if start <= day <= end), 2)


def _play_proceeds_30d(play_revenue: dict) -> tuple[float | None, dict[str, float]]:
    """Aggregate Play proceeds over last 30 calendar days; strictly explicit USD only."""
    daily = ((play_revenue or {}).get("play_commerce") or {}).get("daily") or []
    dated: list[tuple[date, dict]] = []
    for row in daily:
        if not isinstance(row, dict):
            continue
        day = _parse_date(row.get("date"))
        if day is not None:
            dated.append((day, row))
    if not dated:
        return None, {}
    end = max(day for day, _ in dated)
    start = end - timedelta(days=29)
    usd_total = 0.0
    has_usd = False
    other: dict[str, float] = {}
    for day, row in dated:
        if not (start <= day <= end):
            continue
        by_ccy = row.get("proceeds_by_currency")
        row_usd: float | None = None
        if isinstance(by_ccy, dict):
            for ccy, amt in by_ccy.items():
                num = _number(amt)
                if num is None:
                    continue
                code = str(ccy).upper().strip()
                if not code:
                    continue
                if code == "USD":
                    row_usd = (row_usd or 0.0) + float(num)
                else:
                    other[code] = other.get(code, 0.0) + float(num)
        if row_usd is None:
            fallback = _number(row.get("proceeds_usd"))
            if fallback is not None:
                row_usd = float(fallback)
        if row_usd is not None:
            usd_total += row_usd
            has_usd = True
    return (round(usd_total, 2) if has_usd else None,
            {code: round(val, 2) for code, val in sorted(other.items())})


def _commercial(boards: dict[str, dict]) -> dict:
    revenue = boards.get("revenue") or {}
    play_revenue = boards.get("play-revenue") or {}
    engagement = (boards.get("engagement") or {}).get("engagement") or {}
    traffic = (boards.get("community") or {}).get("github_traffic") or {}
    apple_subs = revenue.get("apple_subscriptions") or {}
    play_commerce = play_revenue.get("play_commerce") or {}
    play_usd, play_currencies = _play_proceeds_30d(play_revenue)
    return {
        "ios_proceeds_30d_usd": _ios_proceeds_30d_usd(revenue),
        "play_proceeds_30d_usd": play_usd,
        "play_currencies_30d": play_currencies,
        "ios_active_subs": _latest_int(apple_subs.get("daily"), "active_paid"),
        "ios_free_trials": _latest_int(apple_subs.get("daily"), "free_trial"),
        "play_active_subs": _latest_int(play_commerce.get("subscriptions_daily"), "active"),
        "ios_wau": _opt_int(engagement.get("wau_optin")),
        "ios_mau": _opt_int(engagement.get("mau_optin")),
        "github_views_14d": _opt_int(traffic.get("views_14d")),
        "github_clones_14d": _opt_int(traffic.get("clones_14d")),
    }


def _totals(commercial_rows: list[dict]) -> dict:
    ios_vals = [c["ios_proceeds_30d_usd"] for c in commercial_rows if c["ios_proceeds_30d_usd"] is not None]
    play_vals = [c["play_proceeds_30d_usd"] for c in commercial_rows if c["play_proceeds_30d_usd"] is not None]
    ios_total = round(sum(ios_vals), 2) if ios_vals else None
    play_total = round(sum(play_vals), 2) if play_vals else None
    combined = (round((ios_total or 0.0) + (play_total or 0.0), 2)
                if ios_total is not None or play_total is not None else None)
    sub_vals = [val for c in commercial_rows
                for val in (c["ios_active_subs"], c["play_active_subs"]) if val is not None]
    trial_vals = [c["ios_free_trials"] for c in commercial_rows if c["ios_free_trials"] is not None]
    view_vals = [c["github_views_14d"] for c in commercial_rows if c["github_views_14d"] is not None]
    return {
        "ios_proceeds_30d_usd": ios_total,
        "play_proceeds_30d_usd": play_total,
        "combined_proceeds_30d_usd": combined,
        "active_subs": sum(sub_vals) if sub_vals else None,
        "free_trials": sum(trial_vals) if trial_vals else None,
        "github_views_14d": sum(view_vals) if view_vals else None,
    }


def commercial_totals(db) -> dict:
    """Lightweight cross-app commercial & traffic totals from persisted board slices."""
    apps = signals.ordered_apps(db)
    slices = signals.load_slices(db, COMMERCIAL_SLICE_KEYS)
    return _totals([_commercial(slices.get(app.id, {})) for app in apps])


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
        "commercial": _commercial(boards),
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
    slices = signals.load_slices(db, SLICE_KEYS)
    rows = [_app_row(app, slices.get(app.id, {}), _platforms(db, app)) for app in apps]
    totals = _totals([row["commercial"] for row in rows])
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
            "totals": totals, "digest": summary, "ranking": ranking}
