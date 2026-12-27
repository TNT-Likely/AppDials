"""采集器清单、调度配置、立即运行。"""

from __future__ import annotations

import json

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from appdials_providers import COLLECTORS

from ..database import get_db
from ..deps import get_current_admin, require_live_instance
from ..models import CollectorConfig, Connection, Run, Target
from ..schemas import CollectorConfigOut, CollectorConfigPatch

router = APIRouter(prefix="/api/collectors", tags=["collectors"],
                   dependencies=[Depends(get_current_admin)])


def _scope_label(db: Session, config: CollectorConfig) -> str:
    if config.target_id:
        t = db.get(Target, config.target_id)
        return f"{t.app.name} · {t.external_id}" if t else "?"
    c = db.get(Connection, config.connection_id)
    return c.name if c else "?"


@router.get("", response_model=list[CollectorConfigOut])
def list_collectors(db: Session = Depends(get_db), target_id: int | None = None):
    from ..services import scheduler
    next_map = scheduler.next_runs()
    out = []
    configs = db.query(CollectorConfig)
    if target_id is not None:
        selected = db.get(Target, target_id)
        if selected is None:
            raise HTTPException(404, "Target not found.")
        configs = configs.filter(or_(
            CollectorConfig.target_id == target_id,
            and_(CollectorConfig.target_id.is_(None), CollectorConfig.connection_id == selected.connection_id),
        ))
    for config in configs.order_by(CollectorConfig.collector_key).all():
        spec = COLLECTORS.get(config.collector_key)
        if spec is None:
            continue
        target = db.get(Target, config.target_id) if config.target_id else None
        conn_id = target.connection_id if target else config.connection_id
        last = (db.query(Run)
                .filter(Run.collector_key == config.collector_key,
                        Run.connection_id == conn_id,
                        Run.target_id == config.target_id)
                .order_by(Run.id.desc()).first())
        out.append(CollectorConfigOut(
            id=config.id, collector_key=config.collector_key, provider=spec.provider,
            name=spec.name, scope_label=_scope_label(db, config),
            cron=config.cron, effective_cron=config.cron or spec.default_cron,
            enabled=config.enabled,
            next_run_at=next_map.get(config.id),
            last_run_id=last.id if last else None,
            last_run_at=last.started_at if last else None,
            last_status=last.status if last else None,
            last_fetched=last.fetched if last else None,
            last_error=last.error if last else None,
            last_rebuild_status=last.rebuild_status if last else None,
            last_stats=json.loads(last.stats) if last and last.stats else {},
        ))
    return out


@router.patch("/{config_id}", response_model=dict)
def update_collector(config_id: int, body: CollectorConfigPatch,
                     db: Session = Depends(get_db)):
    config = db.get(CollectorConfig, config_id)
    if config is None:
        raise HTTPException(404, "采集器配置不存在")
    if body.cron is not None:
        cron = body.cron.strip()
        if cron and len(cron.split()) != 5:
            raise HTTPException(400, "cron 必须是 5 段（分 时 日 月 周）")
        config.cron = cron or None   # 空字符串 = 恢复代码默认
    if body.enabled is not None:
        config.enabled = body.enabled
    db.commit()
    from ..services import scheduler
    scheduler.reload()
    return {"ok": True}


@router.post("/{config_id}/run", dependencies=[Depends(require_live_instance)])
def run_now(config_id: int, background: BackgroundTasks,
            db: Session = Depends(get_db)):
    if db.get(CollectorConfig, config_id) is None:
        raise HTTPException(404, "采集器配置不存在")
    # 后台线程跑：采集是分钟级的，请求不能挂着等。
    # 互斥由 runner 里的 DB running 检查保证——这正是它存在的原因
    from ..services import runner
    background.add_task(runner.execute, config_id, "manual")
    return {"ok": True, "message": "已开始执行，进度见执行记录"}
