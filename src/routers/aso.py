"""ASO keyword/country tracking configuration and manual ASO refresh endpoints."""

from __future__ import annotations

import json
import re
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query
from pydantic import AliasChoices, BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import bootstrap
from ..database import get_db
from ..deps import get_current_admin
from ..models import App, CollectorConfig, Connection, Setting, Target
from ..services import runner

router = APIRouter(
    prefix="/api/aso",
    tags=["aso"],
    dependencies=[Depends(get_current_admin)],
)

ASO_SETTING_KEY = "aso_keywords"
DEFAULT_COUNTRIES = ("cn", "us")
MAX_COUNTRIES = 5
MAX_KEYWORDS = 20
MAX_KEYWORD_LEN = 60
_COUNTRY_RE = re.compile(r"^[a-z]{2}$")


def _load_all_aso_configs(db: Session) -> dict[str, object]:
    row = db.get(Setting, ASO_SETTING_KEY)
    if row is None or not row.value:
        return {}
    try:
        parsed = json.loads(row.value)
    except (TypeError, ValueError):
        return {}
    return dict(parsed) if isinstance(parsed, dict) else {}


def _normalize_stored_entry(entry: object) -> dict[str, list[str]]:
    if not isinstance(entry, dict):
        return {"countries": list(DEFAULT_COUNTRIES), "keywords": []}

    countries: list[str] = []
    seen_countries: set[str] = set()
    raw_countries = entry.get("countries")
    if isinstance(raw_countries, (list, tuple)):
        for item in raw_countries:
            if not isinstance(item, str):
                continue
            cc = item.strip().lower()
            if _COUNTRY_RE.fullmatch(cc) and cc not in seen_countries:
                seen_countries.add(cc)
                countries.append(cc)
                if len(countries) >= MAX_COUNTRIES:
                    break
    if not countries:
        countries = list(DEFAULT_COUNTRIES)

    keywords: list[str] = []
    seen_keywords: set[str] = set()
    raw_keywords = entry.get("keywords")
    if isinstance(raw_keywords, (list, tuple)):
        for item in raw_keywords:
            if not isinstance(item, str):
                continue
            kw = item.strip()
            if not kw or len(kw) > MAX_KEYWORD_LEN:
                continue
            folded = kw.casefold()
            if folded not in seen_keywords:
                seen_keywords.add(folded)
                keywords.append(kw)
                if len(keywords) >= MAX_KEYWORDS:
                    break

    return {"countries": countries, "keywords": keywords}


def get_aso_config(db: Session, app_key: str) -> dict[str, list[str]]:
    """Return normalized ASO config ``{"countries": [...], "keywords": [...]}`` for ``app_key``."""
    key = (app_key or "").strip()
    if not key:
        return {"countries": list(DEFAULT_COUNTRIES), "keywords": []}
    store = _load_all_aso_configs(db)
    return _normalize_stored_entry(store.get(key))


class AsoKeywordsIn(BaseModel):
    app: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        validation_alias=AliasChoices("app", "app_key")
    )
    countries: list[str] = Field(default_factory=lambda: list(DEFAULT_COUNTRIES))
    keywords: list[str] = Field(default_factory=list)

    @field_validator("countries")
    @classmethod
    def validate_countries(cls, values: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for raw in values:
            cc = raw.strip().lower()
            if not _COUNTRY_RE.fullmatch(cc):
                raise ValueError(
                    f"Invalid ISO country code: {raw!r}. Use 2-letter lowercase codes like 'cn' or 'us'."
                )
            if cc not in seen:
                seen.add(cc)
                out.append(cc)
        if not out:
            raise ValueError("Select at least 1 country.")
        if len(out) > MAX_COUNTRIES:
            raise ValueError(f"At most {MAX_COUNTRIES} countries are allowed.")
        return out

    @field_validator("keywords")
    @classmethod
    def validate_keywords(cls, values: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for raw in values:
            kw = raw.strip()
            if not kw:
                raise ValueError("Keywords must not be empty.")
            if len(kw) > MAX_KEYWORD_LEN:
                raise ValueError(f"Each keyword must be at most {MAX_KEYWORD_LEN} characters.")
            folded = kw.casefold()
            if folded not in seen:
                seen.add(folded)
                out.append(kw)
        if len(out) > MAX_KEYWORDS:
            raise ValueError(f"At most {MAX_KEYWORDS} keywords are allowed.")
        return out


class AsoRefreshIn(BaseModel):
    app: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] | None = Field(
        default=None,
        validation_alias=AliasChoices("app", "app_key"),
    )


def _require_enabled_app(db: Session, app_key: str) -> App:
    key = (app_key or "").strip()
    if not key:
        raise HTTPException(404, "App not found.")
    app = db.query(App).filter(App.key == key, App.enabled.is_(True)).first()
    if app is None:
        raise HTTPException(404, f"App「{key}」不存在")
    return app


def _find_enabled_aso_collector(db: Session, app_id: int) -> CollectorConfig | None:
    return (
        db.query(CollectorConfig)
        .join(Target, CollectorConfig.target_id == Target.id)
        .join(Connection, Target.connection_id == Connection.id)
        .filter(
            Target.app_id == app_id,
            Target.enabled.is_(True),
            Connection.provider == "apple",
            Connection.enabled.is_(True),
            CollectorConfig.collector_key == "apple.aso",
            CollectorConfig.enabled.is_(True),
        )
        .order_by(Target.id, CollectorConfig.id)
        .first()
    )


def _find_enabled_apple_targets(db: Session, app_id: int) -> list[Target]:
    return (
        db.query(Target)
        .join(Connection, Target.connection_id == Connection.id)
        .filter(
            Target.app_id == app_id,
            Target.enabled.is_(True),
            Connection.provider == "apple",
            Connection.enabled.is_(True),
        )
        .order_by(Target.id)
        .all()
    )


@router.get("/keywords")
def get_aso_keywords(app: str = Query(min_length=1), db: Session = Depends(get_db)):
    selected = _require_enabled_app(db, app)
    cfg = get_aso_config(db, selected.key)
    return {
        "app": selected.key,
        "countries": cfg["countries"],
        "keywords": cfg["keywords"],
    }


@router.put("/keywords")
def save_aso_keywords(body: AsoKeywordsIn, db: Session = Depends(get_db)):
    db.execute(text("BEGIN IMMEDIATE"))
    if Setting.is_sample(db):
        raise HTTPException(403, "ASO configuration changes are disabled in sample instances.")
    selected = _require_enabled_app(db, body.app)
    store = _load_all_aso_configs(db)
    entry = {"countries": list(body.countries), "keywords": list(body.keywords)}
    store[selected.key] = entry
    encoded = json.dumps(store, ensure_ascii=False)
    row = db.get(Setting, ASO_SETTING_KEY)
    if row is None:
        db.add(Setting(key=ASO_SETTING_KEY, value=encoded))
    else:
        row.value = encoded
    db.commit()
    return {
        "app": selected.key,
        "countries": entry["countries"],
        "keywords": entry["keywords"],
    }


@router.post("/refresh")
def refresh_aso(
    background: BackgroundTasks,
    app: str | None = Query(default=None),
    body: AsoRefreshIn | None = Body(default=None),
    db: Session = Depends(get_db),
):
    app_key = (app or "").strip() or (body.app if body and body.app else "")
    if not app_key:
        raise HTTPException(422, "app is required.")

    if Setting.is_sample(db):
        raise HTTPException(403, "Live collection is disabled in sample instances.")

    selected = _require_enabled_app(db, app_key)
    cfg = _find_enabled_aso_collector(db, selected.id)
    if cfg is None:
        targets = _find_enabled_apple_targets(db, selected.id)
        if not targets:
            raise HTTPException(404, "No active App Store connection for this app.")
        target_ids = [t.id for t in targets]
        existing_count = (
            db.query(CollectorConfig)
            .filter(
                CollectorConfig.collector_key == "apple.aso",
                CollectorConfig.target_id.in_(target_ids),
            )
            .count()
        )
        if existing_count < len(target_ids):
            if db.in_transaction():
                db.rollback()
            bootstrap.reconcile_collectors()
        else:
            raise HTTPException(404, "The apple.aso collector is disabled for this app.")

    if db.in_transaction():
        db.rollback()

    db.execute(text("BEGIN IMMEDIATE"))
    if Setting.is_sample(db):
        raise HTTPException(403, "Live collection is disabled in sample instances.")
    selected = _require_enabled_app(db, app_key)
    cfg = _find_enabled_aso_collector(db, selected.id)
    if cfg is None:
        raise HTTPException(404, "Active apple.aso collector not found for this app.")
    selected_key = selected.key
    run_id, task = runner.prepare(db, cfg.id, "manual")
    if task:
        background.add_task(task)
    return {"run_id": run_id, "app": selected_key}
