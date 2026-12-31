"""Release asset counters and conservative, timestamped download evidence."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from .collectors import _parse_iso_dt, asset_download_count, classify_asset_platform
from .read_api import GitHubRead, dataset, failure_status


def _architecture(name: str) -> str | None:
    match = re.search(r"(?<![a-z0-9])(aarch64|arm64|armv7a?|armeabi-v7a|x86_64|x86-64|amd64|x64|i[3-6]86|x86|universal)(?![a-z0-9])",
                      name.lower())
    if match is None:
        return None
    arch = match.group()
    if arch in {"aarch64", "arm64"}:
        return "arm64"
    if arch in {"amd64", "x64", "x86_64", "x86-64"}:
        return "x86_64"
    if arch in {"armv7", "armv7a", "armeabi-v7a"}:
        return "armv7"
    return "universal" if arch == "universal" else "x86"


def _asset_rows(release: dict, assets: list[dict], sampled_at: str) -> tuple[list[dict], bool]:
    rows = []
    seen = set()
    valid = True
    for item in assets:
        asset_id = item.get("id")
        name = item.get("name")
        count = asset_download_count(item)
        if type(asset_id) is not int or not isinstance(name, str) or count is None or asset_id in seen:
            valid = False
            continue
        seen.add(asset_id)
        rows.append({
            "asset_id": asset_id, "release_id": release["id"], "tag": release["tag_name"],
            "asset": name, "platform": classify_asset_platform(name),
            "architecture": _architecture(name),
            "download_count": count, "published_at": release["published_at"],
            "asset_created_at": item.get("created_at"), "observed_at": sampled_at,
            "url": item.get("browser_download_url"),
        })
    return rows, valid


def window_evidence(release: dict, now: datetime) -> list[dict]:
    """Only subtract like-for-like cumulative counters from within the window."""
    published = _parse_iso_dt(release.get("published_at"))
    if published is None:
        return []
    samples = sorted(release.get("samples", {}).items())
    rows: list[dict] = []
    for hours in (24, 168):
        end = published + timedelta(hours=hours)
        row: dict = {
            "release_id": release["id"], "tag": release["tag"],
            "published_at": published.isoformat(), "window_hours": hours,
            "window_ends_at": end.isoformat(), "coverage": "waiting",
            "observed_downloads": None,
        }
        rows.append(row)
        if now < end:
            continue
        captured = [(stamp, counts) for stamp, counts in samples
                    if (point := _parse_iso_dt(stamp)) is not None and published <= point <= end]
        if len(captured) < 2:
            row["coverage"] = "insufficient_observations"
            continue
        start_at, first = captured[0]
        end_at, last = captured[-1]
        row["observed_from"], row["observed_through"] = start_at, end_at
        if not first:
            row["coverage"] = "no_tracked_assets"
            continue
        prev = first
        for _, current in captured[1:]:
            if current.keys() != prev.keys() or any(current[k] < prev[k] for k in prev):
                row["coverage"] = "asset_changes_or_counter_reset"
                break
            prev = current
        else:
            row["coverage"] = (
                "full_window" if _parse_iso_dt(start_at) == published and _parse_iso_dt(end_at) == end
                else "observed_interval"
            )
            row["observed_downloads"] = sum(last[n] - count for n, count in first.items())
    return rows


def read_release_assets(api: GitHubRead, previous: dict, now: datetime) -> tuple[dict, dict, dict, list]:
    """Refresh a bounded recent release set, preserving a previous good asset snapshot."""
    releases, all_releases = api.pages("releases", per_page=8, page_limit=1)
    state = dict(previous)
    now_stamp = now.isoformat()
    raw_snapshots: list = []
    read_failures: list[str] = []
    capped = False
    active_ids: list[str] = []
    for item in releases:
        published = _parse_iso_dt(item.get("published_at"))
        release_id = item.get("id")
        tag = item.get("tag_name")
        if published is None or type(release_id) is not int or not tag or item.get("draft"):
            continue
        key = str(release_id)
        active_ids.append(key)
        try:
            assets, complete = api.pages(f"releases/{release_id}/assets", per_page=50, page_limit=2)
            rows, valid = _asset_rows(item, assets, now_stamp)
        except (RuntimeError, ValueError) as exc:
            status, _ = failure_status(exc)
            read_failures.append(status)
            continue
        capped = capped or not complete or not valid
        old = state.get(key, {})
        # An incomplete response must not replace previously complete counters.
        snapshot = {
            "id": release_id, "tag": tag, "published_at": published.isoformat(),
            "rows": rows, "complete": complete and valid, "observed_at": now_stamp,
        }
        raw_snapshots.append(snapshot)
        samples = dict(old.get("samples") or {})
        if complete and valid:
            if now <= published + timedelta(days=7):
                samples[now_stamp] = {str(row["asset_id"]): row["download_count"] for row in rows}
                if len(samples) > 180:
                    keys = sorted(samples)
                    samples = {stamp: samples[stamp] for stamp in [keys[0], *keys[-179:]]}
            state[key] = {**snapshot, "samples": samples}
        elif not old.get("complete"):
            state[key] = {**snapshot, "samples": samples}

    # An authoritative untruncated release listing can identify removed releases.
    # If the recent list was capped, keep older observed releases in the archive.
    if all_releases:
        state = {key: state[key] for key in active_ids if key in state}
    current = sorted(state.values(), key=lambda item: item["published_at"], reverse=True)[:24]
    state = {str(item["id"]): item for item in current}
    assets = [row for item in current for row in item["rows"]]
    detail = "Recent published releases. Counts are cumulative downloads for each asset."
    if not all_releases or capped:
        detail += " Results are bounded by the release and asset page limits."
    if read_failures:
        detail += " Some release assets could not be refreshed."
    asset_data = dataset(assets, "observed_at", detail=detail,
                         complete=all_releases and not capped and not read_failures)
    if read_failures and not raw_snapshots:
        asset_data["state"] = "denied" if set(read_failures) == {"denied"} else "error"

    windows = [row for item in current for row in window_evidence(item, now)]
    window_data = dataset(
        windows, "observed_through",
        detail="Downloads over the shown observation interval. Missing boundaries and counter resets are explicit.",
        complete=bool(windows) and all(row["coverage"] == "full_window" for row in windows),
    )
    return state, asset_data, window_data, raw_snapshots
