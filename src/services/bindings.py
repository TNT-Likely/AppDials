"""Validate identifiers and prevent silently discarded app bindings."""

import re
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import Connection, Target

_SINGLE_TARGET = {"apple": "App Store Connect", "play": "Google Play"}


def normalize_target(provider: str, identifier: str) -> str:
    value = identifier.strip()
    if provider == "github":
        try:
            url = urlsplit(value)
            if url.scheme == "https" and url.netloc.lower() == "github.com":
                value = url.path.strip("/").removesuffix(".git")
        except ValueError:
            value = ""
        shape = r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}"
        if re.fullmatch(shape, value) and value.split("/")[1] not in (".", ".."):
            return value
        message = "Enter a GitHub repository URL or owner/repo."
    elif provider == "apple":
        if re.fullmatch(r"[0-9]{1,24}", value):
            return value
        message = "Enter the numeric Apple App ID."
    elif provider == "play":
        if len(value) <= 255 and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+", value):
            return value
        message = "Enter a Google Play package name, such as com.example.app."
    elif value and len(value) <= 255:
        return value
    else:
        message = "Enter a platform identifier."
    raise HTTPException(400, message)


def require_free_slot(db: Session, conn: Connection, app_id: int, *,
                      exclude: int | None = None, enabling_connection: bool = False) -> None:
    name = _SINGLE_TARGET.get(conn.provider)
    if not name or not (conn.enabled or enabling_connection):
        return
    active = db.query(Target).join(Connection).filter(
        Target.app_id == app_id, Target.enabled.is_(True), Connection.provider == conn.provider,
    )
    if enabling_connection:
        from sqlalchemy import or_
        active = active.filter(or_(Connection.enabled.is_(True), Connection.id == conn.id))
    else:
        active = active.filter(Connection.enabled.is_(True))
    if exclude is not None:
        active = active.filter(Target.id != exclude)
    if active.first() is not None:
        raise HTTPException(409, f"This app already has an active {name} target. "
                                 "Pause the other target in Apps or choose a separate app.")
