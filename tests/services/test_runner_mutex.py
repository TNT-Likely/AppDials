"""runner 互斥：同 (collector, scope) 已有 running 时，新触发记 skipped 而非并行跑。

调度器的 max_instances=1 拦不住手动触发与定时任务撞车——这个 DB 检查才是兜底。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone


def _setup_scope(db):
    from src.models import App, CollectorConfig, Connection, Target

    conn = Connection(provider="github", key=f"t-{datetime.now().timestamp()}",
                      name="测试连接")
    db.add(conn)
    db.flush()
    app = App(key=f"app-{conn.key}", name="测试")
    db.add(app)
    db.flush()
    target = Target(app_id=app.id, connection_id=conn.id, external_id="o/r")
    db.add(target)
    db.flush()
    config = CollectorConfig(collector_key="github.repos", connection_id=conn.id)
    db.add(config)
    db.commit()
    return config.id, conn.id


def test_second_run_skipped_while_first_running(db, monkeypatch):
    from src.models import Run
    from src.services import runner

    config_id, conn_id = _setup_scope(db)

    # 人为造一个 running 的 Run（等价于上一轮还没结束）
    db.add(Run(collector_key="github.repos", connection_id=conn_id,
               trace_id="test-running", trigger="schedule", status="running",
               started_at=datetime.now(timezone.utc)))
    db.commit()

    # 采集器本体不该被调到——真被调到就直接失败
    def boom(_ctx):
        raise AssertionError("互斥失效：上一轮 running 时不该再执行")

    monkeypatch.setitem(
        runner.COLLECTORS, "github.repos",
        runner.COLLECTORS["github.repos"].__class__(
            **{**runner.COLLECTORS["github.repos"].__dict__, "run": boom}))

    run_id = runner.execute(config_id, trigger="manual")
    run = db.get(Run, run_id)
    db.refresh(run)
    assert run.status == "skipped"
    assert "上一轮" in (run.error or "")


def test_failed_collector_recorded_not_raised(db, monkeypatch):
    """采集器抛异常 → Run 记 failed，execute 不向上抛（不拖垮调度器）。"""
    from src.models import Run
    from src.services import runner

    config_id, _ = _setup_scope(db)

    def boom(_ctx):
        raise RuntimeError("模拟网络炸了")

    monkeypatch.setitem(
        runner.COLLECTORS, "github.repos",
        runner.COLLECTORS["github.repos"].__class__(
            **{**runner.COLLECTORS["github.repos"].__dict__, "run": boom}))

    run_id = runner.execute(config_id, trigger="manual")   # 不该抛
    run = db.get(Run, run_id)
    assert run.status == "failed"
    assert "模拟网络炸了" in run.error
    assert run.finished_at is not None


def test_stats_and_result_recorded(db, monkeypatch):
    from appdials_providers import RunResult

    from src.models import Run
    from src.services import runner

    config_id, _ = _setup_scope(db)

    monkeypatch.setitem(
        runner.COLLECTORS, "github.repos",
        runner.COLLECTORS["github.repos"].__class__(
            **{**runner.COLLECTORS["github.repos"].__dict__,
               "run": lambda ctx: RunResult(fetched=7, skipped=3, stats={"x": 1})}))

    run_id = runner.execute(config_id, trigger="manual")
    run = db.get(Run, run_id)
    assert (run.status, run.fetched, run.skipped) == ("ok", 7, 3)
    assert json.loads(run.stats) == {"x": 1}
