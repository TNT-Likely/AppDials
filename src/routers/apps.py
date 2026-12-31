"""App 与 Target 的 CRUD。"""

from __future__ import annotations

import json
import re
from threading import RLock

from fastapi import APIRouter, Depends, HTTPException
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_admin
from ..models import App, CollectorConfig, Connection, Target
from ..services.bindings import normalize_target, require_free_slot
from ..services.dashboard.rebuild import refresh_bindings
from ..schemas import (AppIn, AppOut, AppPatch, GitHubPackageBinding, GitHubPackageBindings,
                       GuidedSetupIn, GuidedSetupOut, TargetIn, TargetOut, TargetPatch)

router = APIRouter(prefix="/api/apps", tags=["apps"],
                   dependencies=[Depends(get_current_admin)])
binding_lock = RLock()
_PACKAGES = TypeAdapter(GitHubPackageBindings)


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
    with binding_lock:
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
    with binding_lock:
        app = db.get(App, app_id)
        if app is None:
            raise HTTPException(404, "App 不存在")
        conn = db.get(Connection, body.connection_id)
        if conn is None:
            raise HTTPException(404, "连接不存在")
        _add_target(db, app, conn, normalize_target(conn.provider, body.external_id), body.config)
    return _out(app)


def _find_target(db: Session, conn: Connection, external_id: str) -> Target | None:
    query = db.query(Target).filter_by(connection_id=conn.id)
    if conn.provider == "github":
        from sqlalchemy import func
        return query.filter(func.lower(Target.external_id) == external_id.lower()).first()
    return query.filter_by(external_id=external_id).first()


def _add_target(db: Session, app: App, conn: Connection, external_id: str, config: dict) -> Target:
    if _find_target(db, conn, external_id):
        raise HTTPException(409, "This identifier is already linked. Choose its app or unlink it first.")
    require_free_slot(db, conn, app.id)
    if "packages" in config:
        try:
            config = _package_config(conn.provider, config, _PACKAGES.validate_python(config["packages"]))
        except ValidationError:
            raise HTTPException(422, "GitHub Packages requires up to five valid package bindings.") from None
    target = Target(app_id=app.id, connection_id=conn.id, external_id=external_id,
                    config=json.dumps(config) if config else None)
    db.add(target)
    refresh_bindings(db, {app.id})
    _reload_collectors()
    db.refresh(app)
    return target


def _package_config(provider: str, config: dict, packages: list[GitHubPackageBinding]) -> dict:
    if provider != "github":
        raise HTTPException(400, "GitHub package settings apply to a GitHub repository.")
    config = dict(config)
    unique = {(item.type, item.owner_type, item.name): item.model_dump() for item in packages}
    if unique:
        config["packages"] = list(unique.values())
    else:
        config.pop("packages", None)
    return config


def _reload_collectors() -> None:
    from ..bootstrap import reconcile_collectors
    from ..services import scheduler
    reconcile_collectors()
    scheduler.reload()


@router.post("/setup", response_model=GuidedSetupOut)
def setup_target(body: GuidedSetupIn, db: Session = Depends(get_db)):
    """Bind a validated platform ID. Identical retries reuse the same app and target."""
    with binding_lock:
        conn = db.get(Connection, body.connection_id)
        if conn is None or not conn.enabled:
            raise HTTPException(404, "Choose an active connection.")
        external_id = normalize_target(conn.provider, body.external_id)
        target = _find_target(db, conn, external_id)
        app = _setup_app(db, body, target)
        if target is not None:
            if target.app_id != app.id:
                raise HTTPException(409, "This identifier is already linked to another app.")
            if not target.enabled:
                raise HTTPException(409, "This target is paused. Resume it in Apps.")
            # Recover if reconciliation did not finish after a previous request.
            _reload_collectors()
        else:
            config = {}
            if conn.provider == "apple":
                config["create_analytics_requests"] = body.config.get("create_analytics_requests") is True
            target = _add_target(db, app, conn, external_id, config)
        return GuidedSetupOut(app=_out(app), target=_target_out(target))


def _setup_app(db: Session, body: GuidedSetupIn, target: Target | None) -> App:
    if body.app_id is not None:
        app = db.get(App, body.app_id)
        if app is None or not app.enabled:
            raise HTTPException(404, "Choose an active app.")
        return app

    key, name = body.app_key.strip(), body.app_name.strip()
    if not name or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", key):
        raise HTTPException(400, "Enter a display name and a key with lowercase letters, digits and hyphens.")
    app = db.query(App).filter_by(key=key).first()
    if app is None:
        if target is not None:
            raise HTTPException(409, "This identifier is already linked. Choose its existing app.")
        app = App(key=key, name=name)
        db.add(app)
        db.flush()
        return app
    if app.enabled and target is not None and target.app_id == app.id and app.name == name:
        return app
    raise HTTPException(409, "This app key already exists. Choose the existing app or use a different key.")


@router.patch("/targets/{target_id}", response_model=AppOut)
def update_target(target_id: int, body: TargetPatch, db: Session = Depends(get_db)):
    with binding_lock:
        target = db.get(Target, target_id)
        if target is None:
            raise HTTPException(404, "target 不存在")
        if body.enabled is True and not target.enabled:
            require_free_slot(db, target.connection, target.app_id, exclude=target.id)
        if body.enabled is not None:
            target.enabled = body.enabled
        if body.create_analytics_requests is not None:
            if target.connection.provider != "apple":
                raise HTTPException(400, "Analytics report request settings apply to App Store Connect.")
            config = json.loads(target.config or "{}")
            config["create_analytics_requests"] = body.create_analytics_requests
            target.config = json.dumps(config)
            collector = db.query(CollectorConfig).filter_by(
                target_id=target.id, collector_key="apple.analytics",
            ).first()
            if collector is not None:
                options = json.loads(collector.options or "{}")
                options["create_analytics_requests"] = body.create_analytics_requests
                collector.options = json.dumps(options)
        if body.github_packages is not None:
            current = json.loads(target.config or "{}")
            target.config = json.dumps(_package_config(target.connection.provider, current, body.github_packages))
        app = target.app
        refresh_bindings(db, {app.id})
        _reload_collectors()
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
