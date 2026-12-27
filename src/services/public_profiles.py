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
    "ios_rating": "App Store rating",
    "play_rating": "Play rating",
    "stars": "GitHub stars",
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


def project(db: Session, app: App, metrics: set[str], releases: bool) -> dict:
    """Only emit typed fields. Never forward full summaries, releases or daily rows."""
    boards = {"meta"}
    if metrics & {"downloads", "installs"} or releases:
        boards.add("overview")
    if "proceeds" in metrics:
        boards.add("revenue")
    payloads = {row.board_key: json.loads(row.payload) for row in db.query(BoardPayload).filter(
        BoardPayload.app_id == app.id, BoardPayload.board_key.in_(boards))}
    summary = payloads.get("meta", {}).get("summary") or {}
    overview = payloads.get("overview", {})
    purchases = payloads.get("revenue", {}).get("purchases") or {}
    windows = {
        "downloads": (overview.get("daily_downloads"), "value"),
        "installs": (overview.get("play_installs_daily"), "installs"),
        "proceeds": (purchases.get("daily"), "proceeds_usd"),
    }
    cards = {}
    for key in LABELS:
        if key in metrics:
            cards[key] = (_window(*windows[key]) if key in windows
                          else {"value": _number(summary.get(key))})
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
    display = "N/A" if value is None else f"{value:,}"
    if value is not None and metric == "proceeds":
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
