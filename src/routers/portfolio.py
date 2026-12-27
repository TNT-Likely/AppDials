"""The All apps page: what needs attention, each app's latest numbers and like-for-like rankings."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_admin
from ..services import brief_sender, portfolio
from ..services.dashboard.rebuild import current_meta
from ..services.signals import ordered_apps

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"],
                   dependencies=[Depends(get_current_admin)])


@router.get("")
def get_portfolio(db: Session = Depends(get_db)):
    # Same rule as the per-app boards: an app's numbers are refreshed on first
    # read once a day, so the page never shows a slice that is a day or older.
    for app in ordered_apps(db):
        current_meta(db, app)
    payload = portfolio.build(db)
    payload["brief"] = brief_sender.summary(db)
    return payload
