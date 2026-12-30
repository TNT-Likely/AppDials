"""首启与每次启动的自举：主密钥 → 建库 → 管理员 → 采集器对账 → 清残留。

顺序关键：ensure_master_key() 必须发生在任何读 settings 派生密钥的代码之前
（main.py 的第一行 import 就是它）。全部步骤幂等，重复跑无副作用。
"""

from __future__ import annotations

import json
import logging
import secrets
from datetime import datetime, timezone
from pathlib import Path

from .config import get_settings

logger = logging.getLogger("appdials.bootstrap")


def ensure_master_key() -> None:
    """主密钥：env 指定 > data/.master_key > 新生成落盘（600）。

    它是凭据加密、JWT、密码派生的根。丢了它 = 凭据全部要重录（密码可用 CLI 重置），
    所以它落在数据卷里，跟着 data/ 一起备份走。
    """
    settings = get_settings()
    if settings.secret_key:
        return
    path = settings.master_key_path
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(secrets.token_bytes(32).hex())
    path.chmod(0o600)
    logger.info("已生成凭据加密主密钥 %s（随 data/ 卷一起备份）", path)


def ensure_db() -> None:
    """把库升到最新迁移。程序化跑 alembic，让 CLI / 测试 / 容器行为一致——
    用户 docker pull 新版后不需要做任何事。"""
    from alembic import command
    from alembic.config import Config

    from ._paths import ROOT

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    command.upgrade(cfg, "head")


def purge_legacy_baselines(*, rebuild: bool = True) -> int:
    """清理遗留人工基线（apple:*:baseline / play:*:baseline），并失效/重建受影响应用看板。"""
    from .database import SessionLocal, session_scope
    from .models import App, BoardPayload, Series

    with session_scope() as db:
        rows = db.query(Series).filter(Series.key.like("%:baseline")).all()
        if not rows:
            return 0
        count = len(rows)
        has_unscoped = any(row.app_id is None for row in rows)
        affected_app_ids = {row.app_id for row in rows if row.app_id is not None}
        for row in rows:
            db.delete(row)
        if has_unscoped or not affected_app_ids:
            affected_app_ids = {
                row[0] for row in db.query(App.id).filter(App.enabled.is_(True)).all()
            }
            db.query(BoardPayload).delete(synchronize_session=False)
        else:
            db.query(BoardPayload).filter(BoardPayload.app_id.in_(affected_app_ids)).delete(
                synchronize_session=False
            )

    rebuilt = 0
    if rebuild and affected_app_ids:
        from .services.dashboard.rebuild import rebuild_app

        with SessionLocal() as db:
            apps = db.query(App).filter(App.id.in_(affected_app_ids), App.enabled.is_(True)).all()
            for app in apps:
                try:
                    rebuild_app(db, app)
                    rebuilt += 1
                except Exception:
                    db.rollback()
                    logger.exception("清理人工基线后重建看板失败：%s", app.key)

    logger.info("已清理 %d 条遗留人工基线（重建 %d 个应用看板）", count, rebuilt)
    return count


def ensure_admin() -> None:
    """初始管理员。库里已有就跳过；密码 env 指定或随机生成，
    随机时打 stdout 横幅（docker logs 一眼可见）+ 落盘 600。

    不用固定默认密码：自部署经常不小心暴露公网，弱默认密码是最常见的翻车点。
    """
    from .database import session_scope
    from .models import Admin
    from .security import hash_password

    settings = get_settings()
    with session_scope() as db:
        if db.query(Admin).first():
            return
        password = settings.admin_password or secrets.token_urlsafe(12)
        db.add(Admin(id=1, password_hash=hash_password(password)))
        if not settings.admin_password:
            hint_path = settings.data_dir / ".initial_admin_password"
            hint_path.write_text(password + "\n")
            hint_path.chmod(0o600)
            banner = "═" * 64
            print(f"\n{banner}\n  AppDials initial admin password: {password}\n"
                  f"  Saved to {hint_path}. Change it under Settings > System.\n{banner}\n",
                  flush=True)


def reconcile_collectors() -> None:
    """采集器配置对账：补新增、删已废弃、保留用户改过的 cron 和启停。

    清单在代码里（registry），DB 只存被改过的——镜像升级后新采集器自动出现。
    """
    from appdials_providers import COLLECTORS

    from .database import session_scope
    from .models import CollectorConfig, Connection, Target

    with session_scope() as db:
        # 删掉指向已废弃采集器的配置（作用域行的删除由外键级联处理）
        stale = (db.query(CollectorConfig)
                 .filter(~CollectorConfig.collector_key.in_(list(COLLECTORS))).all())
        for row in stale:
            logger.info("采集器 %s 已废弃，清理其配置", row.collector_key)
            db.delete(row)

        existing = {(c.collector_key, c.connection_id, c.target_id)
                    for c in db.query(CollectorConfig).all()}

        def ensure(key: str, *, connection_id=None, target_id=None, options=None):
            if (key, connection_id, target_id) in existing:
                return
            db.add(CollectorConfig(collector_key=key, connection_id=connection_id,
                                   target_id=target_id, options=json.dumps(options) if options else None))
            existing.add((key, connection_id, target_id))

        for conn in db.query(Connection).all():
            for spec in COLLECTORS.values():
                if spec.provider == conn.provider and spec.scope == "connection":
                    ensure(spec.key, connection_id=conn.id)
        for target in db.query(Target).all():
            provider = target.connection.provider
            for spec in COLLECTORS.values():
                if spec.provider == provider and spec.scope == "target":
                    options = None
                    if spec.key == "apple.analytics":
                        config = json.loads(target.config or "{}")
                        if "create_analytics_requests" in config:
                            options = {"create_analytics_requests": config["create_analytics_requests"] is True}
                    ensure(spec.key, target_id=target.id, options=options)


def mark_stale_runs() -> None:
    """进程崩溃/重启会留下 status=running 的孤儿 Run——它们会永远挡住互斥检查，
    启动时统一改判 failed。"""
    from .database import session_scope
    from .models import Run

    with session_scope() as db:
        stale = db.query(Run).filter(Run.status == "running").all()
        for run in stale:
            run.status = "failed"
            run.error = "进程重启，执行被中断"
            run.finished_at = datetime.now(timezone.utc)
        if stale:
            logger.warning("启动清理：%d 个中断的 Run 已标记为 failed", len(stale))


def load_dotenv_min() -> None:
    """极简 .env 装载（只补缺，不覆盖真实环境变量）。

    凭据的 env 覆盖层（ASC_* / PLAY_* / GITHUB_*）要能从 .env 来，
    这样旧部署方式和 GitOps 都不破。pydantic-settings 只管 APPDIALS_* 前缀，
    凭据键是 Provider 声明的任意名字，得自己装进 os.environ。
    """
    import os

    from ._paths import ROOT

    for name in (".env", ".env.local"):
        path = ROOT / name
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if key and key not in os.environ:
                os.environ[key] = value.strip().strip('"').strip("'")


def bootstrap_all() -> None:
    """CLI 与服务共用的完整自举。每步幂等；顺序见模块 docstring。"""
    load_dotenv_min()
    ensure_master_key()
    ensure_db()
    purge_legacy_baselines()
    ensure_admin()
    reconcile_collectors()
    mark_stale_runs()
