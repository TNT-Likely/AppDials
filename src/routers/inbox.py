"""Search the two store review feeds and keep local decisions separate from replies."""

from __future__ import annotations

import json
import re
import uuid
from datetime import date, timedelta
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AliasChoices, BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import _paths  # noqa: F401
from appdials_providers import CollectContext, MissingCredential
from appdials_providers._http import PermissionDenied
from appdials_providers.apple import actions as apple_actions
from appdials_providers.github import actions as github_actions
from appdials_providers.play import actions as play_actions

from ..config import get_settings
from ..database import get_db
from ..deps import get_current_admin
from ..models import App, Connection, ReviewTriage, Setting, Target
from ..services.credentials import credentials_for
from ..services.dashboard.reader import StateReader
from ..services.dashboard.rebuild import rebuild_app
from ..services.signals import ordered_apps, utc_today
from ..services.stores import DbStateStore, FsRawStore, ProviderRunLogger
from .boards import _resolve_app

router = APIRouter(prefix="/api/inbox", tags=["reviews"], dependencies=[Depends(get_current_admin)])
Source = Literal["ios", "play"]
PROVIDERS = {"ios": "apple", "play": "play"}
TEMPLATES_SETTING_KEY = "reply_templates"
MAX_TEMPLATES = 20
PLAY_REPLY_MAX_CHARS = 350

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

DEFAULT_REPLY_TEMPLATES: list[dict[str, str]] = [
    {
        "id": "thanks",
        "title": "感谢支持 / Thank you",
        "body": "感谢您的支持与好评！我们会继续打磨体验，欢迎随时反馈建议。\n"
                "Thank you for your support! We'll keep improving the app.",
    },
    {
        "id": "fixed",
        "title": "已修复 / Fixed in update",
        "body": "感谢反馈！我们已在新版本中修复了该问题，请更新后重试；如仍有异常欢迎随时告知。\n"
                "Thanks for reporting! This issue has been fixed in the latest update—please update and try again.",
    },
    {
        "id": "investigating",
        "title": "排查中 / Investigating",
        "body": "感谢反馈，非常抱歉带来不便！我们正在定位该问题，如方便请提供触发步骤或设备型号以便尽快修复。\n"
                "Sorry for the trouble! We're investigating this issue and will work on a fix soon.",
    },
    {
        "id": "feature",
        "title": "需求已记录 / Feature noted",
        "body": "感谢您的建议！我们已记录到后续规划中，会在后续版本评估支持。\n"
                "Thanks for the suggestion! We've logged your feedback for future updates.",
    },
]


def _reviews(reader: StateReader, source: Source):
    external_id = reader.apple_id if source == "ios" else reader.play_package
    data = reader.target(PROVIDERS[source], "reviews", {}) if external_id else {}
    return external_id, (data or {}).get("reviews") or {}


def _resolve_store_target(
    db: Session,
    app: App,
    source: Source,
    external_id: str | None = None,
) -> tuple[Target, Connection]:
    provider = PROVIDERS[source]
    target = (
        db.query(Target)
        .join(Connection)
        .filter(
            Target.app_id == app.id,
            Target.enabled.is_(True),
            Connection.provider == provider,
            Connection.enabled.is_(True),
        )
        .order_by(Target.id)
        .first()
    )
    if target is None or (external_id is not None and target.external_id != external_id):
        raise HTTPException(404, "This review is no longer available.")
    return target, target.connection


def _resolve_main_github_target(db: Session, app: App) -> tuple[Target | None, Connection | None]:
    targets = (
        db.query(Target)
        .join(Connection)
        .filter(
            Target.app_id == app.id,
            Target.enabled.is_(True),
            Connection.provider == "github",
            Connection.enabled.is_(True),
        )
        .order_by(Target.id)
        .all()
    )
    chosen: Target | None = None
    for target in targets:
        try:
            cfg = json.loads(target.config or "{}")
        except ValueError:
            cfg = {}
        if chosen is None or cfg.get("main"):
            chosen = target
    if chosen is None:
        return None, None
    return chosen, chosen.connection


def _build_action_context(
    conn: Connection,
    target: Target,
    app: App,
    state_store: DbStateStore,
) -> CollectContext:
    settings = get_settings()
    raw_subdir = f"{conn.provider}/{conn.key}/{target.external_id}"
    return CollectContext(
        cred=credentials_for(conn),
        raw=FsRawStore(settings.raw_dir / raw_subdir),
        state=state_store,
        conn_state=DbStateStore(f"{conn.provider}:{conn.key}"),
        log=ProviderRunLogger(),
        external_id=target.external_id,
        options={"app_name": app.key},
    )


def _permission_detail(exc: PermissionDenied, fallback: str) -> str:
    msg = str(exc).strip()
    if not msg or msg.startswith("HTTP 403"):
        return fallback
    return msg[:500]


def _redact_pii(text_value: str) -> str:
    return _EMAIL_RE.sub("[redacted-email]", text_value or "").strip()


def _decision(row: ReviewTriage | None, today: date) -> dict:
    later = row and row.snoozed_until and row.snoozed_until > today
    return {
        "state": "done" if row and row.done else "later" if later else "open",
        "snoozed_until": row.snoozed_until if later else None,
        "tags": json.loads(row.tags) if row else [],
        "fixed_in": row.fixed_in if row else "",
        "revision": row.revision if row else 0,
    }


def _items(db: Session, app: str, source: Source | None, today: date):
    apps = [_resolve_app(db, app)] if app else ordered_apps(db)
    for selected in apps:
        reader = StateReader(db, selected)
        decisions = {(row.source, row.external_id, row.review_id): row
                     for row in db.query(ReviewTriage).filter_by(app_id=selected.id)}
        for store in [source] if source else PROVIDERS:
            external_id, reviews = _reviews(reader, store)
            for key, review in reviews.items():
                row = decisions.get((store, external_id, key))
                reply_text = review.get("response_body") or review.get("reply_text") or ""
                yield {
                    "app": selected.key, "app_key": selected.key, "name": selected.name,
                    "source": store, "external_id": external_id,
                    "id": key, "review_id": key, "external_review_id": key,
                    "response_id": review.get("response_id"),
                    "date": (review.get("created") or review.get("submitted") or "")[:10],
                    "rating": review.get("rating"),
                    "title": review.get("title") or "",
                    "text": review.get("body") or review.get("text") or "",
                    "language": review.get("reviewer_language") or "",
                    "territory": review.get("territory") or "",
                    "device": review.get("device") or "",
                    "version": str(review.get("app_version") or review.get("version_code") or ""),
                    "build": str(review.get("version_code") or ""),
                    "responded": bool(review.get("responded")),
                    "reply": reply_text,
                    "reply_text": reply_text,
                    "response_date": review.get("response_date") or review.get("reply_updated") or "",
                    **_decision(row, today),
                }


@router.get("")
def inbox(app: str = "", source: Source | None = None, state: Literal["open", "later", "done", "all"] = "open",
          rating: Literal["1", "2", "3", "4", "5", "low"] | None = None,
          reply: Literal["yes", "no"] | None = None, language: str = "", version: str = "",
          tag: str = "", q: str = "", days: int | None = Query(None, ge=1, le=365),
          offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
          db: Session = Depends(get_db)):
    today = utc_today()
    start = (today - timedelta(days=days - 1)).isoformat() if days else None
    needle = q.strip().casefold()
    counts = {"open": 0, "later": 0, "done": 0, "all": 0}
    tags, languages, versions = set(), set(), set()
    matches = []
    db.execute(text("BEGIN"))
    for item in _items(db, app, source, today):
        tags.update(item["tags"])
        if item["language"]:
            languages.add(item["language"])
        if item["version"]:
            versions.add(item["version"])
        if start and not start <= item["date"] <= today.isoformat():
            continue
        if rating == "low" and item["rating"] not in (1, 2):
            continue
        if rating and rating != "low" and str(item["rating"]) != rating:
            continue
        if reply and item["responded"] != (reply == "yes"):
            continue
        if language and item["language"] != language:
            continue
        if version and version not in (item["version"], item["build"]):
            continue
        if tag and tag not in item["tags"]:
            continue
        if needle and needle not in " ".join([item["title"], item["text"], item["fixed_in"], *item["tags"]]).casefold():
            continue
        counts[item["state"]] += 1
        counts["all"] += 1
        if state == "all" or item["state"] == state:
            matches.append(item)
    db.commit()
    matches.sort(key=lambda r: (r["date"], r["app"], r["source"], r["id"]), reverse=True)
    return {"today": today, "items": matches[offset:offset + limit], "counts": counts,
            "tags": sorted(tags), "languages": sorted(languages), "versions": sorted(versions, reverse=True)}


class Edit(BaseModel):
    app: str
    source: Source
    external_id: str
    id: str
    revision: int = Field(ge=0)
    state: Literal["open", "later", "done"]
    snoozed_until: date | None = None
    tags: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]] = Field(max_length=8)
    fixed_in: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]


@router.put("")
def edit_review(edit: Edit, db: Session = Depends(get_db)):
    today = utc_today()
    if edit.state == "later" and (not edit.snoozed_until or edit.snoozed_until <= today):
        raise HTTPException(400, "Choose a future date.")
    # Lock before checking the binding and revision. A stale tab must not assign
    # its notes to a different store account that happens to reuse a review id.
    db.execute(text("BEGIN IMMEDIATE"))
    app = _resolve_app(db, edit.app)
    external_id, reviews = _reviews(StateReader(db, app), edit.source)
    if external_id != edit.external_id or edit.id not in reviews:
        raise HTTPException(404, "This review is no longer available.")
    identity = (app.id, edit.source, external_id, edit.id)
    row = db.get(ReviewTriage, identity)
    current = _decision(row, today)
    updates = {"state": edit.state, "tags": list(dict.fromkeys(edit.tags)), "fixed_in": edit.fixed_in,
               "snoozed_until": edit.snoozed_until if edit.state == "later" else None}
    if all(current[key] == value for key, value in updates.items()):
        return current
    if edit.revision != current["revision"]:
        raise HTTPException(409, "This review changed. Refresh and try again.")
    if not row:
        row = ReviewTriage(app_id=app.id, source=edit.source, external_id=external_id, review_id=edit.id)
        db.add(row)
    row.done = edit.state == "done"
    row.snoozed_until = updates["snoozed_until"]
    row.fixed_in = edit.fixed_in
    row.tags = json.dumps(updates["tags"], ensure_ascii=False)
    row.revision = edit.revision + 1
    db.commit()
    return _decision(row, today)


# ── Direct Store Review Reply ────────────────────────────────────────────


class ReplyIn(BaseModel):
    app: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        validation_alias=AliasChoices("app", "app_key")
    )
    source: Source
    external_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] | None = None
    id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        validation_alias=AliasChoices("id", "review_id", "external_review_id")
    )
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5970)]

    @model_validator(mode="after")
    def validate_source_limits(self):
        if self.source == "play" and len(self.body) > PLAY_REPLY_MAX_CHARS:
            raise ValueError(
                f"Google Play review replies are limited to {PLAY_REPLY_MAX_CHARS} characters."
            )
        return self


@router.post("/reply")
def reply_review(payload: ReplyIn, db: Session = Depends(get_db)):
    if Setting.is_sample(db):
        raise HTTPException(403, "Store replies are disabled in sample instances.")

    app = _resolve_app(db, payload.app)
    target, conn = _resolve_store_target(db, app, payload.source, payload.external_id)
    provider = PROVIDERS[payload.source]
    external_id = target.external_id
    app_id = app.id
    app_key = app.key

    state_store = DbStateStore(f"{provider}:{conn.key}:{external_id}", app_id=app_id)
    store_data = state_store.load("reviews", {})
    reviews = store_data.get("reviews") if isinstance(store_data, dict) else None
    if not isinstance(reviews, dict) or payload.id not in reviews:
        raise HTTPException(404, "This review is no longer available.")
    review = reviews[payload.id]

    ctx = _build_action_context(conn, target, app, state_store)
    # Release any SQLite read transaction before calling upstream store APIs.
    db.commit()

    response_id = review.get("response_id")
    try:
        if payload.source == "ios":
            res = apple_actions.reply_review(
                ctx,
                payload.id,
                payload.body,
                existing_response_id=response_id,
            )
            reply_text = res.get("response_body") or payload.body
            response_date = res.get("response_date")
            if res.get("response_id"):
                response_id = res["response_id"]
        else:
            res = play_actions.reply_review(ctx, external_id, review.get("api_id") or payload.id, payload.body)
            reply_text = res.get("reply_text") or payload.body
            response_date = res.get("last_edited")
    except PermissionDenied as exc:
        fallback = (
            "App Store Connect API key lacks permission to reply to reviews. "
            "Ensure the key has Customer Support, App Manager, or Admin role."
            if payload.source == "ios"
            else "Google Play service account lacks permission to reply to reviews. "
                 "Enable Google Play Android Developer API and grant Reply to reviews in Play Console."
        )
        raise HTTPException(403, _permission_detail(exc, fallback)) from exc
    except MissingCredential as exc:
        raise HTTPException(400, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(502, f"Store reply failed: {str(exc)[:400]}") from exc

    # Re-read the latest reviews state to avoid clobbering concurrent collection runs.
    latest_store = state_store.load("reviews", {})
    if not isinstance(latest_store, dict):
        latest_store = {}
    latest_reviews = latest_store.get("reviews")
    if not isinstance(latest_reviews, dict):
        latest_reviews = {}
        latest_store["reviews"] = latest_reviews

    updated_review = dict(latest_reviews.get(payload.id) or review)
    updated_review["responded"] = True
    if payload.source == "ios":
        updated_review["response_body"] = reply_text
        updated_review["response_date"] = response_date
        if response_id:
            updated_review["response_id"] = response_id
    else:
        updated_review["reply_text"] = reply_text
        updated_review["reply_updated"] = response_date
    latest_reviews[payload.id] = updated_review
    state_store.save("reviews", latest_store)

    db.expire_all()
    refreshed_app = db.get(App, app_id)
    if refreshed_app is not None and refreshed_app.enabled:
        rebuild_app(db, refreshed_app)

    return {
        "ok": True,
        "app": app_key,
        "app_key": app_key,
        "source": payload.source,
        "external_id": external_id,
        "id": payload.id,
        "review_id": payload.id,
        "responded": True,
        "reply": reply_text,
        "reply_text": reply_text,
        "response_id": response_id,
        "response_date": response_date,
    }


# ── Reply Templates ──────────────────────────────────────────────────────


class ReplyTemplate(BaseModel):
    id: Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)] = ""
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class TemplatesIn(BaseModel):
    templates: list[ReplyTemplate] = Field(max_length=MAX_TEMPLATES)


def _read_templates(db: Session) -> list[dict[str, str]]:
    row = db.get(Setting, TEMPLATES_SETTING_KEY)
    if row is None or row.value is None:
        return [dict(item) for item in DEFAULT_REPLY_TEMPLATES]
    try:
        parsed = json.loads(row.value)
    except ValueError:
        return [dict(item) for item in DEFAULT_REPLY_TEMPLATES]
    if not isinstance(parsed, list):
        return [dict(item) for item in DEFAULT_REPLY_TEMPLATES]
    out: list[dict[str, str]] = []
    for item in parsed[:MAX_TEMPLATES]:
        if isinstance(item, dict) and item.get("title") and item.get("body"):
            out.append({
                "id": str(item.get("id") or uuid.uuid4().hex[:8]),
                "title": str(item["title"]),
                "body": str(item["body"]),
            })
    return out


@router.get("/templates")
def get_templates(db: Session = Depends(get_db)):
    return {"templates": _read_templates(db)}


@router.put("/templates")
def put_templates(
    payload: TemplatesIn | Annotated[list[ReplyTemplate], Field(max_length=MAX_TEMPLATES)],
    db: Session = Depends(get_db),
):
    items = payload.templates if isinstance(payload, TemplatesIn) else payload
    if len(items) > MAX_TEMPLATES:
        raise HTTPException(422, f"At most {MAX_TEMPLATES} reply templates are allowed.")
    seen_ids: set[str] = set()
    cleaned: list[dict[str, str]] = []
    for item in items:
        tpl_id = item.id or uuid.uuid4().hex[:8]
        while tpl_id in seen_ids:
            tpl_id = uuid.uuid4().hex[:8]
        seen_ids.add(tpl_id)
        cleaned.append({"id": tpl_id, "title": item.title, "body": item.body})

    encoded = json.dumps(cleaned, ensure_ascii=False)
    row = db.get(Setting, TEMPLATES_SETTING_KEY)
    if row is None:
        db.add(Setting(key=TEMPLATES_SETTING_KEY, value=encoded))
    else:
        row.value = encoded
    db.commit()
    return {"templates": cleaned}


# ── Anonymized GitHub Issue Draft & Direct Creation ──────────────────────


class IssueDraftIn(BaseModel):
    app: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        validation_alias=AliasChoices("app", "app_key")
    )
    source: Source
    external_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] | None = None
    id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        validation_alias=AliasChoices("id", "review_id", "external_review_id")
    )
    create: bool | None = None
    mode: Literal["draft", "create"] | None = None
    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=256)] | None = None
    body: Annotated[str, StringConstraints(strip_whitespace=True, max_length=16000)] | None = None
    labels: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]] = Field(
        default_factory=list, max_length=10
    )

    @property
    def should_create(self) -> bool:
        if self.mode is not None:
            return self.mode == "create"
        return bool(self.create)


def _build_anonymized_issue(
    app: App,
    source: Source,
    review: dict,
    triage: ReviewTriage | None,
) -> tuple[str, str]:
    """Build an anonymized Markdown issue draft with zero reviewer identity/PII."""
    platform_short = "iOS" if source == "ios" else "Play"
    platform_label = "App Store (iOS)" if source == "ios" else "Google Play (Android)"

    rating = review.get("rating")
    rating_str = f"{rating}★ ({rating}/5)" if rating else "N/A"

    review_title = _redact_pii(str(review.get("title") or ""))
    review_text = _redact_pii(str(review.get("body") or review.get("text") or ""))
    review_date = str(review.get("created") or review.get("submitted") or "")[:10]

    app_version = str(review.get("app_version") or "").strip()
    version_code = str(review.get("version_code") or "").strip()
    if app_version and version_code and app_version != version_code:
        version_str = f"{app_version} ({version_code})"
    else:
        version_str = app_version or version_code

    device = str(review.get("device") or "").strip()
    territory = str(review.get("territory") or "").strip()
    language = str(review.get("reviewer_language") or "").strip()

    tags: list[str] = []
    fixed_in = ""
    if triage is not None:
        try:
            parsed_tags = json.loads(triage.tags or "[]")
            if isinstance(parsed_tags, list):
                tags = [str(t).strip() for t in parsed_tags if str(t).strip()]
        except ValueError:
            tags = []
        fixed_in = (triage.fixed_in or "").strip()

    if review_title:
        snippet = review_title[:80]
        draft_title = f"[{platform_short}] {snippet}"
    elif review_text:
        first_line = next((line.strip() for line in review_text.splitlines() if line.strip()), "")
        snippet = (first_line[:72] + "…") if len(first_line) > 72 else first_line
        draft_title = f"[{platform_short}] {snippet}" if snippet else f"[{platform_short}] Store review feedback"
    else:
        draft_title = f"[{platform_short}] Store review feedback ({rating_str})"

    meta_lines = [
        f"- **App**: {app.name}",
        f"- **Store**: {platform_label}",
        f"- **Rating**: {rating_str}",
    ]
    if version_str:
        meta_lines.append(f"- **Version**: {version_str}")
    if device:
        meta_lines.append(f"- **Device**: {device}")
    if review_date:
        meta_lines.append(f"- **Date**: {review_date}")
    if territory:
        meta_lines.append(f"- **Territory**: {territory}")
    if language:
        meta_lines.append(f"- **Language**: {language}")
    if tags:
        meta_lines.append(f"- **Tags**: {', '.join(tags)}")
    if fixed_in:
        meta_lines.append(f"- **Target Fix**: {fixed_in}")

    quote_lines: list[str] = []
    if review_title:
        quote_lines.append(f"> **{review_title}**")
        if review_text:
            quote_lines.append(">")
    if review_text:
        for line in review_text.splitlines():
            quote_lines.append(f"> {line}" if line.strip() else ">")
    if not quote_lines:
        quote_lines.append("> *(No review text)*")

    draft_body = "\n".join([
        "## Store Review Feedback (Anonymized)",
        "",
        *meta_lines,
        "",
        "### Review",
        "",
        *quote_lines,
        "",
        "---",
        "*Anonymized draft generated by AppDials (reviewer identity omitted).*",
    ])
    return draft_title, draft_body


@router.post("/github-issue")
def review_github_issue(payload: IssueDraftIn, db: Session = Depends(get_db)):
    app = _resolve_app(db, payload.app)
    target, conn = _resolve_store_target(db, app, payload.source, payload.external_id)
    provider = PROVIDERS[payload.source]
    external_id = target.external_id

    state_store = DbStateStore(f"{provider}:{conn.key}:{external_id}", app_id=app.id)
    store_data = state_store.load("reviews", {})
    reviews = store_data.get("reviews") if isinstance(store_data, dict) else None
    if not isinstance(reviews, dict) or payload.id not in reviews:
        raise HTTPException(404, "This review is no longer available.")
    review = reviews[payload.id]

    triage = db.get(ReviewTriage, (app.id, payload.source, external_id, payload.id))
    draft_title, draft_body = _build_anonymized_issue(app, payload.source, review, triage)

    final_title = (payload.title or "").strip() or draft_title
    final_body = (payload.body or "").strip() or draft_body
    final_labels = list(dict.fromkeys(payload.labels))

    gh_target, gh_conn = _resolve_main_github_target(db, app)
    repo = gh_target.external_id if gh_target is not None else None
    github_token = (
        (credentials_for(gh_conn).get("GITHUB_TOKEN") or "").strip()
        if gh_conn is not None
        else ""
    )
    is_sample = Setting.is_sample(db)
    can_create_direct = bool(repo and github_token and not is_sample)

    create_url: str | None = None
    if repo:
        params: dict[str, str] = {
            "title": final_title,
            "body": final_body[:4000],
        }
        if final_labels:
            params["labels"] = ",".join(final_labels)
        create_url = f"https://github.com/{repo}/issues/new?{urlencode(params)}"

    if not payload.should_create:
        return {
            "created": False,
            "repo": repo,
            "title": final_title,
            "body": final_body,
            "labels": final_labels,
            "create_url": create_url,
            "can_create_direct": can_create_direct,
        }

    if is_sample:
        raise HTTPException(403, "Creating GitHub issues is disabled in sample instances.")
    if not repo or gh_target is None or gh_conn is None:
        raise HTTPException(400, "Bind a GitHub repository to this app before creating an issue.")
    if not github_token:
        raise HTTPException(
            403,
            "Configure a GitHub token with Issues write access to create issues directly.",
        )

    gh_state = DbStateStore(f"github:{gh_conn.key}:{repo}", app_id=app.id)
    ctx = _build_action_context(gh_conn, gh_target, app, gh_state)
    db.commit()

    try:
        created = github_actions.create_issue(
            ctx,
            repo,
            final_title,
            final_body,
            labels=final_labels or None,
        )
    except PermissionDenied as exc:
        raise HTTPException(
            403,
            _permission_detail(
                exc,
                "GitHub token lacks permission to create issues in this repository. "
                "Grant Issues write access on the token.",
            ),
        ) from exc
    except MissingCredential as exc:
        raise HTTPException(400, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(502, f"GitHub issue creation failed: {str(exc)[:400]}") from exc

    return {
        "created": True,
        "repo": repo,
        "number": created.get("number"),
        "url": created.get("html_url"),
        "title": created.get("title") or final_title,
    }
