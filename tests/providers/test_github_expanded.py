"""GitHub's public counters, authorization and sampled activity have separate coverage."""

from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock

from appdials_providers._http import PermissionDenied
from appdials_providers.github import collectors, extended
from appdials_providers.github.activity import read_community, read_jobs, read_packages, tags_by_commit
from appdials_providers.github.assets import read_release_assets, window_evidence
from appdials_providers.github.read_api import GitHubRead
from appdials_providers.types import CollectContext


def stamp(day: int, hour: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, tzinfo=timezone.utc)


class State:
    def __init__(self, data):
        self.data = data

    def load(self, key, default):
        return self.data.get(key, default)

    def save(self, key, value):
        self.data[key] = value


def test_release_windows_only_report_timestamped_comparable_counts():
    release = {
        "id": 1, "tag": "v0.13.0", "published_at": stamp(18).isoformat(),
        "samples": {stamp(18, 4).isoformat(): {"1": 3}, stamp(18, 21).isoformat(): {"1": 11}},
    }
    day, week = window_evidence(release, stamp(20))
    assert day["coverage"] == "observed_interval"
    assert day["observed_downloads"] == 8
    assert day["observed_from"] == stamp(18, 4).isoformat()
    assert day["observed_through"] == stamp(18, 21).isoformat()
    assert week["coverage"] == "waiting"

    release["samples"][stamp(18, 18).isoformat()] = {"2": 4}
    day = window_evidence(release, stamp(20))[0]
    assert day["coverage"] == "asset_changes_or_counter_reset"
    assert day["observed_downloads"] is None

    release["samples"] = {stamp(18).isoformat(): {"1": 3}, stamp(19).isoformat(): {"1": 2}}
    assert window_evidence(release, stamp(20))[0]["coverage"] == "asset_changes_or_counter_reset"
    release["samples"][stamp(19).isoformat()] = {"1": 4}
    day = window_evidence(release, stamp(20))[0]
    assert day["coverage"] == "full_window"
    assert day["observed_downloads"] == 1


def test_asset_pages_archive_ids_and_keep_prior_complete_snapshot(monkeypatch):
    seen = []
    broken = False
    api = GitHubRead("owner/app", "testing")

    def github(path, token):
        route = urlsplit(path)
        seen.append(route.path)
        if route.path == "repos/owner/app/releases":
            return [{"id": 2, "tag_name": "v0.13.0", "published_at": stamp(18).isoformat()}]
        page = int(parse_qs(route.query)["page"][0])
        assert route.path == "repos/owner/app/releases/2/assets"
        if broken and page == 2:
            raise PermissionDenied("HTTP 403")
        if page == 1:
            return [{"id": i, "name": f"App-arm64-{i}.apk", "download_count": i}
                    for i in range(1, 51)]
        return [{"id": 51, "name": "App-x86_64.dmg", "download_count": 4}]

    monkeypatch.setattr(collectors, "gh_api", github)
    state, assets, _, raw = read_release_assets(api, {}, stamp(18, 5))
    assert len(assets["records"]) == 51
    assert assets["records"][0]["architecture"] == "arm64"
    assert assets["records"][-1]["asset_id"] == 51
    assert state["2"]["samples"][stamp(18, 5).isoformat()]["51"] == 4
    assert raw[0]["id"] == 2
    assert seen.count("repos/owner/app/releases/2/assets") == 2

    broken = True
    retry, assets, _, raw = read_release_assets(api, state, stamp(18, 8))
    assert retry == state
    assert len(assets["records"]) == 51
    assert assets["state"] == "denied"
    assert not raw


def test_apk_counters_use_only_apks_and_do_not_guess():
    assets = [
        {"name": "bundle.aab", "download_count": 4},
        {"name": "app-macos.dmg", "download_count": 12},
        {"name": "checksum.apk.txt", "download_count": 6},
        {"name": "app-arm64.APK", "download_count": 3},
        {"name": "app-x86_64.apk", "download_count": 0},
    ]
    assert collectors.classify_asset_platform("app.aab") == "Android Bundle"
    assert collectors.apk_downloads(assets) == 3
    assert collectors.apk_downloads(assets[:3]) is None
    assert collectors.apk_downloads(assets + [{"name": "missing-count.apk"}]) is None


def test_actions_read_uses_exact_commit_and_job_attempts(monkeypatch):
    seen = []
    actions = [
        {"run_id": 42, "attempt": 2, "commit": "commit-2", "workflow": "Publish"},
        {"run_id": 42, "attempt": 1, "commit": "commit-2", "workflow": "Publish"},
    ]

    def github(path, token):
        route = urlsplit(path).path
        seen.append(route)
        if route.endswith("/tags"):
            return [{"name": "v1.0.0", "commit": {"sha": "commit-2"}}]
        if route.endswith("/attempts/1/jobs"):
            return {"total_count": 1, "jobs": [{"id": 100, "conclusion": "failure",
                                               "steps": [{"name": "Build", "conclusion": "failure"}]}]}
        if route.endswith("/attempts/2/jobs"):
            return {"total_count": 1, "jobs": [{"id": 101, "conclusion": "success",
                                               "started_at": stamp(18).isoformat(),
                                               "completed_at": stamp(18, 1).isoformat()}]}
        raise AssertionError(route)

    monkeypatch.setattr(collectors, "gh_api", github)
    api = GitHubRead("owner/app", "testing")
    assert tags_by_commit(api) == {"commit-2": ["v1.0.0"]}
    jobs = read_jobs(api, actions, [])
    assert seen.count("repos/owner/app/actions/runs/42/attempts/1/jobs") == 1
    assert jobs["records"][0]["duration_hours"] == 1.0
    assert jobs["records"][1]["failed_steps"] == "Build"
    assert [job["attempt"] for job in jobs["records"]] == [2, 1]


def test_issue_response_filters_bot_author_and_non_maintainer(monkeypatch):
    issues = [{
        "number": 12, "title": "Crash", "user": {"login": "opener"},
        "created_at": stamp(18).isoformat(), "updated_at": stamp(19).isoformat(),
        "state": "closed", "comments": 3, "closed_at": stamp(19).isoformat(),
        "labels": [{"name": "bug"}], "milestone": {"title": "v0.13.0"},
    }, {"number": 13, "pull_request": {}}]

    def comment(login, type_, assoc, hour):
        return {"event": "commented", "user": {"login": login, "type": type_},
                "author_association": assoc, "created_at": stamp(18, hour).isoformat()}

    def github(path, token):
        if urlsplit(path).path.endswith("/timeline"):
            return [
                comment("bot[bot]", "Bot", "MEMBER", 1),
                comment("opener", "User", "OWNER", 2),
                comment("contributor", "User", "CONTRIBUTOR", 3),
                comment("maintainer", "User", "MEMBER", 4),
                {"event": "reopened"},
            ]
        return issues

    monkeypatch.setattr(collectors, "gh_api", github)
    data = read_community(GitHubRead("owner/app", "testing"), [], stamp(20), pulls=False)
    row, = data["records"]
    assert row["number"] == 12
    assert row["hours_to_first_response"] == 4.0
    assert row["reopen_count"] == 1
    assert "user" not in row


def test_packages_scope_to_bound_owner_and_decode_container_tags(monkeypatch):
    requested = []

    def github(path, token):
        route = urlsplit(path).path
        requested.append(route)
        if route.endswith("/versions"):
            return [{"id": 31, "name": "sha256:test", "metadata": {"container": {"tags": ["v0.13.0"]}}}]
        return {"name": "org/release", "visibility": "private"}

    monkeypatch.setattr(collectors, "gh_api", github)
    data = read_packages(GitHubRead("owner/app", "testing"),
                         {"packages": [{"name": "org/release", "type": "container"}]}, [])
    assert requested == ["orgs/owner/packages/container/org%2Frelease",
                         "orgs/owner/packages/container/org%2Frelease/versions"]
    version, = data["records"]
    assert version["tags"] == "v0.13.0"
    assert version["visibility"] == "private"


def test_traffic_denial_keeps_old_clones_and_updates_other_kinds(monkeypatch):
    existing = {
        "clones_14d": 18,
        "coverage": {"clones": {"state": "ok", "last_success_at": stamp(18).isoformat()}},
    }

    def github(path, token):
        if path.endswith("/views"):
            return {"count": 9, "views": [{"count": 9, "uniques": 3, "timestamp": stamp(20).isoformat()}]}
        if path.endswith("/clones"):
            raise PermissionDenied("HTTP 403")
        if path.endswith("/paths"):
            return [{"path": "/owner/app", "title": "README", "count": 9, "uniques": 3}]
        return []

    monkeypatch.setattr(collectors, "gh_api", github)
    traffic, _, _ = collectors._collect_repo_traffic(
        "owner/app", "testing", existing, today="2026-12-21", updated_at=stamp(21).isoformat(),
    )
    assert traffic["clones_14d"] == 18
    assert traffic["coverage"]["clones"]["state"] == "denied"
    assert traffic["coverage"]["clones"]["last_success_at"] == stamp(18).isoformat()
    assert traffic["coverage"]["views"]["latest_reported"] == "2026-12-20"
    assert traffic["paths_history"]["2026-12-21"][0]["path"] == "/owner/app"


def test_collector_preserves_denied_actions_and_refreshes_deployments(monkeypatch):
    previous = {"state": "ok", "latest": "2026-12-18", "records": [{"run_id": 40}]}
    state = State({"extended": {"owner/app": {"datasets": {"github_actions": previous}}}})
    ctx = CollectContext(
        cred={"GITHUB_TOKEN": "testing"}, raw=Mock(), state=state, log=Mock(),
        options={"targets": [{"external_id": "owner/app", "config": {}}]},
    )

    def github(path, token):
        route = urlsplit(path).path
        if route.endswith("/actions/runs"):
            raise PermissionDenied("HTTP 403")
        if route.endswith("/deployments"):
            return [{"id": 80, "sha": "exact", "created_at": stamp(18).isoformat()}]
        if route.endswith("/deployments/80/statuses"):
            return [{"state": "success", "created_at": stamp(18, 1).isoformat()}]
        if route == "repos/owner/app":
            return {"has_discussions": False}
        return []

    monkeypatch.setattr(collectors, "gh_api", github)
    result = extended.collect_extended(ctx)
    data = state.data["extended"]["owner/app"]["datasets"]
    assert result.fetched > 0
    assert data["github_actions"]["state"] == "denied"
    assert data["github_actions"]["records"] == previous["records"]
    assert data["github_actions"]["latest"] == previous["latest"]
    assert data["github_deployments"]["records"][0]["deployment_state"] == "success"
    assert data["github_discussions"]["state"] == "unsupported"
