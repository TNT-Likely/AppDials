"""Weekly and monthly reports. A link always takes precedence over a signed-in session."""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_admin, session_cookie
from ..models import App, ReportShare, Setting, utcnow
from ..security import report_token, verify_token
from ..services import report, report_shares
from ..services.report_sender import public_url, report_link, share_link

Language = Literal["en", "zh"]
ADMIN = [Depends(get_current_admin)]


def _no_cache(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/api/reports", tags=["reports"], dependencies=[Depends(_no_cache)])


class ShareSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app: str
    cadence: Literal["weekly", "monthly"]
    period: str
    sections: set[str] = Field(min_length=1, max_length=len(report_shares.SHAREABLE))
    include_trends: bool = False


class NewShare(ShareSelection):
    name: str = Field(default="", max_length=80)
    days: int = Field(default=7, ge=1, le=90, strict=True)
    preview_revision: str | None = Field(default=None, min_length=64, max_length=64)


class LegacyWindow(BaseModel):
    days: int = Field(ge=0, le=90, strict=True)


def _check_cadence(cadence: str, lang: str) -> None:
    if cadence not in (report.WEEKLY, report.MONTHLY):
        raise HTTPException(400, "Choose weekly or monthly." if lang == "en" else "cadence 必须是 weekly 或 monthly")


def _check_period(cadence: str, period: str, lang: str) -> None:
    try:
        start, _ = report.period_range(cadence, period)
        if not 1 < start.year < 9999:
            raise ValueError
    except (ValueError, IndexError, OverflowError) as exc:
        raise HTTPException(400, "Invalid report period." if lang == "en" else "周期格式不合法") from exc


def _app(db: Session, key: str, lang: str) -> App:
    app = db.query(App).filter_by(key=key, enabled=True).first()
    if app is None:
        raise HTTPException(404, "App not found." if lang == "en" else "应用不存在")
    return app


def _selection(db: Session, body: ShareSelection, lang: str) -> tuple[App, dict]:
    _check_period(body.cadence, body.period, lang)
    app = _app(db, body.app, lang)
    payload = report.build_report(db, app, body.cadence, body.period, lang=lang)
    if not body.sections.issubset(field["key"] for field in report_shares.fields(payload)):
        raise HTTPException(422, "Refresh the report and select available sections." if lang == "en"
                            else "请刷新报告并选择可用的分享内容。")
    return app, payload


def _link_view(share: ReportShare, app: str, base: str, lang: str) -> dict:
    url = share_link(base, app, share)
    return {**report_shares.describe(share, lang), "url": url if base else url.removeprefix("/")}


@router.get("/periods", dependencies=ADMIN)
def list_periods(cadence: str = Query("weekly"), lang: Language = "zh"):
    _check_cadence(cadence, lang)
    return report.recent_periods(cadence, 12)


@router.get("/shares", dependencies=ADMIN)
def list_shares(app: str, db: Session = Depends(get_db), lang: Language = "zh"):
    row = _app(db, app, lang)
    base = public_url(db)
    links = (db.query(ReportShare)
             .filter(ReportShare.app_id == row.id, ReportShare.expires_at > utcnow())
             .order_by(ReportShare.created_at.desc()))
    return {"links": [_link_view(share, app, base, lang) for share in links],
            "legacy_until": report_shares.legacy_until(db)}


@router.post("/shares/preview", dependencies=ADMIN)
def preview_share(body: ShareSelection, db: Session = Depends(get_db), lang: Language = "zh"):
    _, payload = _selection(db, body, lang)
    preview = report_shares.public_report(payload, body.sections, body.include_trends)
    return {"report": preview, "revision": report_shares.revision(preview)}


@router.post("/shares", dependencies=ADMIN, status_code=201)
def create_share(body: NewShare, db: Session = Depends(get_db), lang: Language = "zh"):
    db.execute(text("BEGIN IMMEDIATE"))
    app, payload = _selection(db, body, lang)
    if body.preview_revision:
        current = report_shares.public_report(payload, body.sections, body.include_trends)
        if body.preview_revision != report_shares.revision(current):
            raise HTTPException(409, "Report changed. Check the new preview before sharing." if lang == "en"
                                else "报告已更新，请确认新的预览内容后再分享。")
    share = report_shares.create(db, app, payload, sections=body.sections, include_trends=body.include_trends,
                                 days=body.days, name=body.name.strip())
    link = _link_view(share, app.key, public_url(db), lang)
    db.commit()
    return link


@router.put("/shares/legacy", dependencies=ADMIN)
def set_legacy_window(body: LegacyWindow, db: Session = Depends(get_db)):
    deadline = utcnow() + timedelta(days=body.days) if body.days else None
    db.merge(Setting(key=report_shares.LEGACY_UNTIL, value=deadline.isoformat() if deadline else None))
    db.commit()
    return {"legacy_until": deadline}


@router.delete("/shares/{share_id}", dependencies=ADMIN)
def revoke_share(share_id: str, db: Session = Depends(get_db)):
    db.query(ReportShare).filter_by(id=share_id).delete(synchronize_session=False)
    db.commit()
    return {"ok": True}


@router.get("/{cadence}/{period}")
def get_report(cadence: str, period: str, app: str, rt: str = Query(""),
               link_token: str | None = Header(default=None, alias="X-Report-Token"),
               appdials_token: str | None = Depends(session_cookie),
               db: Session = Depends(get_db), lang: Language = "zh", legacy: bool = True):
    _check_cadence(cadence, lang)
    token = link_token or rt
    if not token and appdials_token and verify_token(appdials_token):
        _check_period(cadence, period, lang)
        row = _app(db, app, lang)
        payload = report.build_report(db, row, cadence, period, include_daily=True, lang=lang)
        payload["share_fields"] = report_shares.fields(payload)
        # Older clients still read these keys directly during the migration window.
        if legacy and report_shares.legacy_until(db):
            base = public_url(db)
            payload["share_token"] = report_token(app, cadence, period)
            payload["share_url"] = report_link(base, app, cadence, period) if base else None
        return payload

    if token:
        _check_period(cadence, period, lang)
        row = db.query(App).filter_by(key=app, enabled=True).first()
        if row:
            shared = report_shares.open_link(db, row, cadence, period, token, lang)
            if shared:
                return shared
    raise HTTPException(401, "Sign in or use a valid share link." if lang == "en" else "未登录，或分享链接无效")
