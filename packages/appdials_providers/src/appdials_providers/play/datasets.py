"""State records shared by Play's independently collected data lines."""

from __future__ import annotations

import json
from collections.abc import Callable
from urllib.parse import urlencode

from .._http import PermissionDenied, http_get


def get_json(url: str, headers: dict[str, str], params: dict | None = None) -> dict:
    if params:
        url += "?" + urlencode(params, doseq=True)
    body = json.loads(http_get(url, headers))
    if not isinstance(body, dict):
        raise ValueError("Expected a JSON object from Google Play.")
    return body


def paged_rows(fetch: Callable[[str], dict], field: str, *, max_pages: int = 20,
               next_page: Callable[[dict], str] | None = None) -> list[dict]:
    rows: list[dict] = []
    token = ""
    tokens: set[str] = set()
    for _ in range(max_pages):
        page = fetch(token)
        items = page.get(field, [])
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ValueError("Google Play returned an invalid result page.")
        rows.extend(items)
        token = (next_page(page) if next_page else page.get("nextPageToken")) or ""
        if not token:
            return rows
        if token in tokens:
            raise RuntimeError("Google Play returned a repeated page token.")
        tokens.add(token)
    raise RuntimeError("Google Play exceeded the pagination limit.")


def record_dataset(datasets: dict, name: str, read: Callable[[], list[dict]],
                   observed_at: str, *, detail: str = "", retain_empty: bool = False) -> list[dict] | None:
    """Report the latest check separately from the last successfully stored data."""
    current = dict(datasets.get(name) or {})
    current["observed_at"] = observed_at
    try:
        records = read()
    except PermissionDenied:
        current.update(state="denied", detail="Check the Google Play account's API permissions.")
        records = None
    except (RuntimeError, ValueError, KeyError, OSError) as exc:
        if str(exc).startswith("HTTP 404 "):
            current.update(state="unsupported", detail="This API is unavailable for the current target.")
        else:
            current.update(state="error", detail="The current check could not complete.")
        records = None
    else:
        if records or not retain_empty:
            current["records"] = records
            source_days = [row["date"] for row in records if row.get("date")]
            if source_days:
                current["latest"] = max(source_days)
            else:
                current.pop("latest", None)
        current.update(state="ok" if records else "waiting", detail=detail)
        current["last_success"] = observed_at
    datasets[name] = current
    return records
