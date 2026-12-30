"""Live, explicitly opted-in views of already built dashboard data."""

import json
from datetime import date, timedelta
from math import isfinite

from sqlalchemy.orm import Session

from ..models import App, BoardPayload
from .signals import utc_today

LABELS = {
    "downloads": "iOS downloads",
    "installs": "Play installs",
    "proceeds": "iOS proceeds",
    "play_proceeds": "Play proceeds",
    "active_subs": "Active subscribers",
    "ios_rating": "App Store rating",
    "play_rating": "Play rating",
    "stars": "GitHub stars",
    "github_views": "GitHub views",
}


def _number(value):
    return value if type(value) in (int, float) and isfinite(value) else None


def _window(rows, field):
    known = {}
    for row in rows or []:
        if field == "proceeds_usd" and not row.get("complete"):
            continue
        value = _number(row.get(field))
        if value is not None:
            known[date.fromisoformat(row["date"])] = value
    if not known:
        return {"value": None}
    end = max(known)
    values = [known.get(end - timedelta(days=i)) for i in reversed(range(30))]
    observed = [v for v in values if v is not None]
    return {"value": round(sum(observed), 2), "days": len(observed),
            "through": end.isoformat(), "values": values}


def _play_proceeds_window(rows):
    """30-day explicit USD proceeds from Play commerce daily rows (never sums non-USD)."""
    known = {}
    for row in rows or []:
        if not isinstance(row, dict) or not row.get("date"):
            continue
        by_ccy = row.get("proceeds_by_currency")
        raw = by_ccy.get("USD") if isinstance(by_ccy, dict) and "USD" in by_ccy else row.get("proceeds_usd")
        value = _number(raw)
        if value is not None:
            known[date.fromisoformat(row["date"])] = value
    if not known:
        return {"value": None}
    end = max(known)
    values = [known.get(end - timedelta(days=i)) for i in reversed(range(30))]
    observed = [v for v in values if v is not None]
    return {"value": round(sum(observed), 2), "days": len(observed),
            "through": end.isoformat(), "values": values}


def _latest_int(rows, field):
    latest_day = None
    latest_val = None
    for row in rows or []:
        if not isinstance(row, dict) or not row.get("date"):
            continue
        value = _number(row.get(field))
        if value is not None and (latest_day is None or row["date"] >= latest_day):
            latest_day = row["date"]
            latest_val = int(value)
    return latest_val


def _active_subs(revenue, play_revenue):
    ios_subs = _latest_int(((revenue or {}).get("apple_subscriptions") or {}).get("daily"), "active_paid")
    play_subs = _latest_int(((play_revenue or {}).get("play_commerce") or {}).get("subscriptions_daily"), "active")
    if ios_subs is None and play_subs is None:
        return {"value": None}
    return {"value": (ios_subs or 0) + (play_subs or 0)}


def _github_views(community):
    traffic = (community or {}).get("github_traffic") or {}
    views = _number(traffic.get("views_14d"))
    return {"value": int(views) if views is not None else None}


def project(db: Session, app: App, metrics: set[str], releases: bool) -> dict:
    """Only emit typed fields. Never forward full summaries, releases or daily rows."""
    boards = {"meta"}
    if metrics & {"downloads", "installs"} or releases:
        boards.add("overview")
    if metrics & {"proceeds", "active_subs"}:
        boards.add("revenue")
    if metrics & {"play_proceeds", "active_subs"}:
        boards.add("play-revenue")
    if "github_views" in metrics:
        boards.add("community")
    payloads = {row.board_key: json.loads(row.payload) for row in db.query(BoardPayload).filter(
        BoardPayload.app_id == app.id, BoardPayload.board_key.in_(boards))}
    summary = payloads.get("meta", {}).get("summary") or {}
    overview = payloads.get("overview", {})
    revenue = payloads.get("revenue", {})
    play_revenue = payloads.get("play-revenue", {})
    community = payloads.get("community", {})
    purchases = revenue.get("purchases") or {}
    play_commerce = play_revenue.get("play_commerce") or {}
    windows = {
        "downloads": (overview.get("daily_downloads"), "value"),
        "installs": (overview.get("play_installs_daily"), "installs"),
        "proceeds": (purchases.get("daily"), "proceeds_usd"),
    }
    cards = {}
    for key in LABELS:
        if key not in metrics:
            continue
        if key in windows:
            cards[key] = _window(*windows[key])
        elif key == "play_proceeds":
            cards[key] = _play_proceeds_window(play_commerce.get("daily"))
        elif key == "active_subs":
            cards[key] = _active_subs(revenue, play_revenue)
        elif key == "github_views":
            cards[key] = _github_views(community)
        else:
            cards[key] = {"value": _number(summary.get(key))}
    profile = {"name": app.name, "metrics": cards}
    if releases:
        rows = overview.get("recent_releases") or []
        today = utc_today().isoformat()
        profile["releases"] = sorted([
            {"source": r["source"], "version": r["version"], "date": date.fromisoformat(r["date"]).isoformat()}
            for r in rows if r.get("source") in ("ios", "play") and isinstance(r.get("version"), str)
            and r["date"] <= today
        ], key=lambda item: item["date"], reverse=True)
    return profile


def badge(metric: str, card: dict) -> str:
    # Both strings originate entirely from constants and numeric values.
    label = LABELS[metric]
    value = card["value"]
    if "days" in card:
        label += f' · {card["days"]}d' if card["days"] == 30 else f' · {card["days"]}/30d'
    elif metric == "github_views" and value is not None:
        label += " · 14d"
    display = "N/A" if value is None else f"{value:,}"
    if value is not None and metric in ("proceeds", "play_proceeds"):
        display = f"${value:,.2f}"
    elif value is not None and metric.endswith("_rating"):
        display = f"{value:.2f}/5"
    left = len(label) * 7 + 18
    right = len(display) * 7 + 18
    width = left + right
    return f"""<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{label}: {display}"
 width="{width}" height="24" viewBox="0 0 {width} 24">
<title>{label}: {display}</title>
<rect width="{width}" height="24" rx="5" fill="#303445"/>
<path d="M{left} 0H{width-5}q5 0 5 5v14q0 5-5 5H{left}Z" fill="#5652cf"/>
<g fill="white" font-family="Verdana,sans-serif" font-size="11" text-anchor="middle">
<text x="{left/2}" y="16">{label}</text><text x="{left+right/2}" y="16">{display}</text>
</g></svg>"""
