"""Read-only GitHub release, build and community evidence."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from urllib.parse import quote

from .._http import PermissionDenied
from .read_api import GitHubRead, dataset, failure_status, hours_between


_HUMAN_MAINTAINERS = {"OWNER", "MEMBER", "COLLABORATOR"}


def _archive(current: list[dict], previous: list[dict], keys: tuple[str, ...],
             date_key: str, *, max_rows: int = 200) -> list[dict]:
    merged = {tuple(row.get(key) for key in keys): row for row in previous}
    merged.update({tuple(row.get(key) for key in keys): row for row in current})
    return sorted(merged.values(), key=lambda row: row.get(date_key) or "", reverse=True)[:max_rows]


def tags_by_commit(api: GitHubRead) -> dict[str, list[str]]:
    tags, _ = api.pages("tags", per_page=30)
    by_commit: dict[str, list[str]] = {}
    for tag in tags:
        sha = (tag.get("commit") or {}).get("sha")
        if sha and tag.get("name"):
            names = by_commit.setdefault(sha, [])
            if tag["name"] not in names:
                names.append(tag["name"])
    return by_commit


def read_actions(api: GitHubRead, previous: list[dict], tags: dict[str, list[str]]) -> dict:
    records, complete = api.pages("actions/runs", field="workflow_runs", per_page=30)
    rows = []
    for item in records:
        if type(item.get("id")) is not int:
            continue
        attempt_number = item.get("run_attempt")
        sha = item.get("head_sha")
        rows.append({
            "run_id": item["id"], "attempt": attempt_number if type(attempt_number) is int else None,
            "workflow": item.get("name"), "event": item.get("event"),
            "status": item.get("status"), "conclusion": item.get("conclusion"),
            "ref": item.get("head_branch"), "commit": sha,
            "matched_tags": ", ".join(tags[sha]) if sha in tags else None,
            "created_at": item.get("created_at"), "started_at": item.get("run_started_at"),
            "updated_at": item.get("updated_at"), "url": item.get("html_url"),
        })
    return dataset(
        _archive(rows, previous, ("run_id", "attempt"), "created_at"),
        "updated_at", "created_at", complete=complete,
        detail="Recent workflow runs. Commit matches are based on GitHub repository tag data. "
               "Older observations are retained locally up to the record limit.",
    )


def _apply_subread_results(data: dict, failures: list[str], successful: int) -> dict:
    if failures and not successful:
        data["state"] = "denied" if set(failures) == {"denied"} else "error"
    elif failures:
        data["state"] = "error"
    return data


def read_jobs(api: GitHubRead, actions: list[dict], previous: list[dict]) -> dict:
    records: list[dict] = []
    seen: set[tuple[int, int]] = set()
    failures: list[str] = []
    complete = True
    queried = 0
    successful = 0
    for run in actions:
        run_id, latest_attempt = run.get("run_id"), run.get("attempt")
        if type(run_id) is not int or type(latest_attempt) is not int or latest_attempt < 1:
            continue
        for attempt in range(latest_attempt, max(0, latest_attempt - 2), -1):
            key = run_id, attempt
            if key in seen:
                continue
            seen.add(key)
            queried += 1
            try:
                jobs, exhausted = api.pages(f"actions/runs/{run_id}/attempts/{attempt}/jobs",
                                            field="jobs", per_page=50)
            except (RuntimeError, ValueError) as exc:
                failures.append(failure_status(exc)[0])
            else:
                successful += 1
                complete = complete and exhausted
                for job in jobs:
                    if type(job.get("id")) is not int:
                        continue
                    records.append({
                        "job_id": job["id"], "run_id": run_id, "attempt": attempt,
                        "workflow": run.get("workflow"), "job": job.get("name"),
                        "status": job.get("status"), "conclusion": job.get("conclusion"),
                        "commit": job.get("head_sha") or run.get("commit"),
                        "started_at": job.get("started_at"), "completed_at": job.get("completed_at"),
                        "duration_hours": hours_between(job.get("started_at"), job.get("completed_at")),
                        "failed_steps": ", ".join(
                            str(step["name"]) for step in job.get("steps") or []
                            if isinstance(step, dict) and step.get("name")
                            and step.get("conclusion") in {"failure", "timed_out"}),
                        "url": job.get("html_url"),
                    })
            if queried >= 8:
                break
        if queried >= 8:
            break
    detail = "Up to eight recent workflow attempts per refresh. No build logs are saved."
    if failures:
        detail += " Some attempts could not be refreshed."
    data = dataset(
        _archive(records, previous, ("job_id", "run_id", "attempt"), "started_at"),
        "completed_at", "started_at", detail=detail,
        complete=complete and queried < 8 and not failures,
    )
    return _apply_subread_results(data, failures, successful)


def read_deployments(api: GitHubRead, previous: list[dict], tags: dict[str, list[str]]) -> dict:
    deployments, complete = api.pages("deployments", per_page=25)
    existing = {row.get("deployment_id"): row for row in previous}
    rows = []
    failures: list[str] = []
    successful = 0
    for index, deployment in enumerate(deployments):
        deployment_id = deployment.get("id")
        if type(deployment_id) is not int:
            continue
        prior = existing.get(deployment_id, {})
        current_status = {key: prior.get(key) for key in ("deployment_state", "state_at")}
        if index < 8:
            try:
                statuses, _ = api.pages(f"deployments/{deployment_id}/statuses", per_page=1, page_limit=1)
            except (RuntimeError, ValueError) as exc:
                failures.append(failure_status(exc)[0])
            else:
                successful += 1
                latest = statuses[0] if statuses else {}
                current_status = {
                    "deployment_state": latest.get("state"), "state_at": latest.get("created_at"),
                }
        sha = deployment.get("sha")
        ref = deployment.get("ref")
        explicit_tag = ref.removeprefix("refs/tags/") if isinstance(ref, str) and ref.startswith("refs/tags/") else None
        rows.append({
            "deployment_id": deployment_id, "environment": deployment.get("environment"),
            "ref": ref, "commit": sha, "tag": explicit_tag,
            "matched_tags": ", ".join(tags[sha]) if sha in tags else None,
            "created_at": deployment.get("created_at"), "updated_at": deployment.get("updated_at"),
            **current_status,
        })
    detail = "Recent deployments. Status is fetched for the latest eight records per refresh."
    if failures:
        detail += " Some deployment statuses could not be refreshed."
    data = dataset(
        _archive(rows, previous, ("deployment_id",), "created_at"), "state_at", "updated_at", "created_at",
        detail=detail, complete=complete and not failures and len(deployments) <= 8,
    )
    return _apply_subread_results(data, failures, successful)


def _maintainer_response(item: dict, opener: str | None, time_field: str) -> str | None:
    user = item.get("user") or {}
    login = user.get("login")
    if not isinstance(login, str) or login.casefold() == (opener or "").casefold():
        return None
    if user.get("type") == "Bot" or login.casefold().endswith("[bot]"):
        return None
    if item.get("author_association") not in _HUMAN_MAINTAINERS:
        return None
    stamp = item.get(time_field)
    return stamp if isinstance(stamp, str) else None


def read_community(api: GitHubRead, previous: list[dict], now: datetime, *, pulls: bool) -> dict:
    name = "pulls" if pulls else "issues"
    params = {"since": (now - timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%SZ")} if not pulls else {}
    items, complete = api.pages(name, state="all", sort="updated", direction="desc", per_page=40, **params)
    existing = {row.get("number"): row for row in previous}
    rows = []
    failures: list[str] = []
    queried = 0
    successful = 0
    for item in items:
        number = item.get("number")
        if type(number) is not int or (not pulls and "pull_request" in item):
            continue
        prior = existing.get(number, {})
        author = (item.get("user") or {}).get("login")
        created = item.get("created_at")
        engagement = {key: prior.get(key) for key in ("first_response_at", "engagement_coverage", "reopen_count")}
        if queried < 8 and (pulls or item.get("comments") or item.get("state") == "closed"):
            queried += 1
            try:
                suffix = f"pulls/{number}/reviews" if pulls else f"issues/{number}/timeline"
                activity, exhausted = api.pages(suffix, per_page=40)
            except (RuntimeError, ValueError) as exc:
                failures.append(failure_status(exc)[0])
                engagement["engagement_coverage"] = "read_failed"
            else:
                successful += 1
                time_field = "submitted_at" if pulls else "created_at"
                if pulls:
                    responses = [event for event in activity if event.get("state") not in {"PENDING", "DISMISSED"}]
                else:
                    responses = [event for event in activity if event.get("event") == "commented"]
                response_times = [point for event in responses
                                  if (point := _maintainer_response(event, author, time_field))]
                response = min(response_times, default=None)
                engagement["first_response_at"] = response if exhausted else None
                engagement["engagement_coverage"] = "complete" if exhausted else "page_limit"
                engagement["reopen_count"] = (
                    sum(event.get("event") == "reopened" for event in activity)
                    if not pulls and exhausted else None
                )
        labels = [entry["name"] for entry in item.get("labels", [])
                  if isinstance(entry, dict) and isinstance(entry.get("name"), str)]
        milestone = item.get("milestone") or {}
        merged = item.get("merged_at") if pulls else None
        rows.append({
            "number": number, "title": item.get("title"), "state": item.get("state"),
            "created_at": created, "updated_at": item.get("updated_at"), "closed_at": item.get("closed_at"),
            "merged_at": merged, "hours_to_merge": hours_between(created, merged),
            "hours_to_close": hours_between(created, item.get("closed_at")),
            "hours_to_first_response": hours_between(created, engagement["first_response_at"]),
            "labels": ", ".join(labels), "milestone": milestone.get("title"), "url": item.get("html_url"),
            **engagement,
        })
    detail = (
        "Recent pull requests. First maintainer review is available for sampled, fully read review lists."
        if pulls else
        "Issues updated in the past 90 days. Response and reopen metrics require a fully read issue timeline."
    )
    if failures:
        detail += " Some engagement records could not be refreshed."
    data = dataset(
        _archive(rows, previous, ("number",), "updated_at"), "updated_at", "created_at",
        detail=detail, complete=complete and not failures,
    )
    return _apply_subread_results(data, failures, successful)


_DISCUSSIONS_QUERY = """
query AppDialsDiscussions($owner: String!, $repo: String!, $after: String) {
  repository(owner: $owner, name: $repo) {
    discussions(first: 25, after: $after) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number title url createdAt updatedAt answerChosenAt
        category { name }
        comments { totalCount }
      }
    }
  }
}
"""


def read_discussions(api: GitHubRead, previous: list[dict]) -> dict:
    owner, name = api.repo.split("/")
    if not api.token:
        raise PermissionDenied("Configure a token to read GitHub Discussions.")
    repo_info = api.get("")
    if isinstance(repo_info, dict) and repo_info.get("has_discussions") is False:
        return {
            **dataset(previous, "updated_at", "created_at"),
            "state": "unsupported", "detail": "Discussions are disabled for this repository.",
        }
    rows: list[dict] = []
    cursor = None
    complete = False
    for _ in range(2):
        data = api.graphql(_DISCUSSIONS_QUERY, {"owner": owner, "repo": name, "after": cursor})
        discussion = (data.get("repository") or {}).get("discussions")
        if not isinstance(discussion, dict) or not isinstance(discussion.get("nodes"), list):
            raise ValueError("GitHub returned an invalid Discussion listing.")
        for item in discussion["nodes"]:
            if not isinstance(item, dict) or type(item.get("number")) is not int:
                continue
            rows.append({
                "number": item["number"], "title": item.get("title"), "url": item.get("url"),
                "created_at": item.get("createdAt"), "updated_at": item.get("updatedAt"),
                "answer_chosen_at": item.get("answerChosenAt"),
                "hours_to_answer": hours_between(item.get("createdAt"), item.get("answerChosenAt")),
                "category": (item.get("category") or {}).get("name"),
                "comments": (item.get("comments") or {}).get("totalCount"),
            })
        page = discussion.get("pageInfo") or {}
        if not page.get("hasNextPage"):
            complete = True
            break
        cursor = page.get("endCursor")
        if not isinstance(cursor, str):
            raise ValueError("GitHub returned a Discussion page without a cursor.")
    return dataset(_archive(rows, previous, ("number",), "updated_at"), "updated_at", "created_at",
                   complete=complete, detail="Recent GitHub Discussions and accepted-answer timestamps.")


_PACKAGE_TYPES = {"container", "npm", "maven", "rubygems", "docker", "nuget"}


def read_packages(api: GitHubRead, config: dict, previous: list[dict]) -> dict:
    configured = config.get("packages")
    if not isinstance(configured, list) or not configured:
        return {**dataset([]), "state": "unsupported",
                "detail": "Add a package name to the GitHub repository binding to read version metadata."}
    owner = api.repo.split("/")[0]
    rows = []
    limited = len(configured) > 5
    failures: list[str] = []
    successful = 0
    # Validate the selectors before requesting anything; they share the bound repository owner.
    selectors = []
    for selector in configured[:5]:
        if not isinstance(selector, dict):
            continue
        name = selector.get("name")
        kind = selector.get("type", "container")
        owner_type = selector.get("owner_type", "org")
        if (not isinstance(name, str) or len(name) > 250 or not re.fullmatch(r"[-A-Za-z0-9@._+/]+", name)
                or any(part in {"", ".", ".."} for part in name.split("/"))
                or not isinstance(kind, str) or kind not in _PACKAGE_TYPES
                or not isinstance(owner_type, str) or owner_type not in {"org", "user", "self"}):
            continue
        selectors.append((name, kind, owner_type))
    if not selectors:
        return {**dataset([]), "state": "error", "detail": "The configured package selectors are invalid."}
    for name, kind, owner_type in selectors:
        scope = {"org": f"/orgs/{owner}", "user": f"/users/{owner}", "self": "/user"}[owner_type]
        route = f"{scope}/packages/{kind}/{quote(name, safe='')}"
        try:
            package = api.get(route)
            if not isinstance(package, dict) or not package.get("name"):
                raise ValueError("GitHub returned invalid package metadata.")
            versions, exhausted = api.pages(f"{route}/versions", per_page=30)
        except (RuntimeError, ValueError) as exc:
            failures.append(failure_status(exc)[0])
            continue
        successful += 1
        limited = limited or not exhausted
        for item in versions:
            if type(item.get("id")) is not int:
                continue
            container = (item.get("metadata") or {}).get("container") or {}
            rows.append({
                "package": name, "package_type": kind, "owner_type": owner_type, "version_id": item["id"],
                "version": item.get("name"), "tags": ", ".join(container.get("tags") or []),
                "visibility": package.get("visibility"), "created_at": item.get("created_at"),
                "updated_at": item.get("updated_at"), "url": item.get("html_url") or package.get("html_url"),
            })
    active = {(name, kind, owner_type) for name, kind, owner_type in selectors}
    prior = [row for row in previous if (row.get("package"), row.get("package_type"), row.get("owner_type")) in active]
    detail = "Recent versions for the configured GitHub Packages. The package API supplies metadata."
    if failures:
        detail += " Some packages could not be refreshed."
    data = dataset(
        _archive(rows, prior, ("package", "package_type", "owner_type", "version_id"), "updated_at"),
        "updated_at", "created_at", detail=detail, complete=not limited and not failures,
    )
    return _apply_subread_results(data, failures, successful)
