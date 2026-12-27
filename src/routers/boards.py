"""看板数据：meta（每页都要的壳数据）+ 按板分片。

体积问题的解法就在这：旧 data.json 一次下发 1.28MB 且随历史线性涨，
现在打开哪个板只拉哪个板的载荷（最大的留存 Cohort 也只有 ~450KB，
且只有点开那一页才会取）。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_admin
from ..models import App, BoardPayload, Target
from ..services.dashboard.build import _reviews
from ..services.dashboard.reader import StateReader
from ..services.dashboard.rebuild import rebuild_app
from ..services.dashboard.slices import BOARD_KEYS, SLICE_VERSION

router = APIRouter(prefix="/api/boards", tags=["boards"],
                   dependencies=[Depends(get_current_admin)])


def _resolve_app(db: Session, app_key: str | None) -> App:
    q = db.query(App).filter(App.enabled.is_(True))
    app = (q.filter(App.key == app_key).first() if app_key
           else q.order_by(App.sort, App.id).first())
    if app is None:
        raise HTTPException(404, "还没有配置任何 App" if not app_key
                            else f"App「{app_key}」不存在")
    return app


def _meta(db: Session, app: App) -> BoardPayload | None:
    row = db.query(BoardPayload).filter_by(app_id=app.id, board_key="meta").first()
    if row is None and not db.query(Target).filter_by(app_id=app.id).first():
        return None
    # 升级或导入旧归档时，必须先重新按绑定筛选，不能直接发旧的全账号快照。
    if (row is None or json.loads(row.payload).get("slice_version") != SLICE_VERSION
            or row.built_at.date() < datetime.now(timezone.utc).date()):
        rebuild_app(db, app)
        row = db.query(BoardPayload).filter_by(app_id=app.id, board_key="meta").one()
    return row


@router.get("/apps")
def list_board_apps(db: Session = Depends(get_db)):
    apps = (db.query(App).filter(App.enabled.is_(True))
            .order_by(App.sort, App.id).all())
    result = []
    for app in apps:
        meta = _meta(db, app)
        info = json.loads(meta.payload) if meta else {}
        result.append({"key": app.key, "name": app.name, "icon": app.icon,
                       "built_at": meta.built_at.isoformat() if meta else None,
                       "app": info.get("app"),
                       "summary": {k: v for k, v in info.get("summary", {}).items() if k != "low"},
                       "pending": (info.get("reviews") or {}).get("pending_count", 0)})
    return result


@router.get("/reputation/pending")
def pending_reviews(app: str, offset: int = Query(0, ge=0),
                    limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    result = _reviews(StateReader(db, _resolve_app(db, app)), offset=offset, limit=limit)
    return {"items": result["pending"], "total": result["pending_count"]}


@router.get("/{board_key}")
def get_board(board_key: str, app: str | None = None, db: Session = Depends(get_db),
              include_meta: bool = False):
    if board_key != "meta" and board_key not in BOARD_KEYS:
        raise HTTPException(404, f"未知看板 {board_key}")
    selected = _resolve_app(db, app)
    meta = _meta(db, selected)
    row = meta if board_key == "meta" else (db.query(BoardPayload)
           .filter(BoardPayload.app_id == selected.id,
                   BoardPayload.board_key == board_key).first())
    if row is None:
        # 有 App 没载荷 = 还没采集过。前端据 428 显示引导而不是报错
        raise HTTPException(428, "还没有数据——先在「采集器」页跑一次采集")
    if include_meta and board_key != "meta":
        # 同一条查询取回两块，避免在两次请求之间恰好发生重建。
        payloads = dict(db.query(BoardPayload.board_key, BoardPayload.payload).filter(
            BoardPayload.app_id == selected.id, BoardPayload.board_key.in_(("meta", board_key))).all())
        if len(payloads) != 2:
            raise HTTPException(428, "看板更新中")
        return {**json.loads(payloads["meta"]), **json.loads(payloads[board_key])}
    # payload 已是 JSON 文本，直接回传省一次反序列化
    return Response(content=row.payload, media_type="application/json",
                    headers={"X-Built-At": row.built_at.isoformat(), "Cache-Control": "no-store"})
