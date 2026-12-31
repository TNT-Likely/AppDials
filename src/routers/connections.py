"""连接的 CRUD 与「测试连接」。凭据脱敏回显、哨兵值更新。"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from appdials_providers import PROVIDERS, CollectContext

from ..database import get_db
from ..deps import get_current_admin, require_live_instance
from ..models import Connection, Target
from ..schemas import ConnectionIn, ConnectionOut, ConnectionPatch, TargetCheckIn, TestResultOut
from ..security import (
    decrypt_credentials,
    encrypt_credentials,
    mask_credentials,
    merge_credential_update,
)
from ..services.bindings import normalize_target, require_free_slot
from ..services.credentials import credentials_for
from ..services.dashboard.rebuild import refresh_bindings
from .apps import binding_lock

router = APIRouter(prefix="/api/connections", tags=["connections"],
                   dependencies=[Depends(get_current_admin)])


def _secret_keys(provider: str) -> set[str]:
    spec = PROVIDERS.get(provider)
    if spec is None:
        return set()
    return {f.key for f in spec.credential_fields if f.type in ("secret", "file")}


def _out(conn: Connection) -> ConnectionOut:
    creds = decrypt_credentials(conn.credentials_enc)
    return ConnectionOut(
        id=conn.id, provider=conn.provider, key=conn.key, name=conn.name,
        enabled=conn.enabled,
        credentials=mask_credentials(creds, _secret_keys(conn.provider)),
        last_test_at=conn.last_test_at, last_test_ok=conn.last_test_ok,
        last_test_error=conn.last_test_error,
    )


@router.get("", response_model=list[ConnectionOut])
def list_connections(db: Session = Depends(get_db)):
    return [_out(c) for c in db.query(Connection).order_by(Connection.id).all()]


@router.post("", response_model=ConnectionOut)
def create_connection(body: ConnectionIn, db: Session = Depends(get_db)):
    with binding_lock:
        return _create_connection(db, body)


def _create_connection(db: Session, body: ConnectionIn) -> ConnectionOut:
    if body.provider not in PROVIDERS:
        raise HTTPException(400, f"未知数据源 {body.provider}")
    dup = (db.query(Connection)
           .filter(Connection.provider == body.provider, Connection.key == body.key)
           .first())
    if dup:
        raise HTTPException(409, f"{body.provider}/{body.key} 已存在")
    conn = Connection(provider=body.provider, key=body.key, name=body.name,
                      credentials_enc=encrypt_credentials(
                          {k: v for k, v in body.credentials.items() if v}))
    db.add(conn)
    db.commit()

    from ..bootstrap import reconcile_collectors
    reconcile_collectors()   # 新连接要挂上它的 connection 级采集器
    from ..services import scheduler
    scheduler.reload()
    return _out(conn)


@router.patch("/{conn_id}", response_model=ConnectionOut)
def update_connection(conn_id: int, body: ConnectionPatch, db: Session = Depends(get_db)):
    with binding_lock:
        return _update_connection(db, conn_id, body)


def _update_connection(db: Session, conn_id: int, body: ConnectionPatch):
    conn = db.get(Connection, conn_id)
    if conn is None:
        raise HTTPException(404, "连接不存在")
    if body.name is not None:
        conn.name = body.name
    if body.enabled is not None:
        if body.enabled and not conn.enabled:
            for target in db.query(Target).filter_by(connection_id=conn_id, enabled=True):
                require_free_slot(db, conn, target.app_id, exclude=target.id, enabling_connection=True)
        conn.enabled = body.enabled
    if body.credentials is not None:
        old = decrypt_credentials(conn.credentials_enc)
        conn.credentials_enc = encrypt_credentials(
            merge_credential_update(old, body.credentials))
        # 凭据变了，旧的测试结论不再可信
        conn.last_test_ok = None
        conn.last_test_error = None
    conn.updated_at = datetime.now(timezone.utc)
    refresh_bindings(db, {t.app_id for t in conn.targets})
    if body.credentials is not None or body.enabled is not None:
        from ..services import scheduler
        scheduler.reload()
    return _out(conn)


@router.delete("/{conn_id}")
def delete_connection(conn_id: int, db: Session = Depends(get_db)):
    conn = db.get(Connection, conn_id)
    if conn is None:
        raise HTTPException(404, "连接不存在")
    affected = {t.app_id for t in conn.targets}
    db.delete(conn)   # target / collector_config 由外键级联
    refresh_bindings(db, affected)
    from ..services import scheduler
    scheduler.reload()
    return {"ok": True}


@router.post("/{conn_id}/test", response_model=TestResultOut, dependencies=[Depends(require_live_instance)])
def test_connection(conn_id: int, db: Session = Depends(get_db)):
    conn = db.get(Connection, conn_id)
    if conn is None:
        raise HTTPException(404, "连接不存在")
    spec = PROVIDERS.get(conn.provider)
    if spec is None or spec.test is None:
        raise HTTPException(400, "该数据源不支持测试")

    ctx = CollectContext(cred=credentials_for(conn), raw=None, state=None, log=None)  # type: ignore[arg-type]
    result = spec.test(ctx)

    conn.last_test_at = datetime.now(timezone.utc)
    conn.last_test_ok = result.ok
    conn.last_test_error = None if result.ok else result.message
    db.commit()
    return TestResultOut(ok=result.ok, message=result.message,
                         duration_ms=result.duration_ms, detail=result.detail)


@router.post("/{conn_id}/test-target", response_model=TestResultOut, dependencies=[Depends(require_live_instance)])
def test_target(conn_id: int, body: TargetCheckIn, db: Session = Depends(get_db)):
    conn = db.get(Connection, conn_id)
    if conn is None or not conn.enabled:
        raise HTTPException(404, "Choose an active connection.")
    spec = PROVIDERS.get(conn.provider)
    if spec is None or spec.test is None:
        raise HTTPException(400, "This platform does not support connection tests.")
    identifier = normalize_target(conn.provider, body.external_id)
    cred = credentials_for(conn)
    db.commit()
    ctx = CollectContext(cred=cred, raw=None, state=None, log=None,  # type: ignore[arg-type]
                         external_id=identifier)
    result = spec.test(ctx)
    return TestResultOut(ok=result.ok, message=result.message, duration_ms=result.duration_ms,
                         detail={"external_id": identifier, **result.detail})
