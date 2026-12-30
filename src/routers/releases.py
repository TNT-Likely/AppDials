"""Authenticated release observations and local timeline edits."""

from __future__ import annotations

import json
from datetime import date as Date
from datetime import datetime, timezone
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import AliasChoices, BaseModel, Field, StringConstraints, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import _paths  # noqa: F401
from appdials_providers import CollectContext, MissingCredential
from appdials_providers._http import PermissionDenied
from appdials_providers.apple import actions as apple_actions

from ..config import get_settings
from ..database import get_db
from ..deps import get_current_admin
from ..models import App, Connection, NotifyChannel, ReleaseEvent, ReleaseWatch, Setting, Target
from ..services.credentials import credentials_for
from ..services.dashboard.rebuild import refresh_bindings
from ..services.releases import CHECKPOINTS, ReleaseObservations, event_out
from ..services.stores import DbStateStore, FsRawStore, ProviderRunLogger

router = APIRouter(prefix="/api/releases", tags=["releases"],
                   dependencies=[Depends(get_current_admin)])

Source = Literal["ios", "play"]
Checkpoint = Literal[1, 3, 7, 14]
Version = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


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


def _find_version_row(versions_state: dict, version: str) -> dict | None:
    apps = (versions_state or {}).get("apps") or {}
    all_rows = [row for items in apps.values() if isinstance(items, list)
                for row in items if isinstance(row, dict)]
    has_ios = any(row.get("platform") == "IOS" for row in all_rows)
    matches = [
        row for row in all_rows
        if row.get("version") == version and (not has_ios or row.get("platform") in ("IOS", None))
    ]
    if not matches:
        return None
    for row in matches:
        pr = row.get("phased_release")
        if isinstance(pr, dict) and pr.get("id"):
            return row
    return matches[0]


def _permission_detail(exc: PermissionDenied, fallback: str) -> str:
    msg = str(exc).strip()
    if not msg or msg.startswith("HTTP 403"):
        return fallback
    return msg[:500]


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


class PhasedReleaseIn(BaseModel):
    app: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] = Field(
        validation_alias=AliasChoices("app", "app_key")
    )
    version: Version
    action: Literal["PAUSE", "RESUME", "COMPLETE"]
    days: Checkpoint = 7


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


@router.post("/phased-release")
def control_phased_release(
    body: PhasedReleaseIn,
    days: int | None = Query(default=None),
    db: Session = Depends(get_db),
):
    window = days if days is not None else body.days
    if window not in CHECKPOINTS:
        raise HTTPException(422, "Choose 1, 3, 7 or 14 days.")
    if Setting.is_sample(db):
        raise HTTPException(403, "Phased release controls are disabled in sample instances.")

    app = _app(db, body.app)
    target = (
        db.query(Target)
        .join(Connection)
        .filter(
            Target.app_id == app.id,
            Target.enabled.is_(True),
            Connection.provider == "apple",
            Connection.enabled.is_(True),
        )
        .order_by(Target.id)
        .first()
    )
    if target is None:
        raise HTTPException(404, "No active App Store connection.")

    conn = target.connection
    app_id = app.id
    app_key = app.key
    external_id = target.external_id
    state_store = DbStateStore(f"apple:{conn.key}:{external_id}", app_id=app_id)
    versions_state = state_store.load("versions", {})
    version_row = _find_version_row(versions_state, body.version)
    if version_row is None:
        raise HTTPException(404, "Release version not found.")

    prev_pr = version_row.get("phased_release")
    if not isinstance(prev_pr, dict) or not prev_pr.get("id"):
        raise HTTPException(409, "This version does not have an active App Store phased release.")
    pr_id = str(prev_pr["id"])

    settings = get_settings()
    ctx = CollectContext(
        cred=credentials_for(conn),
        raw=FsRawStore(settings.raw_dir / f"apple/{conn.key}/{external_id}"),
        state=state_store,
        conn_state=DbStateStore(f"apple:{conn.key}"),
        log=ProviderRunLogger(),
        external_id=external_id,
        options={"app_name": app_key},
    )
    # Release any SQLite read transaction before calling App Store Connect.
    db.commit()

    try:
        updated_pr = apple_actions.update_phased_release(ctx, pr_id, body.action)
    except PermissionDenied as exc:
        raise HTTPException(
            403,
            _permission_detail(
                exc,
                "App Store Connect API key lacks permission to manage phased releases. "
                "Ensure the key has App Manager or Admin role.",
            ),
        ) from exc
    except MissingCredential as exc:
        raise HTTPException(400, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(502, f"App Store phased release update failed: {str(exc)[:400]}") from exc

    merged_pr = {
        "id": updated_pr.get("id") or pr_id,
        "state": updated_pr.get("state") or prev_pr.get("state"),
        "start_date": (
            updated_pr["start_date"]
            if updated_pr.get("start_date") is not None
            else prev_pr.get("start_date")
        ),
        "current_day": (
            updated_pr["current_day"]
            if updated_pr.get("current_day") is not None
            else prev_pr.get("current_day")
        ),
        "pause_duration": (
            updated_pr["pause_duration"]
            if updated_pr.get("pause_duration") is not None
            else prev_pr.get("pause_duration")
        ),
    }

    latest_versions = state_store.load("versions", {})
    if not isinstance(latest_versions, dict):
        latest_versions = versions_state if isinstance(versions_state, dict) else {}
    target_row = _find_version_row(latest_versions, body.version)
    if target_row is not None:
        target_row["phased_release"] = merged_pr
        state_store.save("versions", latest_versions)

    db.expire_all()
    refresh_bindings(db, {app_id})

    refreshed_app = db.get(App, app_id)
    if refreshed_app is not None and refreshed_app.enabled:
        view = ReleaseObservations(db, refreshed_app, "ios")
        if view.observed(body.version) is not None:
            return view.compare(body.version, window)
    return {"ok": True, "version": body.version, "phased_release": merged_pr}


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
