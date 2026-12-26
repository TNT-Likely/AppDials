"""request id 中间件 + 访问日志一行。"""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import FastAPI, Request

logger = logging.getLogger("appdials.http")


def install_observability(app: FastAPI) -> None:
    @app.middleware("http")
    async def _request_id(request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        started = time.monotonic()
        response = await call_next(request)
        elapsed = (time.monotonic() - started) * 1000
        response.headers["X-Request-ID"] = rid
        response.headers["X-Response-Time-Ms"] = f"{elapsed:.1f}"
        # 健康检查每 30s 一条，不进日志噪声
        if request.url.path not in ("/healthz", "/ready"):
            logger.info("%s %s → %d %.1fms req=%s", request.method,
                        request.url.path, response.status_code, elapsed, rid)
        return response
