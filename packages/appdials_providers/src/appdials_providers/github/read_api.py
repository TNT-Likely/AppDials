"""Bounded reads shared by the GitHub dashboard collectors."""

from __future__ import annotations

from datetime import datetime
from urllib.parse import urlencode

from .._http import PermissionDenied, http_post_json
from . import collectors


class GitHubRead:
    def __init__(self, repo: str, token: str):
        self.repo = repo
        self.token = token

    def get(self, path: str, **params: str | int) -> object:
        route = path if path.startswith("/") else "/".join(part for part in ("repos", self.repo, path) if part)
        if params:
            route = f"{route}?{urlencode(params)}"
        return collectors.gh_api(route.lstrip("/"), self.token)

    def pages(self, path: str, *, field: str | None = None, per_page: int = 50,
              page_limit: int = 2, **params: str | int) -> tuple[list[dict], bool]:
        """Return the requested pages and whether API completeness was established."""
        records: list[dict] = []
        for page in range(1, page_limit + 1):
            body = self.get(path, per_page=per_page, page=page, **params)
            items = body.get(field) if field and isinstance(body, dict) else body
            if not isinstance(items, list) or any(not isinstance(row, dict) for row in items):
                raise ValueError("GitHub returned an invalid record list.")
            records.extend(items)
            total = body.get("total_count") if field and isinstance(body, dict) else None
            if len(items) < per_page or (isinstance(total, int) and len(records) >= total):
                return records, True
        return records, False

    def graphql(self, query: str, variables: dict) -> dict:
        if not self.token:
            raise PermissionDenied("GitHub GraphQL requires a configured token.")
        data = http_post_json(
            "https://api.github.com/graphql", {"query": query, "variables": variables},
            {
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "appdials",
            },
            timeout=30,
        )
        if not isinstance(data, dict):
            raise ValueError("GitHub returned an invalid GraphQL result.")
        if data.get("errors"):
            error_types = {row.get("type") for row in data["errors"] if isinstance(row, dict)}
            if error_types & {"FORBIDDEN", "NOT_FOUND"}:
                raise PermissionDenied("GitHub did not grant access to this GraphQL resource.")
            raise RuntimeError("GitHub GraphQL returned an error.")
        if not isinstance(data.get("data"), dict):
            raise ValueError("GitHub returned a GraphQL result without data.")
        return data["data"]


def hours_between(start: object, end: object) -> float | None:
    start_at = collectors._parse_iso_dt(start)
    end_at = collectors._parse_iso_dt(end)
    if start_at is None or end_at is None or end_at < start_at:
        return None
    return round((end_at - start_at).total_seconds() / 3600, 2)


def latest_day(records: list[dict], *fields: str) -> str | None:
    dates: list[datetime] = []
    for row in records:
        for field in fields:
            moment = collectors._parse_iso_dt(row.get(field))
            if moment is not None:
                dates.append(moment)
    last = max(dates, default=None)
    return last.date().isoformat() if last is not None else None


def dataset(records: list[dict], *date_fields: str, detail: str = "",
            complete: bool = True) -> dict:
    return {
        "state": "ok", "latest": latest_day(records, *date_fields), "records": records,
        "detail": detail, "complete": complete,
    }


def failure_status(exc: Exception) -> tuple[str, str]:
    message = str(exc).lower()
    if "rate limit" in message or "http 429" in message:
        return "error", "GitHub API rate limit. The last observations are kept."
    if isinstance(exc, PermissionDenied) or any(code in message for code in ("http 401", "http 404")):
        return "denied", "GitHub did not grant access to this dataset or the resource is unavailable."
    return "error", "GitHub read failed. The last observations are kept."
