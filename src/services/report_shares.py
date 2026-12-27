"""Select the public report fields once, then freeze them for the life of the link."""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from ..models import App, ReportShare, Setting, utcnow
from ..security import report_token, verify_report_token
from . import report

# Reporting sections use stable keys, independent of the recipient's language.
# Each trend belongs to one section and requires that section's permission.
TREND_SECTIONS = {
    "downloads": "ios_downloads",
    "installs": "ios_installs",
    "deletes": "ios_installs",
    "ios_active": "ios_activity",
    "sessions": "ios_activity",
    "impressions": "ios_visibility",
    "play_installs": "play_installs",
    "play_active": "play_installs",
}
DEFAULT_SECTIONS = {"ios_downloads", "ios_installs", "ios_activity", "ios_visibility", "play_installs", "github"}
SHAREABLE = DEFAULT_SECTIONS | {"ios_referrals", "ios_purchases", "ios_ratings", "play_store"}
LEGACY_UNTIL = "report_legacy_until"


def fields(payload: dict) -> list[dict]:
    return [{"key": section["key"], "title": section["title"],
             "selected": section["key"] in DEFAULT_SECTIONS,
             "trends": section["key"] in TREND_SECTIONS.values()}
            for section in payload["sections"] if section["key"] in SHAREABLE]


def public_report(payload: dict, sections: set[str], include_trends: bool) -> dict:
    """Common projection for previews, both snapshot languages and legacy requests."""
    result = {key: payload[key] for key in (
        "app", "app_name", "lang", "cadence", "period", "range", "prev_period", "generated_at")}
    visible = sections & SHAREABLE
    result["sections"] = []
    for section in payload["sections"]:
        if section["key"] not in visible:
            continue
        group = {key: section[key] for key in ("key", "title", "source")}
        # Play windows can differ from the report period. Keep the window caveat.
        group["note"] = section["note"] if section["source"] == "play" else ""
        group["rows"] = [
            {key: row[key] for key in ("label", "value", "prev", "unit", "delta_pct", "delta_abs", "coverage")}
            for row in section["rows"]
        ]
        result["sections"].append(group)
    result["trends"] = [
        {"key": item["key"], "label": item["label"],
         "series": [{"period": row["period"], "value": row["value"]} for row in item["series"]]}
        for item in payload["trends"]
        if include_trends and TREND_SECTIONS.get(item["key"]) in visible
    ]
    # Insights can combine metrics from several independently protected sections.
    result["insights"] = []
    return result


def revision(preview: dict) -> str:
    """Detect a refresh or a changed binding between preview and publication."""
    content = {key: value for key, value in preview.items() if key != "generated_at"}
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def create(db: Session, app: App, payload: dict, *, sections: set[str], include_trends: bool,
           days: int, name: str, subscription_id: int | None = None) -> ReportShare:
    lang = payload["lang"]
    other_lang = "en" if lang == "zh" else "zh"
    cadence, period = payload["cadence"], payload["period"]
    translated = report.build_report(db, app, cadence, period, lang=other_lang)
    translated["generated_at"] = payload["generated_at"]
    snapshot = {
        lang: public_report(payload, sections, include_trends),
        other_lang: public_report(translated, sections, include_trends),
    }
    now = utcnow()
    db.query(ReportShare).filter(ReportShare.expires_at <= now).delete(synchronize_session=False)
    share = ReportShare(id=secrets.token_urlsafe(18), app_id=app.id, subscription_id=subscription_id,
                        name=name, cadence=cadence, period=period,
                        snapshot=json.dumps(snapshot, ensure_ascii=False),
                        created_at=now, expires_at=now + timedelta(days=days))
    db.add(share)
    db.flush()
    return share


def token_for(share: ReportShare, app_key: str) -> str:
    # The ID is safe to display to an admin. Only the signed pair grants access.
    signature = report_token(app_key, share.cadence, f"{share.period}.{share.id}")
    return f"{share.id}.{signature}"


def legacy_until(db: Session) -> datetime | None:
    row = db.get(Setting, LEGACY_UNTIL)
    if row and row.value:
        deadline = datetime.fromisoformat(row.value)
        if deadline > utcnow():
            return deadline
    return None


def open_link(db: Session, app: App, cadence: str, period: str, token: str, lang: str) -> dict | None:
    if not token or not token.isascii():
        return None
    if "." not in token:
        if verify_report_token(token, app.key, cadence, period) and legacy_until(db):
            payload = report.build_report(db, app, cadence, period, lang=lang)
            return public_report(payload, DEFAULT_SECTIONS, include_trends=True)
        return None
    share_id, signature = token.split(".", 1)
    if not verify_report_token(signature, app.key, cadence, f"{period}.{share_id}"):
        return None
    share = (db.query(ReportShare)
             .filter_by(id=share_id, app_id=app.id, cadence=cadence, period=period)
             .filter(ReportShare.expires_at > utcnow()).first())
    return json.loads(share.snapshot)[lang] if share else None


def describe(share: ReportShare, lang: str) -> dict:
    payload = json.loads(share.snapshot)[lang]
    return {
        "id": share.id, "name": share.name, "subscription_id": share.subscription_id,
        "cadence": share.cadence, "period": share.period,
        "created_at": share.created_at.replace(tzinfo=timezone.utc).isoformat(),
        "expires_at": share.expires_at.replace(tzinfo=timezone.utc).isoformat(),
        "sections": [section["title"] for section in payload["sections"]],
        "include_trends": bool(payload["trends"]),
    }
