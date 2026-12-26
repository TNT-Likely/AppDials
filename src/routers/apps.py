"""App 与 Target 的 CRUD。"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_admin
from ..models import App, Connection, Target
from ..services.dashboard.rebuild import refresh_bindings
from ..schemas import AppIn, AppOut, AppPatch, TargetIn, TargetOut

router = APIRouter(prefix="/api/apps", tags=["apps"],
                   dependencies=[Depends(get_current_admin)])


def _target_out(t: Target) -> TargetOut:
    return TargetOut(id=t.id, connection_id=t.connection_id,
                     provider=t.connection.provider, connection_name=t.connection.name,
                     external_id=t.external_id, config=json.loads(t.config or "{}"),
                     enabled=t.enabled)


def _out(app: App) -> AppOut:
    return AppOut(id=app.id, key=app.key, name=app.name, icon=app.icon,
                  sort=app.sort, enabled=app.enabled,
                  targets=[_target_out(t) for t in app.targets])


@router.get("", response_model=list[AppOut])
def list_apps(db: Session = Depends(get_db)):
    return [_out(a) for a in db.query(App).order_by(App.sort, App.id).all()]


@router.post("", response_model=AppOut)
def create_app(body: AppIn, db: Session = Depends(get_db)):
    if db.query(App).filter(App.key == body.key).first():
        raise HTTPException(409, f"App key「{body.key}」已存在")
    app = App(key=body.key, name=body.name, icon=body.icon)
    db.add(app)
    db.commit()
    return _out(app)


@router.patch("/{app_id}", response_model=AppOut)
def update_app(app_id: int, body: AppPatch, db: Session = Depends(get_db)):
    app = db.get(App, app_id)
    if app is None:
        raise HTTPException(404, "App 不存在")
    for field in ("name", "icon", "sort", "enabled"):
        value = getattr(body, field)
        if value is not None:
            setattr(app, field, value)
    refresh_bindings(db, {app.id})
    return _out(app)


@router.delete("/{app_id}")
def delete_app(app_id: int, db: Session = Depends(get_db)):
    app = db.get(App, app_id)
    if app is None:
        raise HTTPException(404, "App 不存在")
    db.delete(app)   # target / board_payload / series(app 级) 级联
    db.commit()
    from ..services import scheduler
    scheduler.reload()
    return {"ok": True}


@router.post("/{app_id}/targets", response_model=AppOut)
def add_target(app_id: int, body: TargetIn, db: Session = Depends(get_db)):
    app = db.get(App, app_id)
    if app is None:
        raise HTTPException(404, "App 不存在")
    conn = db.get(Connection, body.connection_id)
    if conn is None:
        raise HTTPException(404, "连接不存在")
    dup = (db.query(Target)
           .filter(Target.connection_id == conn.id,
                   Target.external_id == body.external_id).first())
    if dup:
        raise HTTPException(409, "该连接下已有同名 target")
    db.add(Target(app_id=app.id, connection_id=conn.id, external_id=body.external_id,
                  config=json.dumps(body.config) if body.config else None))
    refresh_bindings(db, {app.id})

    from ..bootstrap import reconcile_collectors
    reconcile_collectors()   # 新 target 要挂上它的 target 级采集器
    from ..services import scheduler
    scheduler.reload()
    db.refresh(app)
    return _out(app)


@router.delete("/targets/{target_id}")
def delete_target(target_id: int, db: Session = Depends(get_db)):
    target = db.get(Target, target_id)
    if target is None:
        raise HTTPException(404, "target 不存在")
    db.delete(target)
    refresh_bindings(db, {target.app_id})
    from ..services import scheduler
    scheduler.reload()
    return {"ok": True}
