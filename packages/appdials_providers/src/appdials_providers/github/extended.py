"""Collect GitHub evidence that supplements the existing repository snapshots."""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone

from ..types import CollectContext, RunResult
from .activity import (
    read_actions, read_community, read_deployments, read_discussions, read_jobs,
    read_packages, tags_by_commit,
)
from .assets import read_release_assets
from .read_api import GitHubRead, failure_status


_ACTIONS = "github_actions"
_JOBS = "github_action_jobs"
_DEPLOYMENTS = "github_deployments"
_ASSETS = "github_release_assets"
_WINDOWS = "github_release_windows"
_ISSUES = "github_issues"
_PULLS = "github_pull_requests"
_DISCUSSIONS = "github_discussions"
_PACKAGES = "github_packages"

_REPO_NAME = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+")


def collect_extended(ctx: CollectContext) -> RunResult:
    """Keep permission and transport failures local to each dataset and repository."""
    token = ctx.cred.get("GITHUB_TOKEN") or ""
    authenticated = bool(token or shutil.which("gh"))
    previous = ctx.state.load("extended", {}) or {}
    observations = ctx.state.load("asset_observations", {}) or {}
    targets = ctx.options.get("targets") or []
    now = datetime.now(timezone.utc).replace(microsecond=0)
    checked_at = now.isoformat()
    checked: dict[str, dict] = {}
    fetched = 0
    failures = []

    for target in targets:
        repo = target.get("external_id")
        if (not isinstance(repo, str) or not _REPO_NAME.fullmatch(repo)
                or repo.split("/")[-1] in {".", ".."} or repo in checked):
            continue
        api = GitHubRead(repo, token)
        datasets = dict((previous.get(repo) or {}).get("datasets") or {})
        checked[repo] = {"_updated_at": checked_at, "datasets": datasets}

        def record(key: str, result: dict) -> None:
            nonlocal fetched
            last_success = (datasets.get(key) or {}).get("last_success")
            if result.get("state") == "ok":
                fetched += 1
                last_success = checked_at
            elif result.get("state") == "error":
                failures.append(f"{repo}: {key}")
            datasets[key] = {
                **result, "checked_at": checked_at, "last_success": last_success,
            }

        def unavailable(key: str, state: str, detail: str) -> None:
            old = datasets.get(key) or {}
            record(key, {**old, "state": state, "detail": detail, "complete": False})

        def try_read(key: str, read) -> dict:
            try:
                result = read((datasets.get(key) or {}).get("records") or [])
            except (RuntimeError, ValueError) as exc:
                unavailable(key, *failure_status(exc))
            else:
                record(key, result)
            return datasets[key]

        # Asset listing is public for public repositories, even without an Actions token.
        try:
            saved, assets, windows, raw = read_release_assets(api, observations.get(repo) or {}, now)
        except (RuntimeError, ValueError) as exc:
            for key in (_ASSETS, _WINDOWS):
                unavailable(key, *failure_status(exc))
        else:
            observations[repo] = saved
            record(_ASSETS, assets)
            record(_WINDOWS, windows)
            if raw:
                stamp = now.strftime("%Y-%m-%dT%H%M%SZ")
                ctx.raw.write(f"extended/assets/{repo}/{stamp}.json", json.dumps(raw, ensure_ascii=False))

        if not authenticated:
            for key in (_ACTIONS, _JOBS, _DEPLOYMENTS, _ISSUES, _PULLS, _DISCUSSIONS, _PACKAGES):
                unavailable(key, "waiting", "Add a GitHub token to enable repository activity collection.")
            continue

        try:
            tags = tags_by_commit(api)
        except (RuntimeError, ValueError):
            tags = {}
        actions = try_read(_ACTIONS, lambda prior: read_actions(api, prior, tags))
        if actions["state"] == "ok":
            try_read(_JOBS, lambda prior: read_jobs(api, actions["records"], prior))
        else:
            unavailable(_JOBS, actions["state"], actions["detail"])
        try_read(_DEPLOYMENTS, lambda prior: read_deployments(api, prior, tags))
        try_read(_ISSUES, lambda prior: read_community(api, prior, now, pulls=False))
        try_read(_PULLS, lambda prior: read_community(api, prior, now, pulls=True))
        try_read(_DISCUSSIONS, lambda prior: read_discussions(api, prior))
        config = target.get("config") or {}
        try_read(_PACKAGES, lambda prior: read_packages(api, config if isinstance(config, dict) else {}, prior))
        ctx.log.info(f"GitHub activity checked for {repo}.")

    if checked:
        ctx.state.save("asset_observations", observations)
        ctx.state.save("extended", {**previous, **checked})
    return RunResult(fetched=fetched, stats={"repositories": len(checked), "failed_datasets": failures},
                     partial_error="Some GitHub datasets could not be refreshed." if failures else None)
