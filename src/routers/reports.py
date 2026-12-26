"""周报 / 月报的读取接口。

鉴权是双轨的：管理员 cookie 正常走；订阅消息里的链接带 rt 签名 token，
只解锁「那一期那一个 App」的报告——手机上点开免登录，但换个周期就 401。
share_url 只对管理员回：token 持有者拿不到别期的钥匙。
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_admin, session_cookie
from ..models import App
from ..security import report_token, verify_report_token, verify_token
from ..services import report
from ..services.report_sender import public_url, report_link

router = APIRouter(prefix="/api/reports", tags=["reports"])

CADENCES = ("weekly", "monthly")


def _check_cadence(cadence: str, lang: str) -> None:
    if cadence not in CADENCES:
        raise HTTPException(400, "Choose weekly or monthly." if lang == "en" else "cadence 必须是 weekly 或 monthly")


@router.get("/periods", dependencies=[Depends(get_current_admin)])
def list_periods(cadence: str = Query("weekly"), lang: Literal["en", "zh"] = "zh"):
    _check_cadence(cadence, lang)
    return report.recent_periods(cadence, 12)


@router.get("/{cadence}/{period}")
def get_report(cadence: str, period: str,
               app: str = Query(...),
               rt: str = Query(""),
               appdials_token: str | None = Depends(session_cookie),
               db: Session = Depends(get_db),
               lang: Literal["en", "zh"] = "zh"):
    _check_cadence(cadence, lang)
    is_admin = not rt and bool(appdials_token and verify_token(appdials_token))
    if not is_admin and not verify_report_token(rt, app, cadence, period):
        raise HTTPException(401, "Sign in or use a valid share link." if lang == "en" else "未登录，或分享链接无效")

    # 周期格式合法性由 period_range 把关（解析失败 → 400 而不是 500）
    try:
        report.period_range(cadence, period)
    except (ValueError, IndexError) as exc:
        raise HTTPException(400, "Invalid report period." if lang == "en" else f"周期格式不合法：{period}") from exc

    row = db.query(App).filter(App.key == app, App.enabled.is_(True)).first()
    if row is None:
        raise HTTPException(404, "App not found." if lang == "en" else f"App {app} 不存在")

    payload = report.build_report(db, row, cadence, period, include_daily=is_admin, lang=lang)
    if is_admin:
        # 分享凭据只发给管理员——放进公开响应等于把免登录钥匙广播出去
        base = public_url(db)
        payload["share_token"] = report_token(app, cadence, period)
        payload["share_url"] = report_link(base, app, cadence, period) if base else None
    return payload
