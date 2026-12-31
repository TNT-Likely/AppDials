"""Authenticated freshness checks, repair plans and per-app data exports."""

from __future__ import annotations

from calendar import monthrange
from datetime import date
from typing import Literal
from urllib.parse import quote
import csv

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from appdials_providers.apple import collectors as apple

from ..bootstrap import purge_legacy_baselines
from ..config import get_settings
from ..database import get_db
from ..deps import get_current_admin, require_live_instance
from ..models import App, CollectorConfig, Connection, Run, Series, Setting, Target
from ..services import runner
from ..services.data_catalog import FRESHNESS_COLLECTORS, app_collectors, dataset_rows, load_catalog
from ..services.dashboard.reader import StateReader
from ..services.dashboard.rebuild import rebuild_all
from ..services.data_export import encode_rows, export_rows
from ..services.data_import import IMPORTS, MAX_BYTES, parse_report, save_report, supports_import
from ..services.stores import FsRawStore
from .boards import _resolve_app
from .runs import _out

router = APIRouter(prefix="/api/data", tags=["data"], dependencies=[Depends(get_current_admin)])


@router.post("/refresh", status_code=202, dependencies=[Depends(require_live_instance)])
def refresh_freshness(background: BackgroundTasks, app: str = Query(min_length=1),
                      collector: str | None = None,
                      db: Session = Depends(get_db)):
    db.execute(text("BEGIN IMMEDIATE"))
    selected = _resolve_app(db, app)
    keys = (collector,) if collector else FRESHNESS_COLLECTORS
    ids = [config.id for config in app_collectors(db, selected)
           if config.enabled and config.collector_key in keys]
    if not ids:
        raise HTTPException(409, "当前应用没有已启用的数据采集器。")
    runs = runner.prepare_refresh(db, ids)
    for _, task in runs:
        if task:
            background.add_task(task)
    return {"run_ids": [run_id for run_id, _ in runs]}


@router.get("/catalog")
def catalog(app: str = Query(min_length=1), db: Session = Depends(get_db)):
    selected = _resolve_app(db, app)
    return {"datasets": [info for info, _ in load_catalog(db, selected)]}


@router.get("/catalog/records")
def catalog_records(app: str, dataset: str, offset: int = Query(0, ge=0),
                    limit: int = Query(30, ge=1, le=100),
                    format: Literal["csv", "json"] | None = None, db: Session = Depends(get_db)):
    selected = _resolve_app(db, app)
    parts = next((parts for info, parts in load_catalog(db, selected) if info["id"] == dataset), None)
    if parts is None:
        raise HTTPException(404, "Data set not found for this app.")
    rows = dataset_rows(parts)
    columns = list(dict.fromkeys(key for row in rows for key in row))
    if not format:
        return {"columns": columns, "rows": rows[offset:offset + limit], "total": len(rows)}
    filename = quote(f"{app}-{dataset}-{date.today().isoformat()}.{format}", safe="")
    output = ({field: row.get(field) for field in columns} for row in rows)
    return StreamingResponse(
        encode_rows(columns, output, format),
        media_type="text/csv" if format == "csv" else "application/json",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}", "Cache-Control": "no-store"},
    )


@router.post("/catalog/import")
def catalog_import(file: UploadFile, app: str, dataset: str, preview: bool = True,
                   db: Session = Depends(get_db)):
    if dataset not in IMPORTS:
        raise HTTPException(404, "Unknown import data set.")
    if not preview:
        db.execute(text("BEGIN IMMEDIATE"))
    selected = _resolve_app(db, app)
    if not supports_import(StateReader(db, selected), dataset):
        raise HTTPException(409, "请先给当前应用接入对应平台。")
    try:
        rows = parse_report(dataset, file.file.read(MAX_BYTES + 1), file.filename or "")
        total = len(rows) if preview else save_report(db, selected, dataset, rows)
    except (ValueError, csv.Error) as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"rows": len(rows), "total": total, "preview": preview,
            "from": min(row["date"] for row in rows), "through": max(row["date"] for row in rows)}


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
