"""trace 贯穿：contextvar 承载当前 Run，日志 handler 据此落 run_log 表。

采集器调用标准库 logging，handler 将日志关联到当前执行记录，
方便在采集失败时查看当次执行的完整日志。
"""

from __future__ import annotations

import logging
from contextvars import ContextVar
from datetime import datetime, timezone

# (run_id, trace_id)；None = 当前线程不在任何 Run 里
current_run: ContextVar[tuple[int, str] | None] = ContextVar("current_run", default=None)


class RunLogHandler(logging.Handler):
    """把带 run 上下文的日志写进 run_log 表。

    用独立 session、失败静默——日志写不进去绝不能反过来搞挂采集本身。
    volume 很低（一次采集几十行），逐条 insert 足够。
    """

    def emit(self, record: logging.LogRecord) -> None:
        ref = current_run.get()
        if ref is None:
            return
        run_id, _ = ref
        try:
            from .database import SessionLocal
            from .models import RunLog

            with SessionLocal() as db:
                db.add(RunLog(
                    run_id=run_id,
                    ts=datetime.now(timezone.utc),
                    level=record.levelname.lower(),
                    message=self.format(record),
                ))
                db.commit()
        except Exception:  # noqa: BLE001 — 见 docstring
            pass


def install_run_log_handler() -> None:
    handler = RunLogHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    # 挂在包 logger 上：采集器产生的所有日志（含 _http 的重试告警）都从这里过
    logging.getLogger("appdials").addHandler(handler)
