"""执行一次采集：互斥 → 建 Run → 装配 ctx → 跑 → 落结果 → 触发看板重建。

异常不向上抛（记 failed）：一个数据源挂了不能拖垮调度器。
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Callable
from datetime import date, datetime, timezone
from functools import partial

from sqlalchemy import text

from appdials_providers import COLLECTORS, CollectContext, MissingCredential
from appdials_providers._http import PermissionDenied

from ..config import get_settings
from ..database import SessionLocal
from ..models import App, CollectorConfig, Connection, Run, Setting, Target
from ..trace import current_run
from .credentials import credentials_for
from .stores import DbStateStore, FsRawStore, ProviderRunLogger

logger = logging.getLogger("appdials.runner")


class ScopeRef:
    """一次执行的作用域解析结果。"""

    def __init__(self, conn: Connection, target: Target | None):
        self.conn = conn
        self.target = target

    @property
    def state_prefix(self) -> str:
        base = f"{self.conn.provider}:{self.conn.key}"
        return f"{base}:{self.target.external_id}" if self.target else base

    @property
    def raw_subdir(self) -> str:
        base = f"{self.conn.provider}/{self.conn.key}"
        return f"{base}/{self.target.external_id}" if self.target else base


def _resolve_scope(db, config: CollectorConfig) -> ScopeRef:
    if config.target_id:
        target = db.get(Target, config.target_id)
        return ScopeRef(target.connection, target)
    return ScopeRef(db.get(Connection, config.connection_id), None)


def _build_context(db, spec, scope: ScopeRef, options: dict, *, offline: bool,
                   aso_cfg: dict | None = None) -> CollectContext:
    settings = get_settings()
    conn = scope.conn

    # github.repos 这类 connection 级采集器需要该连接下的 target 清单（含跨 App），
    # 由宿主注入 options——包不知道数据库的存在
    if spec.scope == "connection" and spec.provider == "github":
        targets = (db.query(Target)
                   .join(App).filter(Target.connection_id == conn.id,
                                     Target.enabled.is_(True), App.enabled.is_(True)).all())
        options = {**options, "targets": [
            {"external_id": t.external_id, "config": json.loads(t.config or "{}")}
            for t in targets
        ]}

    app_name = None
    app_id = None
    if scope.target:
        app_name = scope.target.app.key   # 状态键控用 app.key，见 models.App 注释
        app_id = scope.target.app_id
        options = {**options, "app_name": app_name}

    if spec.key == "apple.aso":
        if aso_cfg is not None:
            options = {**options, "aso": aso_cfg}
        elif "aso" not in options:
            if db is not None and app_name:
                from ..routers.aso import get_aso_config
                resolved_aso = get_aso_config(db, app_name)
            else:
                resolved_aso = {"countries": ["cn", "us"], "keywords": []}
            options = {**options, "aso": resolved_aso}

    return CollectContext(
        cred={} if offline else credentials_for(conn),
        raw=FsRawStore(settings.raw_dir / scope.raw_subdir),
        state=DbStateStore(scope.state_prefix, app_id=app_id),
        conn_state=DbStateStore(f"{conn.provider}:{conn.key}"),
        log=ProviderRunLogger(),
        external_id=scope.target.external_id if scope.target else None,
        options=options,
    )


def execute(config_id: int, trigger: str = "manual", *, offline_replay: bool = False) -> int:
    """跑一次采集，返回 run.id。永不抛异常（结果都在 Run 行里）。"""
    with SessionLocal() as db:
        db.execute(text("BEGIN IMMEDIATE"))
        run_id, task = prepare(db, config_id, trigger, offline_replay=offline_replay)
    if task:
        task()
    return run_id


def prepare(db, config_id: int, trigger: str, *, offline_replay: bool = False,
            sales_selection: dict[date, str] | None = None) -> tuple[int, Callable[[], None] | None]:
    """Reserve a Run in the caller's BEGIN IMMEDIATE transaction, committing before any I/O.

    The API can return the exact Run id even when a concurrent collector wins the
    reservation. Synchronous callers run the same task directly after the commit.
    """
    run_id, task = _reserve(db, config_id, trigger, offline_replay=offline_replay,
                            sales_selection=sales_selection)
    db.commit()
    if task:
        db.expunge_all()
    return run_id, task


def prepare_refresh(db, config_ids: list[int]) -> list[tuple[int, Callable[[], None] | None]]:
    """Reserve the app's freshness checks together under the caller's write lock."""
    runs = [_reserve(db, config_id, "manual", reuse_running=True) for config_id in config_ids]
    db.commit()
    db.expunge_all()
    return runs


def _reserve(db, config_id: int, trigger: str, *, offline_replay: bool = False,
             sales_selection: dict[date, str] | None = None,
             reuse_running: bool = False) -> tuple[int, Callable[[], None] | None]:
    local_sales = bool(sales_selection) and all(mode == "local" for mode in sales_selection.values())
    if not offline_replay and not local_sales and Setting.is_sample(db):
        raise ValueError("Live collection is disabled in sample instances.")
    config = db.get(CollectorConfig, config_id)
    if config is None:
        raise ValueError(f"collector_config {config_id} 不存在")
    spec = COLLECTORS.get(config.collector_key)
    if spec is None:
        raise ValueError(f"未知采集器 {config.collector_key}")
    run_collector = spec.run
    if offline_replay:
        if spec.key != "apple.analytics":
            raise ValueError("Offline replay is available for Apple Analytics.")
        from appdials_providers.apple.collectors import replay_analytics
        run_collector = replay_analytics
    if sales_selection is not None:
        if spec.key != "apple.sales" or not sales_selection or offline_replay:
            raise ValueError("Select dates for the Apple sales collector.")
        from appdials_providers.apple.collectors import repair_sales
        run_collector = partial(repair_sales, selection=sales_selection)
    scope = _resolve_scope(db, config)

    # 互斥：同 (collector, scope) 已有 running → 记 skipped。
    # 调度器的 max_instances=1 拦不住手动触发和定时任务撞车，这里才是兜底。
    running = (db.query(Run)
               .filter(Run.collector_key == config.collector_key,
                       Run.connection_id == scope.conn.id,
                       Run.target_id == config.target_id,
                       Run.status == "running")
               .first())
    inactive = not scope.conn.enabled or (scope.target is not None and
               (not scope.target.enabled or not scope.target.app.enabled))
    if reuse_running and running and not inactive and running.trigger not in {"backfill", "replay"}:
        return running.id, None
    aso_cfg: dict | None = None
    if not running and not inactive and spec.key == "apple.aso" and scope.target is not None:
        from ..routers.aso import get_aso_config
        aso_cfg = get_aso_config(db, scope.target.app.key)
    trace_id = f"{trigger[:3]}-{config.collector_key}-{uuid.uuid4().hex[:8]}"
    run = Run(
        collector_key=config.collector_key,
        connection_id=scope.conn.id,
        target_id=scope.target.id if scope.target else None,
        trace_id=trace_id,
        trigger=trigger,
        status="skipped" if running or inactive else "running",
    )
    if running:
        run.finished_at = datetime.now(timezone.utc)
        run.error = f"上一轮（run #{running.id}）还在执行，本次跳过"
    if inactive:
        run.finished_at = datetime.now(timezone.utc)
        run.error = "连接、应用或目标已停用"
    db.add(run)
    db.flush()
    if running or inactive:
        return run.id, None

    return run.id, partial(
        _perform, config, spec, scope, run, run_collector, offline_replay or local_sales,
        aso_cfg=aso_cfg,
    )


def _perform(config, spec, scope, run, run_collector, offline: bool, *,
             aso_cfg: dict | None = None) -> None:
    run_id, trace_id, trigger = run.id, run.trace_id, run.trigger
    # 出了 session 再执行——采集要跑几分钟，不能占着连接
    token = current_run.set((run_id, trace_id))
    started = time.monotonic()
    status, error, result = "ok", None, None
    try:
        logger.info("▶ %s 开始（%s 触发）", config.collector_key, trigger)
        with SessionLocal() as db:
            ctx = _build_context(
                db, spec, scope, json.loads(config.options or "{}"),
                offline=offline, aso_cfg=aso_cfg,
            )
        result = run_collector(ctx)
        if offline and spec.key == "apple.analytics" and not result.stats.get("replayed"):
            status, error = "skipped", "No complete Apple Analytics data was available to replay."
        elif result.partial_error:
            status, error = "partial", result.partial_error[:500]
            logger.warning("%s partially refreshed: %s", config.collector_key, error)
        else:
            logger.info("✔ %s 完成：抓取 %d · 跳过 %d",
                        config.collector_key, result.fetched, result.skipped)
    except MissingCredential as exc:
        status, error = "failed", str(exc)
        logger.error("✘ %s：%s", config.collector_key, exc)
    except PermissionDenied as exc:
        status = "failed"
        from appdials_providers import PROVIDERS
        hint = PROVIDERS[spec.provider].explain(str(exc))
        error = hint or str(exc)[:500]
        logger.error("✘ %s 权限不足：%s", config.collector_key, error)
    except Exception as exc:  # noqa: BLE001 — 单个采集器失败不能拖垮调度器
        status, error = "failed", f"{type(exc).__name__}: {str(exc)[:500]}"
        logger.exception("✘ %s 执行失败", config.collector_key)
    finally:
        current_run.reset(token)

    rebuild_status = None
    if status in ("ok", "partial"):
        try:
            from .dashboard import rebuild
            rebuild.rebuild_affected(config.id)
            rebuild_status = "ok"
        except Exception:
            rebuild_status = "failed"
            logger.exception("看板重建失败（采集本身已成功）")

    duration_ms = int((time.monotonic() - started) * 1000)
    with SessionLocal() as db:
        run = db.get(Run, run_id)
        run.status = status
        run.rebuild_status = rebuild_status
        run.error = error
        run.finished_at = datetime.now(timezone.utc)
        run.duration_ms = duration_ms
        if result is not None:
            run.fetched = result.fetched
            run.skipped = result.skipped
            run.stats = json.dumps(result.stats, ensure_ascii=False) if result.stats else None
        db.commit()


def execute_all(trigger: str = "cli", provider: str | None = None,
                collector: str | None = None) -> list[int]:
    """CLI / 启动时的批量执行。按 key 排序跑（先 conn 级后 target 级碰巧成立：
    apple.sales < apple.analytics 不成立——所以显式排：connection 级在前，
    ratings 依赖 sales 的商店清单）。"""
    with SessionLocal() as db:
        if Setting.is_sample(db):
            return []
        rows = db.query(CollectorConfig).filter(CollectorConfig.enabled.is_(True)).all()
        picked = []
        for row in rows:
            spec = COLLECTORS.get(row.collector_key)
            if spec is None:
                continue
            if provider and spec.provider != provider:
                continue
            if collector and row.collector_key != collector:
                continue
            picked.append((0 if spec.scope == "connection" else 1, row.collector_key, row.id))
    picked.sort()
    return [execute(config_id, trigger) for _, _, config_id in picked]
