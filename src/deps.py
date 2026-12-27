"""FastAPI 依赖：鉴权。"""

from __future__ import annotations

from fastapi import Cookie, Depends, HTTPException

from .database import get_db
from .models import Setting
from .security import verify_token

COOKIE_NAME = "appdials_token"


def require_live_instance(db=Depends(get_db)) -> None:
    if Setting.is_sample(db):
        raise HTTPException(403, "Platform requests are disabled in sample instances.")


def session_cookie(appdials_token: str | None = Cookie(default=None),
                   beemetrics_token: str | None = Cookie(default=None)) -> str | None:
    return appdials_token or beemetrics_token


def get_current_admin(appdials_token: str | None = Depends(session_cookie)) -> None:
    """所有业务 API 都挂这个依赖。系统里存着 App Store 私钥，看板本身也是敏感数据，
    不做「只读免登录」的折衷。"""
    if not appdials_token or not verify_token(appdials_token):
        raise HTTPException(status_code=401, detail="未登录或会话已过期")
