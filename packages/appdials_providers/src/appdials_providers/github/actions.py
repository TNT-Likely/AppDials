"""GitHub 主动写操作（如从评论收件箱直接创建 Issue）。"""

from __future__ import annotations

from .._http import PermissionDenied, http_post_json
from ..types import CollectContext


def create_issue(
    ctx: CollectContext,
    repo: str,
    title: str,
    body: str,
    labels: list[str] | None = None,
) -> dict:
    """在指定 GitHub 仓库直接创建一个 Issue。

    需要具备 Issues 写权限的 GITHUB_TOKEN；缺 Token 或 Token 权限不足时抛出 PermissionDenied。
    """
    token = (ctx.cred.get("GITHUB_TOKEN") or "").strip()
    if not token:
        raise PermissionDenied(
            "Configure a GitHub token with Issues write access to create issues directly."
        )

    repo_slug = repo.strip().strip("/")
    if not repo_slug or "/" not in repo_slug:
        raise ValueError(f"Invalid GitHub repository: {repo!r}")

    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "appdials",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    payload: dict = {"title": title, "body": body}
    if labels:
        cleaned_labels = [str(label).strip() for label in labels if str(label).strip()]
        if cleaned_labels:
            payload["labels"] = cleaned_labels

    resp = http_post_json(
        f"https://api.github.com/repos/{repo_slug}/issues",
        payload,
        headers,
    )
    return {
        "number": resp.get("number"),
        "html_url": resp.get("html_url"),
        "title": resp.get("title"),
    }
