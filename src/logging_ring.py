"""环形缓冲日志：管理页看全局日志用，替代整套日志基础设施。

纯内存、重启清零——这是对「小规模自部署」的刻意取舍，不引外部日志栈。
带自增 seq 支持增量轮询。
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from datetime import datetime, timezone

_BUF: deque[dict] = deque(maxlen=1000)
_LOCK = threading.Lock()
_SEQ = 0


class RingHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        global _SEQ
        with _LOCK:
            _SEQ += 1
            _BUF.append({
                "seq": _SEQ,
                "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "level": record.levelname.lower(),
                "logger": record.name,
                "message": record.getMessage(),
            })


def read_logs(since_seq: int = 0, level: str | None = None, limit: int = 200) -> list[dict]:
    with _LOCK:
        rows = [r for r in _BUF if r["seq"] > since_seq]
    if level:
        order = {"debug": 0, "info": 1, "warning": 2, "error": 3}
        floor = order.get(level, 0)
        rows = [r for r in rows if order.get(r["level"], 1) >= floor]
    return rows[-limit:]


def install_ring_handler() -> None:
    handler = RingHandler()
    logging.getLogger().addHandler(handler)
    # uvicorn 的 logger 不向 root 传播，要单独挂
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).addHandler(handler)
