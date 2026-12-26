"""登录 / 登出 / 改密。JWT 放 httpOnly cookie（SameSite=Lax 足以挡跨站 POST）。"""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..deps import COOKIE_NAME, get_current_admin
from ..models import Admin
from ..schemas import LoginIn, PasswordChangeIn
from ..security import hash_password, issue_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

# 登录限流：进程内滑动窗口。单管理员场景不值得引 Redis。
_attempts: list[float] = []


@router.post("/login")
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    now = time.monotonic()
    _attempts[:] = [t for t in _attempts if now - t < 300]
    if len(_attempts) >= 10:
        raise HTTPException(429, "尝试过于频繁，5 分钟后再试")

    admin = db.get(Admin, 1)
    if admin is None or not verify_password(body.password, admin.password_hash):
        _attempts.append(now)
        raise HTTPException(401, "密码不正确")

    settings = get_settings()
    response.set_cookie(
        COOKIE_NAME, issue_token(),
        max_age=settings.session_days * 86400,
        httponly=True, samesite="lax",
    )
    return {"ok": True}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME)
    response.delete_cookie("beemetrics_token")
    return {"ok": True}


@router.get("/me", dependencies=[Depends(get_current_admin)])
def me():
    return {"ok": True}


@router.post("/password", dependencies=[Depends(get_current_admin)])
def change_password(body: PasswordChangeIn, db: Session = Depends(get_db)):
    admin = db.get(Admin, 1)
    if not verify_password(body.current, admin.password_hash):
        raise HTTPException(400, "当前密码不正确")
    admin.password_hash = hash_password(body.new)
    db.commit()
    return {"ok": True}
