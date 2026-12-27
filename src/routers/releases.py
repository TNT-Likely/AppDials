"""Authenticated release observations and local timeline edits."""

from __future__ import annotations

import json
from datetime import date as Date
from datetime import datetime, timezone
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_admin
from ..models import App, NotifyChannel, ReleaseEvent, ReleaseWatch
from ..services.dashboard.rebuild import refresh_bindings
from ..services.releases import CHECKPOINTS, ReleaseObservations, event_out

router = APIRouter(prefix="/api/releases", tags=["releases"],
                   dependencies=[Depends(get_current_admin)])

Source = Literal["ios", "play"]
Checkpoint = Literal[1, 3, 7, 14]
Version = Annotated[str, Field(min_length=1, max_length=80)]


def _app(db, app_key):
    app = db.query(App).filter_by(key=app_key, enabled=True).first()
    if app is None:
        raise HTTPException(404, "App not found.")
    return app


def _watch_view(db, app_key, source, version):
    view = ReleaseObservations(db, _app(db, app_key), source)
    if not view.external_id or view.observed(version) is None:
        raise HTTPException(404, "Release not found.")
    return view


def _date_range(value):
    if value and not 1900 <= value.year < 9999:
        raise ValueError("Enter a year between 1900 and 9998.")
    return value


def _checkpoint(days: int = Query(7)) -> int:
    if days not in CHECKPOINTS:
        raise HTTPException(422, "Choose 1, 3, 7 or 14 days.")
    return days


class NotificationIn(BaseModel):
    channel_id: int | None = Field(default=None, gt=0)
    checkpoints: list[Checkpoint] = Field(default_factory=list, max_length=4)
    send_correction: bool = False

    @model_validator(mode="after")
    def validate_configuration(self):
        self.checkpoints = sorted(set(self.checkpoints))
        if self.channel_id is not None and not self.checkpoints:
            raise ValueError("Choose at least one checkpoint.")
        return self


class ObservationIn(BaseModel):
    app: str
    source: Source
    version: Version
    date: Date | None = None
    timezone: str = Field(min_length=1, max_length=80)
    note: str = Field(default="", max_length=2000)
    notification: NotificationIn = Field(default_factory=NotificationIn)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("Enter a valid time zone, such as UTC or Asia/Shanghai.") from exc
        return value

    @field_validator("date")
    @classmethod
    def validate_date(cls, value):
        return _date_range(value)


class EventIn(BaseModel):
    app: str
    source: Source
    date: Date
    kind: Literal["rollout", "full_rollout", "price", "store_assets", "campaign", "rollback", "other"]
    title: str = Field(min_length=1, max_length=120)
    note: str = Field(default="", max_length=2000)

    @field_validator("title", mode="before")
    @classmethod
    def trim_title(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("date")
    @classmethod
    def validate_date(cls, value):
        return _date_range(value)


@router.get("/observation")
def observation(app: str, source: Source, version: Annotated[str, Query(min_length=1, max_length=80)],
                days: int = Depends(_checkpoint), db: Session = Depends(get_db)):
    return _watch_view(db, app, source, version).compare(version, days)


@router.put("/observation")
def save_observation(body: ObservationIn, days: int = Depends(_checkpoint), db: Session = Depends(get_db)):
    db.execute(text("BEGIN IMMEDIATE"))
    view = _watch_view(db, body.app, body.source, body.version)
    watch = view.watch(body.version)
    if watch is None:
        watch = ReleaseWatch(app_id=view.app.id, source=body.source, external_id=view.external_id,
                             version=body.version)
        db.add(watch)
    config = body.notification
    channel = db.get(NotifyChannel, config.channel_id) if config.channel_id is not None else None
    if config.channel_id is not None and (channel is None or not channel.enabled):
        raise HTTPException(400, "Choose an enabled notification channel.")
    if config.channel_id is None:
        watch.enabled_at = None
    elif watch.channel_id != config.channel_id or watch.enabled_at is None:
        watch.enabled_at = datetime.now(timezone.utc)
    date_changed = watch.rollout_date != body.date
    watch.rollout_date = body.date
    watch.timezone = body.timezone
    watch.note = body.note.strip()
    watch.channel_id = config.channel_id
    watch.checkpoint_days = json.dumps(config.checkpoints)
    watch.send_correction = config.send_correction
    db.commit()
    if date_changed:
        refresh_bindings(db, {view.app.id})
    return _watch_view(db, body.app, body.source, body.version).compare(body.version, days)


@router.post("/events", status_code=201)
def create_event(body: EventIn, db: Session = Depends(get_db)):
    app = _app(db, body.app)
    event = ReleaseEvent(app_id=app.id, source=body.source, event_date=body.date,
                         kind=body.kind, title=body.title, note=body.note.strip())
    db.add(event)
    db.commit()
    return event_out(event)


@router.delete("/events/{event_id}", status_code=204)
def delete_event(event_id: int, app: str, db: Session = Depends(get_db)):
    event = db.query(ReleaseEvent).filter_by(id=event_id, app_id=_app(db, app).id).first()
    if event is None:
        raise HTTPException(404, "Event not found.")
    db.delete(event)
    db.commit()
    return Response(status_code=204)
