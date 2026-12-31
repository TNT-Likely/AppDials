"""APScheduler 装配与热重载。

用 BackgroundScheduler（线程池）而非 AsyncIOScheduler：采集器是同步阻塞代码
（urllib + subprocess 调 openssl），塞进事件循环会把整个 Web 卡住分钟级。

并发四重保险的前三条在这里（max_instances / coalesce / jitter），
第四条（DB running 检查）在 runner 里——手动触发不经过调度器。
"""

from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from appdials_providers import COLLECTORS
from appdials_providers.play.rtdn import SUBSCRIPTIONS_CREDENTIAL, subscription_path

from ..config import get_settings
from ..database import SessionLocal
from ..models import CollectorConfig, Setting, Subscription, Target
from .credentials import credentials_for

# 默认发送节奏：等每天的采集（11:00~12:30）跑完再发。周报周一发（上周日的数据
# 周一 11:00 才齐），月报每月 2 日发（1 日的采集覆盖上月末）。
SUBSCRIPTION_DEFAULT_CRON = {"weekly": "0 13 * * 1", "monthly": "30 13 2 * *"}

logger = logging.getLogger("appdials.scheduler")

_scheduler: BackgroundScheduler | None = None


def _make_trigger(cron: str, jitter: int, timezone: str) -> CronTrigger:
    """5 段 POSIX cron → CronTrigger。

    注意 day_of_week 语义差异：POSIX 的 0=周日，APScheduler 的 0=周一。
    显式映射星期值，防止任务错开一天。
    """
    minute, hour, day, month, dow = cron.split()
    if dow != "*":
        # 把 POSIX 数字转成 APScheduler 认识的英文缩写，绕开两边 0 的歧义
        names = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]

        def conv(token: str) -> str:
            if token.isdigit():
                return names[int(token) % 7]
            if "-" in token and all(p.isdigit() for p in token.split("-")):
                a, b = token.split("-")
                return f"{names[int(a) % 7]}-{names[int(b) % 7]}"
            return token

        dow = ",".join(conv(t) for t in dow.split(","))
    return CronTrigger(minute=minute, hour=hour, day=day, month=month,
                       day_of_week=dow, jitter=jitter or None, timezone=timezone)


def start() -> None:
    global _scheduler
    settings = get_settings()
    _scheduler = BackgroundScheduler(
        timezone=settings.timezone,
        job_defaults={"max_instances": 1, "coalesce": True, "misfire_grace_time": 3600},
    )
    _load_jobs()
    _scheduler.start()
    logger.info("调度器已启动（时区 %s，%d 个任务）",
                settings.timezone, len(_scheduler.get_jobs()))


def _rtdn_enabled(db, config: CollectorConfig) -> bool:
    target = db.get(Target, config.target_id)
    if target is None or not (target.enabled and target.app.enabled and target.connection.enabled):
        return False
    try:
        value = credentials_for(target.connection).get(SUBSCRIPTIONS_CREDENTIAL)
        return bool(value and subscription_path(value, target.external_id))
    except (ValueError, TypeError, OSError):
        logger.warning("Play RTDN configuration is unavailable or invalid for target %s", target.id)
        return False


def _load_jobs() -> None:
    assert _scheduler is not None
    settings = get_settings()
    with SessionLocal() as db:
        configs = [] if Setting.is_sample(db) else db.query(CollectorConfig).filter_by(enabled=True).all()
        for config in configs:
            spec = COLLECTORS.get(config.collector_key)
            if spec is None:
                continue
            if config.collector_key == "play.rtdn" and not _rtdn_enabled(db, config):
                continue
            cron = config.cron or spec.default_cron
            try:
                trigger = _make_trigger(cron, config.jitter_seconds, settings.timezone)
            except (ValueError, KeyError) as exc:
                logger.error("采集器 %s 的 cron「%s」无法解析，已跳过：%s",
                             config.collector_key, cron, exc)
                continue
            # 闭包陷阱：不带默认参会全部绑到最后一个 config
            _scheduler.add_job(
                _run_job, trigger, args=[config.id],
                id=f"cc-{config.id}", name=config.collector_key, replace_existing=True,
            )

        from . import automation
        policy = automation.policy(db)
        if policy.enabled:
            hour, minute = policy.time.split(":")
            _scheduler.add_job(automation.backup, _make_trigger(
                f"{minute} {hour} * * *", 0, settings.timezone),
                id="backup", name="定时备份", replace_existing=True)
        if policy.channel_id:
            _scheduler.add_job(automation.monitor, "interval", minutes=15,
                               id="monitor", name="运营提醒", replace_existing=True)

        from .release_checkpoints import dispatch as dispatch_release_checkpoints
        _scheduler.add_job(dispatch_release_checkpoints, "interval", minutes=15,
                           id="release-checkpoints", replace_existing=True)

        from . import brief_sender
        if brief_sender.configured(db):
            _scheduler.add_job(brief_sender.dispatch, "interval", minutes=15,
                               id="brief", name="每日简报", replace_existing=True)

        # ── 报告订阅 ──
        subs = db.query(Subscription).filter(Subscription.enabled.is_(True)).all()
        for sub in subs:
            cron = sub.cron or SUBSCRIPTION_DEFAULT_CRON.get(sub.cadence)
            if not cron:
                continue
            try:
                trigger = _make_trigger(cron, 60, settings.timezone)
            except (ValueError, KeyError) as exc:
                logger.error("订阅 #%d 的 cron「%s」无法解析，已跳过：%s",
                             sub.id, cron, exc)
                continue
            _scheduler.add_job(
                _run_subscription, trigger, args=[sub.id],
                id=f"sub-{sub.id}", name=f"report-{sub.cadence}", replace_existing=True,
            )


def _run_job(config_id: int) -> None:
    # 延迟 import 避免环
    from . import runner

    runner.execute(config_id, trigger="schedule")


def _run_subscription(sub_id: int) -> None:
    from . import report_sender

    report_sender.send_subscription(sub_id, trigger="schedule")


def reload() -> None:
    """配置变更后热重载：清掉重建，不重启进程。"""
    if _scheduler is None:
        return
    for job in _scheduler.get_jobs():
        job.remove()
    _load_jobs()
    logger.info("调度器已重载（%d 个任务）", len(_scheduler.get_jobs()))


def shutdown() -> None:
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)


def next_runs() -> dict[int, "object"]:
    """config_id → 下次执行时间（aware datetime）。采集器列表页展示用。"""
    if _scheduler is None:
        return {}
    out = {}
    for job in _scheduler.get_jobs():
        if job.id.startswith("cc-") and job.next_run_time:
            out[int(job.id[3:])] = job.next_run_time
    return out


def status() -> dict:
    if _scheduler is None:
        return {"running": False, "jobs": []}
    return {
        "running": _scheduler.running,
        "jobs": [{"id": j.id, "name": j.name,
                  "next_run": j.next_run_time.isoformat() if j.next_run_time else None}
                 for j in _scheduler.get_jobs()],
    }
