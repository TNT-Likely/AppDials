"""One opt-in, revocable live profile per app. No anonymous dashboard access."""

import hashlib
import json
import secrets

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_admin
from ..models import App, Setting
from ..services.public_profiles import LABELS, badge, project
from ..services.report_sender import public_url

ADMIN = [Depends(get_current_admin)]
HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def _headers(response: Response):
    response.headers.update(HEADERS)


router = APIRouter(prefix="/api", tags=["profiles"], dependencies=[Depends(_headers)])


class Publication(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    revision: str
    metrics: set[str] = Field(min_length=1, max_length=len(LABELS))
    releases: bool = False
    description: str = Field(default="", max_length=200)
    website: HttpUrl | None = None

    @field_validator("metrics")
    @classmethod
    def known_metrics(cls, values):
        if values - LABELS.keys():
            raise ValueError("Unknown public metric.")
        return values

    @field_validator("website")
    @classmethod
    def safe_link(cls, value):
        if value and (value.scheme != "https" or value.username or value.password):
            raise ValueError("Use a public HTTPS URL without credentials.")
        return value


def _identity(app: App) -> str:
    # SQLite can reuse deleted IDs. A rebind must never inherit a previous grant.
    targets = sorted((t.id, t.created_at, t.connection_id, t.external_id, t.config,
                      t.enabled, t.connection.enabled) for t in app.targets)
    data = json.dumps([app.key, app.created_at, app.name, targets], default=str)
    return hashlib.sha256(data.encode()).hexdigest()


def _current(db: Session, app: App):
    record = db.get(Setting, f"profile:{app.id}")
    state = json.loads(record.value) if record and record.value else {}
    identity = _identity(app)
    revision = hashlib.sha256((identity + state.get("nonce", "")).encode()).hexdigest()
    publication = state.get("publication") if state.get("identity") == identity else None
    return publication, revision


def _admin(db: Session, key: str, revision: str | None = None):
    db.execute(text("BEGIN" if revision is None else "BEGIN IMMEDIATE"))
    app = db.query(App).filter_by(key=key, enabled=True).first()
    if not app:
        raise HTTPException(404, "App not found.")
    current, actual = _current(db, app)
    if revision is not None and revision != actual:
        raise HTTPException(409, "Profile or app changed. Reload and try again.")
    return app, current, actual


def _editor(db, app, publication, revision):
    return {"revision": revision, "publication": publication, "base": public_url(db),
            "preview": project(db, app, set(LABELS), True)}


def _save(db, app, publication):
    row = db.get(Setting, f"profile:{app.id}")
    if row is None:
        row = Setting(key=f"profile:{app.id}")
        db.add(row)
    previous = (json.loads(row.value) if row.value else {}).get("publication")
    if previous and (not publication or previous["slug"] != publication["slug"]):
        db.query(Setting).filter_by(key="profile-url:" + previous["slug"]).delete()
    if publication and (not previous or previous["slug"] != publication["slug"]):
        db.add(Setting(key="profile-url:" + publication["slug"], value=str(app.id)))
    row.value = json.dumps({"identity": _identity(app), "nonce": secrets.token_hex(16),
                            "publication": publication})
    db.flush()
    result = _editor(db, app, *_current(db, app))
    db.commit()
    return result


@router.get("/profiles", dependencies=ADMIN)
def editor(app: str, db: Session = Depends(get_db)):
    return _editor(db, *_admin(db, app))


@router.put("/profiles", dependencies=ADMIN)
def publish(app: str, body: Publication, db: Session = Depends(get_db)):
    target, current, _ = _admin(db, app, body.revision)
    publication = body.model_dump(mode="json", exclude={"revision"})
    publication["slug"] = current["slug"] if current else secrets.token_urlsafe(18)
    return _save(db, target, publication)


@router.delete("/profiles", dependencies=ADMIN)
def revoke(app: str, revision: str, db: Session = Depends(get_db)):
    target, _, _ = _admin(db, app, revision)
    return _save(db, target, None)


def _published(db: Session, slug: str):
    db.execute(text("BEGIN"))
    link = db.get(Setting, "profile-url:" + slug)
    app = db.get(App, int(link.value)) if link and link.value else None
    publication = _current(db, app)[0] if app and app.enabled else None
    if not publication or publication["slug"] != slug:
        raise HTTPException(404, "Profile unavailable.", headers=HEADERS)
    return app, publication


@router.get("/public/{slug}")
def profile(slug: str, db: Session = Depends(get_db)):
    app, selection = _published(db, slug)
    return {**project(db, app, set(selection["metrics"]), selection["releases"]),
            "description": selection["description"], "website": selection["website"]}


@router.get("/public/{slug}/badges/{metric}.svg")
def profile_badge(slug: str, metric: str, db: Session = Depends(get_db)):
    app, selection = _published(db, slug)
    if metric not in selection["metrics"]:
        raise HTTPException(404, "Badge unavailable.", headers=HEADERS)
    card = project(db, app, {metric}, False)["metrics"][metric]
    return Response(badge(metric, card), media_type="image/svg+xml", headers=HEADERS)
