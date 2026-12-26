"""系统：providers 声明、doctor、export/import、版本、调度器状态。"""

from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from appdials_providers import PROVIDERS

from ..database import get_db
from ..deps import get_current_admin
from ..models import NotifyChannel
from ..services import automation
from ..schemas import CollectorSpecOut, FieldOut, ProviderOut
from ..version import __version__

router = APIRouter(prefix="/api/system", tags=["system"],
                   dependencies=[Depends(get_current_admin)])


@router.get("/providers", response_model=list[ProviderOut])
def list_providers():
    """数据源声明——前端的凭据表单完全由这个渲染，加 Provider 不改前端。"""
    def field(f) -> FieldOut:
        return FieldOut(key=f.key, label=f.label, type=f.type, required=f.required,
                        help=f.help, placeholder=f.placeholder)

    return [
        ProviderOut(
            key=p.key, name=p.name,
            credential_fields=[field(f) for f in p.credential_fields],
            target_field=field(p.target_field),
            collectors=[CollectorSpecOut(key=c.key, name=c.name, scope=c.scope,
                                         default_cron=c.default_cron,
                                         description=c.description)
                        for c in p.collectors],
        )
        for p in PROVIDERS.values()
    ]


@router.get("/doctor")
def doctor():
    from ..services.doctor import run_doctor
    return run_doctor()


@router.get("/scheduler")
def scheduler_status():
    from ..services import scheduler
    return scheduler.status()


@router.get("/version")
def version():
    return {"version": __version__}


@router.get("/automation")
def automation_status(db: Session = Depends(get_db)):
    return automation.status(db)


@router.put("/automation")
def configure_automation(body: automation.Policy, db: Session = Depends(get_db)):
    from ..services import scheduler
    if body.channel_id is not None:
        channel = db.get(NotifyChannel, body.channel_id)
        if not channel or not channel.enabled:
            raise HTTPException(400, "请选择已启用的通知渠道")
    if automation.policy(db).channel_id != body.channel_id:
        automation.write(db, "alert_status", {})
    automation.write(db, "automation", body.model_dump())
    db.commit()
    scheduler.reload()
    return automation.status(db)


@router.post("/backup")
def backup_now():
    try:
        return automation.backup(manual=True)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/export")
def export(include_key: bool = False):
    """导出归档并下载。文件落在临时目录，FileResponse 发完即弃。"""
    from ..services.archive import export_archive
    tmp = tempfile.TemporaryDirectory()
    path = export_archive(Path(tmp.name) / "appdials-backup.tar.gz", include_key=include_key)
    return FileResponse(path, filename=path.name, media_type="application/gzip",
                        background=BackgroundTask(tmp.cleanup))


@router.post("/import")
async def import_backup(file: UploadFile, force: bool = False):
    from ..services.archive import import_archive
    with tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False) as fh:
        fh.write(await file.read())
        tmp = Path(fh.name)
    try:
        report = import_archive(tmp, force=force)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    finally:
        tmp.unlink(missing_ok=True)

    # 导入的是另一份库：就地把 schema 升到位、清中断 Run、按新配置重载调度。
    # 即便如此仍建议重启容器——主密钥若被归档替换，进程内派生密钥需要重新初始化
    from ..bootstrap import ensure_db, mark_stale_runs, reconcile_collectors
    from ..services import scheduler
    ensure_db()
    mark_stale_runs()
    reconcile_collectors()
    scheduler.reload()
    return {**report, "hint": "导入完成。建议重启容器（docker compose restart）后刷新页面"}
