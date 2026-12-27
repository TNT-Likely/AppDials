"""自检探针。同一套逻辑服务 Web（/api/system/doctor）和 CLI（doctor 命令）。

每项给修复建议而不只是红叉；「数据滞后」按 DataLine.expected_lag_days 判断——
Play 装机落后 15 天是 Google 的节奏，不该报警；超出声明值才是异常。
"""

from __future__ import annotations

import shutil
from datetime import datetime, timezone

from ..config import get_settings
from ..database import SessionLocal
from ..models import Connection
from . import automation


def _check(name: str, status: str, detail: str, hint: str = "") -> dict:
    return {"name": name, "status": status, "detail": detail, "hint": hint}


def _local(dt: datetime | None) -> str:
    """库里的 naive UTC → 配置时区的可读时间。doctor 的 detail 是在服务端拼好的
    文本，没法靠前端转时区，只能在这里就转掉。"""
    if dt is None:
        return "—"
    from zoneinfo import ZoneInfo
    aware = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
    return aware.astimezone(ZoneInfo(get_settings().timezone)).strftime("%m-%d %H:%M")


def run_doctor() -> list[dict]:
    checks: list[dict] = []
    settings = get_settings()

    # ① 数据库连通
    try:
        with SessionLocal() as db:
            db.execute(__import__("sqlalchemy").text("SELECT 1"))
        checks.append(_check("数据库", "ok", "SQLite 可读写"))
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("数据库", "fail", str(exc)[:200],
                             "检查 data/ 卷是否挂载、磁盘是否可写"))
        return checks  # 库都连不上，后面的检查没有意义

    # ② 磁盘空间
    usage = shutil.disk_usage(settings.data_dir)
    free_gb = usage.free / 1024**3
    checks.append(_check(
        "磁盘空间",
        "ok" if free_gb > 2 else ("warn" if free_gb > 0.5 else "fail"),
        f"data/ 所在盘剩余 {free_gb:.1f} GB",
        "" if free_gb > 2 else "原始件只增不减，考虑扩容或迁移 data/ 卷"))

    # ③ 主密钥
    if settings.secret_key or settings.master_key_path.exists():
        checks.append(_check("凭据主密钥", "ok", "已就位"))
    else:
        checks.append(_check("凭据主密钥", "fail", "缺失",
                             "重启一次服务自动生成；若是恢复的备份，把原机的 "
                             "data/.master_key 拷过来，否则已存凭据解不开"))

    # ④ 调度器
    from . import scheduler
    st = scheduler.status()
    if st["running"]:
        checks.append(_check("调度器", "ok", f"{len(st['jobs'])} 个定时任务在排"))
    else:
        checks.append(_check("调度器", "warn", "未在运行",
                             "CLI 场景正常（cron 驱动）；服务场景检查启动日志"))

    # ⑤ 连接
    with SessionLocal() as db:
        conns = db.query(Connection).filter(Connection.enabled.is_(True)).all()
        if not conns:
            checks.append(_check("连接", "warn", "还没有配置任何平台连接",
                                 "打开管理界面 → 连接 → 新建"))
        for conn in conns:
            if conn.last_test_ok:
                checks.append(_check(f"连接 · {conn.name}", "ok",
                                     f"测试通过（{_local(conn.last_test_at)}）"
                                     if conn.last_test_at else "测试通过"))
            elif conn.last_test_ok is False:
                checks.append(_check(f"连接 · {conn.name}", "fail",
                                     (conn.last_test_error or "")[:160],
                                     "在管理界面打开该连接查看完整错误与修复指引"))
            else:
                checks.append(_check(f"连接 · {conn.name}", "warn", "尚未测试过",
                                     "在管理界面点一次「测试连接」"))

        # 每个连接和目标单独看，避免另一个 App 的成功掩盖失败。
        for _, name, runs in automation.collector_states(db):
            if not runs:
                checks.append(_check(f"采集 · {name}", "warn", "尚未执行", "去采集器页立即运行"))
                continue
            last = runs[0]
            if last.status in ("failed", "partial"):
                checks.append(_check(f"采集 · {name}", "fail" if last.status == "failed" else "warn",
                                     (last.error or "失败")[:160],
                                     f"查看执行记录 #{last.id} 的日志"))
            else:
                checks.append(_check(f"采集 · {name}", "ok",
                                     f"{_local(last.started_at)} · 抓取 {last.fetched}"))
            if last.rebuild_status == "failed":
                checks.append(_check(f"重建 · {name}", "fail", "看板仍为上次快照",
                                     "查看服务日志，修复后运行 cli.py rebuild"))

        for _, detail in automation.late_lines(db, datetime.now(timezone.utc).date()):
            checks.append(_check("数据延迟", "warn", detail, "查看对应应用的数据健康和执行记录"))
        backups = automation.read(db, "backup_history", [])
        if backups:
            last = backups[0]
            checks.append(_check("备份", "ok" if last["ok"] else "fail",
                                 last.get("error") or f"{last['name']} 已回读校验"))
        elif automation.policy(db).enabled:
            checks.append(_check("备份", "warn", "尚无备份记录"))
    return checks
