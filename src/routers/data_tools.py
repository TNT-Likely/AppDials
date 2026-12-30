"""Authenticated repair plans, collector runs and per-app data exports."""

from __future__ import annotations

from calendar import monthrange
from datetime import date
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from appdials_providers.apple import collectors as apple

from ..bootstrap import purge_legacy_baselines
from ..config import get_settings
from ..database import get_db
from ..deps import get_current_admin
from ..models import App, CollectorConfig, Connection, Run, Series, Setting, Target
from ..services import runner
from ..services.dashboard.reader import StateReader
from ..services.dashboard.rebuild import rebuild_all
from ..services.data_export import encode_rows, export_rows
from ..services.stores import FsRawStore
from .boards import _resolve_app
from .runs import _out

router = APIRouter(prefix="/api/data", tags=["data"], dependencies=[Depends(get_current_admin)])


@router.get("/export")
def export_data(start: date, end: date, app: str = Query(min_length=1),
                dataset: Literal["daily", "products"] = "daily",
                format: Literal["csv", "json"] = "csv", db: Session = Depends(get_db)):
    if end < start:
        raise HTTPException(400, "The end date precedes the start date.")
    # Hold a consistent SQLite snapshot while joining feeds, not while downloading.
    db.execute(text("BEGIN"))
    reader = StateReader(db, _resolve_app(db, app))
    if dataset == "products" and not reader.apple_id:
        raise HTTPException(400, "Product exports require an App Store connection.")
    columns, rows = export_rows(reader, start, end, dataset)
    db.commit()
    filename = quote(f"{app}-{dataset}-{start}-{end}.{format}", safe="")
    return StreamingResponse(encode_rows(columns, rows, format),
                             media_type="text/csv" if format == "csv" else "application/json",
                             headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
                                      "Cache-Control": "no-store"})


def _apple_target(db: Session, app: App) -> Target:
    # Match the dashboard's choice when an older installation has multiple bindings.
    target = (db.query(Target).join(Connection)
              .filter(Target.app_id == app.id, Target.enabled.is_(True),
                      Connection.provider == "apple", Connection.enabled.is_(True))
              .order_by(Target.id).first())
    if target is None:
        raise HTTPException(404, "No active App Store connection.")
    return target


def _binding(target: Target) -> str:
    # A removed binding may be replaced with another that reuses its SQLite id.
    return f"{target.id}:{target.created_at.isoformat()}:{target.external_id}"


def _sales_status(db: Session, app: App, target: Target, dates) -> dict[date, str]:
    days = StateReader(db, app).conn("apple", "sales_daily", {}).get("days", {})
    raw = FsRawStore(get_settings().raw_dir / "apple" / target.connection.key)
    today = apple.today_utc()
    return {day: apple.sales_day_status(day, today, days, raw) for day in dates}


def _has_analytics(target: Target) -> bool:
    base = get_settings().raw_dir / "apple" / target.connection.key / target.external_id
    return any(next((base / name).rglob("*.csv"), None) is not None
               for name in ("analytics", "analytics-weekly", "analytics-monthly"))


@router.get("/repair")
def preview(app: str = Query(min_length=1), month: date | None = None, db: Session = Depends(get_db)):
    selected = _resolve_app(db, app)
    target = _apple_target(db, selected)
    month = (month or apple.today_utc()).replace(day=1)
    length = monthrange(month.year, month.month)[1]
    days = _sales_status(db, selected, target, (month.replace(day=i + 1) for i in range(length)))
    latest = (db.query(Run).filter(
        Run.connection_id == target.connection_id,
        ((Run.collector_key == "apple.sales") & (Run.trigger == "backfill")) |
        ((Run.collector_key == "apple.analytics") & (Run.target_id == target.id) & (Run.trigger == "replay")),
    ).order_by(Run.id.desc()).first())
    return {
        "binding": _binding(target), "connection": target.connection.name, "month": month,
        "days": {day.isoformat(): status for day, status in days.items()},
        "has_analytics": _has_analytics(target), "sample": Setting.is_sample(db),
        "latest": _out(latest) if latest else None,
    }


class Repair(BaseModel):
    app: str = Field(min_length=1)
    binding: str
    source: Literal["sales", "analytics"]
    days: dict[date, Literal["local", "download"]] = Field(default_factory=dict, max_length=31)


@router.post("/repair", status_code=202)
def repair(body: Repair, background: BackgroundTasks, db: Session = Depends(get_db)):
    # Recheck the chosen dates and reserve the run under the same write lock.
    db.execute(text("BEGIN IMMEDIATE"))
    app = _resolve_app(db, body.app)
    target = _apple_target(db, app)
    if body.binding != _binding(target):
        raise HTTPException(409, "The App Store binding changed. Refresh the preview.")
    replay = body.source == "analytics"
    if replay:
        if body.days:
            raise HTTPException(400, "Analytics replay uses all complete files for this app.")
        if not _has_analytics(target):
            raise HTTPException(409, "No saved Analytics files for this app.")
        config = db.query(CollectorConfig).filter_by(collector_key="apple.analytics", target_id=target.id).first()
    else:
        if not body.days:
            raise HTTPException(400, "Select at least one missing sales report.")
        if Setting.is_sample(db) and "download" in body.days.values():
            raise HTTPException(403, "Platform requests are disabled in sample instances.")
        if body.days != _sales_status(db, app, target, body.days):
            raise HTTPException(409, "Report availability changed. Refresh the preview.")
        config = db.query(CollectorConfig).filter_by(
            collector_key="apple.sales", connection_id=target.connection_id).first()
    if config is None:
        raise HTTPException(409, "The collector is unavailable.")
    run_id, task = runner.prepare(db, config.id, "replay" if replay else "backfill",
                                  offline_replay=replay, sales_selection=body.days or None)
    if task:
        background.add_task(task)
    return {"run_id": run_id}


@router.post("/purge-legacy")
def purge_legacy(background: BackgroundTasks, db: Session = Depends(get_db)):
    deleted_keys = [
        row[0]
        for row in db.query(Series.key).filter(Series.key.like("%:baseline")).order_by(Series.key).all()
    ]
    targets = (
        db.query(Target)
        .join(Connection)
        .join(App)
        .filter(
            Target.enabled.is_(True),
            Connection.provider == "apple",
            Connection.enabled.is_(True),
            App.enabled.is_(True),
        )
        .order_by(Target.id)
        .all()
    )
    config_ids: list[int] = []
    for target in targets:
        if not _has_analytics(target):
            continue
        config = (
            db.query(CollectorConfig)
            .filter_by(collector_key="apple.analytics", target_id=target.id)
            .first()
        )
        if config is not None:
            config_ids.append(config.id)
    # 结束隐式读事务，避免与独立 session_scope() / BEGIN IMMEDIATE 冲突。
    db.rollback()

    purged_count = purge_legacy_baselines(rebuild=False)

    run_ids: list[int] = []
    for config_id in config_ids:
        db.execute(text("BEGIN IMMEDIATE"))
        run_id, task = runner.prepare(db, config_id, "replay", offline_replay=True)
        run_ids.append(run_id)
        if task:
            background.add_task(task)

    rebuilt_apps = rebuild_all()
    return {
        "purged_baselines": purged_count,
        "deleted_keys": deleted_keys if purged_count else [],
        "rebuilt_apps": rebuilt_apps,
        "replay_run_ids": run_ids,
    }
