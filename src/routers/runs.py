"""执行记录与按 trace 串联的日志。"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_admin
from ..logging_ring import read_logs
from ..models import Run, RunLog
from ..schemas import RunLogOut, RunOut

router = APIRouter(prefix="/api/runs", tags=["runs"],
                   dependencies=[Depends(get_current_admin)])


def _out(run: Run) -> RunOut:
    return RunOut(
        id=run.id, collector_key=run.collector_key, trigger=run.trigger,
        status=run.status, trace_id=run.trace_id, started_at=run.started_at,
        finished_at=run.finished_at, duration_ms=run.duration_ms,
        fetched=run.fetched, skipped=run.skipped, error=run.error,
        stats=json.loads(run.stats or "{}"), rebuild_status=run.rebuild_status,
    )


@router.get("", response_model=list[RunOut])
def list_runs(collector: str | None = None, status: str | None = None,
              limit: int = 100, db: Session = Depends(get_db)):
    q = db.query(Run).order_by(Run.started_at.desc())
    if collector:
        q = q.filter(Run.collector_key == collector)
    if status:
        q = q.filter(Run.status == status)
    return [_out(r) for r in q.limit(min(limit, 500)).all()]


@router.get("/{run_id}", response_model=RunOut)
def get_run(run_id: int, db: Session = Depends(get_db)):
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "Run 不存在")
    return _out(run)


@router.get("/{run_id}/logs", response_model=list[RunLogOut])
def run_logs(run_id: int, db: Session = Depends(get_db)):
    rows = (db.query(RunLog).filter(RunLog.run_id == run_id)
            .order_by(RunLog.id).limit(2000).all())
    return [RunLogOut(ts=r.ts, level=r.level, message=r.message) for r in rows]


@router.get("/system/ring")
def ring_logs(since_seq: int = 0, level: str | None = None, limit: int = 200,
              _: None = Depends(get_current_admin)):
    """全局环形缓冲日志（重启清零）。看实时动静用；历史回溯用 run 日志。"""
    return read_logs(since_seq, level, limit)
