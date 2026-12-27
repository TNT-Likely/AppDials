"""Search the two store review feeds and keep local decisions separate from replies."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_admin
from ..models import ReviewTriage
from ..services.dashboard.reader import StateReader
from ..services.signals import ordered_apps, utc_today
from .boards import _resolve_app

router = APIRouter(prefix="/api/inbox", tags=["reviews"], dependencies=[Depends(get_current_admin)])
Source = Literal["ios", "play"]
PROVIDERS = {"ios": "apple", "play": "play"}


def _reviews(reader: StateReader, source: Source):
    external_id = reader.apple_id if source == "ios" else reader.play_package
    data = reader.target(PROVIDERS[source], "reviews", {}) if external_id else {}
    return external_id, (data or {}).get("reviews") or {}


def _decision(row: ReviewTriage | None, today: date) -> dict:
    later = row and row.snoozed_until and row.snoozed_until > today
    return {
        "state": "done" if row and row.done else "later" if later else "open",
        "snoozed_until": row.snoozed_until if later else None,
        "tags": json.loads(row.tags) if row else [],
        "fixed_in": row.fixed_in if row else "",
        "revision": row.revision if row else 0,
    }


def _items(db: Session, app: str, source: Source | None, today: date):
    apps = [_resolve_app(db, app)] if app else ordered_apps(db)
    for selected in apps:
        reader = StateReader(db, selected)
        decisions = {(row.source, row.external_id, row.review_id): row
                     for row in db.query(ReviewTriage).filter_by(app_id=selected.id)}
        for store in [source] if source else PROVIDERS:
            external_id, reviews = _reviews(reader, store)
            for key, review in reviews.items():
                row = decisions.get((store, external_id, key))
                yield {
                    "app": selected.key, "name": selected.name, "source": store,
                    "external_id": external_id, "id": key,
                    "date": (review.get("created") or review.get("submitted") or "")[:10],
                    "rating": review.get("rating"),
                    "title": review.get("title") or "",
                    "text": review.get("body") or review.get("text") or "",
                    "language": review.get("reviewer_language") or "",
                    "territory": review.get("territory") or "",
                    "version": str(review.get("app_version") or review.get("version_code") or ""),
                    "build": str(review.get("version_code") or ""),
                    "responded": bool(review.get("responded")),
                    "reply": review.get("response_body") or review.get("reply_text") or "",
                    **_decision(row, today),
                }


@router.get("")
def inbox(app: str = "", source: Source | None = None, state: Literal["open", "later", "done", "all"] = "open",
          rating: Literal["1", "2", "3", "4", "5", "low"] | None = None,
          reply: Literal["yes", "no"] | None = None, language: str = "", version: str = "",
          tag: str = "", q: str = "", days: int | None = Query(None, ge=1, le=365),
          offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
          db: Session = Depends(get_db)):
    today = utc_today()
    start = (today - timedelta(days=days - 1)).isoformat() if days else None
    needle = q.strip().casefold()
    counts = {"open": 0, "later": 0, "done": 0, "all": 0}
    tags, languages, versions = set(), set(), set()
    matches = []
    db.execute(text("BEGIN"))
    for item in _items(db, app, source, today):
        tags.update(item["tags"])
        if item["language"]:
            languages.add(item["language"])
        if item["version"]:
            versions.add(item["version"])
        if start and not start <= item["date"] <= today.isoformat():
            continue
        if rating == "low" and item["rating"] not in (1, 2):
            continue
        if rating and rating != "low" and str(item["rating"]) != rating:
            continue
        if reply and item["responded"] != (reply == "yes"):
            continue
        if language and item["language"] != language:
            continue
        if version and version not in (item["version"], item["build"]):
            continue
        if tag and tag not in item["tags"]:
            continue
        if needle and needle not in " ".join([item["title"], item["text"], item["fixed_in"], *item["tags"]]).casefold():
            continue
        counts[item["state"]] += 1
        counts["all"] += 1
        if state == "all" or item["state"] == state:
            matches.append(item)
    db.commit()
    matches.sort(key=lambda r: (r["date"], r["app"], r["source"], r["id"]), reverse=True)
    return {"today": today, "items": matches[offset:offset + limit], "counts": counts,
            "tags": sorted(tags), "languages": sorted(languages), "versions": sorted(versions, reverse=True)}


class Edit(BaseModel):
    app: str
    source: Source
    external_id: str
    id: str
    revision: int = Field(ge=0)
    state: Literal["open", "later", "done"]
    snoozed_until: date | None = None
    tags: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]] = Field(max_length=8)
    fixed_in: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]


@router.put("")
def edit_review(edit: Edit, db: Session = Depends(get_db)):
    today = utc_today()
    if edit.state == "later" and (not edit.snoozed_until or edit.snoozed_until <= today):
        raise HTTPException(400, "Choose a future date.")
    # Lock before checking the binding and revision. A stale tab must not assign
    # its notes to a different store account that happens to reuse a review id.
    db.execute(text("BEGIN IMMEDIATE"))
    app = _resolve_app(db, edit.app)
    external_id, reviews = _reviews(StateReader(db, app), edit.source)
    if external_id != edit.external_id or edit.id not in reviews:
        raise HTTPException(404, "This review is no longer available.")
    identity = (app.id, edit.source, external_id, edit.id)
    row = db.get(ReviewTriage, identity)
    current = _decision(row, today)
    updates = {"state": edit.state, "tags": list(dict.fromkeys(edit.tags)), "fixed_in": edit.fixed_in,
               "snoozed_until": edit.snoozed_until if edit.state == "later" else None}
    if all(current[key] == value for key, value in updates.items()):
        return current
    if edit.revision != current["revision"]:
        raise HTTPException(409, "This review changed. Refresh and try again.")
    if not row:
        row = ReviewTriage(app_id=app.id, source=edit.source, external_id=external_id, review_id=edit.id)
        db.add(row)
    row.done = edit.state == "done"
    row.snoozed_until = updates["snoozed_until"]
    row.fixed_in = edit.fixed_in
    row.tags = json.dumps(updates["tags"], ensure_ascii=False)
    row.revision = edit.revision + 1
    db.commit()
    return _decision(row, today)
