"""统一 error envelope：{"error": {"code", "message", "request_id"}}。"""

from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger("appdials.http")

_STATUS_CODES = {
    400: "bad_request", 401: "unauthorized", 403: "forbidden",
    404: "not_found", 409: "conflict", 422: "validation_error",
}


def _envelope(request: Request, status: int, message: str, code: str | None = None):
    rid = request.headers.get("X-Request-ID", "")
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code or _STATUS_CODES.get(status, "error"),
                           "message": message, "request_id": rid}},
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def _http(request: Request, exc: HTTPException):
        return _envelope(request, exc.status_code, str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        return _envelope(request, 422, str(exc.errors()[:3]))

    @app.exception_handler(Exception)
    async def _fallback(request: Request, exc: Exception):
        # 堆栈进日志，响应里只给摘要——错误信息可能包含路径等敏感内容
        logger.exception("未处理异常 %s %s", request.method, request.url.path)
        return _envelope(request, 500, f"{type(exc).__name__}: {str(exc)[:200]}",
                         "internal_error")
