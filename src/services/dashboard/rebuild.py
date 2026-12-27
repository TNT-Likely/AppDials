"""看板载荷的重建与落库。采集成功后由 runner 触发；CLI 的 rebuild 也走这里。"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from threading import RLock

from ...database import SessionLocal
from ...models import App, BoardPayload, CollectorConfig, Target
from .build import build
from .reader import StateReader
from .slices import SLICE_VERSION, slice_payload

logger = logging.getLogger("appdials.dashboard")


_build_lock = RLock()


def rebuild_app(db, app: App, *, as_of: date | None = None) -> dict:
    # 同一个应用可能被多个采集器同时更新，旧视图不能在新视图之后提交。
    with _build_lock:
        db.refresh(app)
        return _build_app(db, app, as_of=as_of)


def current_meta(db, app: App) -> BoardPayload | None:
    """The app's meta slice, rebuilt first if it is missing, outdated or from an older build.

    Every board and the All apps page read through here, so an app's numbers are
    refreshed once a day on first use instead of on a timer. Returns None for an
    app without any binding: there is nothing to build yet.
    """
    row = db.query(BoardPayload).filter_by(app_id=app.id, board_key="meta").first()
    if row is None and not db.query(Target).filter_by(app_id=app.id).first():
        return None
    if (row is None or json.loads(row.payload).get("slice_version") != SLICE_VERSION
            or row.built_at.date() < datetime.now(timezone.utc).date()):
        rebuild_app(db, app)
        row = db.query(BoardPayload).filter_by(app_id=app.id, board_key="meta").one()
    return row


def refresh_bindings(db, app_ids: set[int]) -> None:
    """配置和旧分片在同一事务失效。重建失败时下次读取可重试。"""
    with _build_lock:
        db.query(BoardPayload).filter(BoardPayload.app_id.in_(app_ids)).delete(
            synchronize_session=False)
        db.commit()
        for app in db.query(App).filter(App.id.in_(app_ids), App.enabled.is_(True)):
            try:
                rebuild_app(db, app)
            except Exception:
                db.rollback()
                logger.exception("更新绑定后看板重建失败：%s", app.key)


def _build_app(db, app: App, *, as_of: date | None = None) -> dict:
    """构建 + 分片 + 落库，返回完整载荷（verify-migration 复用）。"""
    full = build(StateReader(db, app), as_of=as_of)
    now = datetime.now(timezone.utc)
    for board_key, payload in slice_payload(full).items():
        row = (db.query(BoardPayload)
               .filter(BoardPayload.app_id == app.id,
                       BoardPayload.board_key == board_key).first())
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        if row is None:
            db.add(BoardPayload(app_id=app.id, board_key=board_key,
                                payload=text, built_at=now))
        else:
            row.payload = text
            row.built_at = now
    db.commit()
    return full


def rebuild_all(*, as_of: date | None = None) -> int:
    with SessionLocal() as db:
        apps = db.query(App).filter(App.enabled.is_(True)).all()
        for app in apps:
            rebuild_app(db, app, as_of=as_of)
            logger.info("看板已重建：%s（%d 个分片）", app.key, len(
                db.query(BoardPayload).filter(BoardPayload.app_id == app.id).all()))
        return len(apps)


def rebuild_affected(config_id: int) -> None:
    """按采集器作用域找出受影响的 App 重建。

    connection 级采集器（如 apple.sales）的数据覆盖该连接下全部 App；
    target 级只影响它挂着的那一个。
    """
    with SessionLocal() as db:
        config = db.get(CollectorConfig, config_id)
        if config is None:
            return
        if config.target_id:
            target = db.get(Target, config.target_id)
            apps = [target.app] if target else []
        else:
            rows = (db.query(Target)
                    .filter(Target.connection_id == config.connection_id).all())
            seen: dict[int, App] = {}
            for t in rows:
                seen[t.app_id] = t.app
            apps = list(seen.values())
        errors = []
        for app in apps:
            if app.enabled:
                try:
                    rebuild_app(db, app)
                except Exception as exc:
                    db.rollback()
                    errors.append(exc)
        if errors:
            raise ExceptionGroup("部分应用看板重建失败", errors)
