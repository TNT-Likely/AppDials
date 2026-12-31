"""GitHub 的 ProviderSpec。"""

from __future__ import annotations

import json
import time

from .._http import http_get
from ..types import CollectContext, CollectorSpec, DataLine, Field, ProviderSpec, TestResult
from . import collectors, extended


def test_connection(ctx: CollectContext) -> TestResult:
    started = time.monotonic()
    token = ctx.cred.get("GITHUB_TOKEN") or ""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "appdials"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if ctx.external_id:
        try:
            repo = json.loads(http_get(f"https://api.github.com/repos/{ctx.external_id}", headers,
                                       retries=1, timeout=20))
        except (RuntimeError, ValueError) as exc:
            if "rate limit" in str(exc).lower() or "HTTP 429" in str(exc):
                message = "GitHub API rate limit reached. Wait for it to reset or add a token."
            elif "HTTP 404" in str(exc):
                message = "Repository not found. Check the URL or provide a token for a private repository."
            else:
                message = "GitHub could not read this repository. Check access and retry."
            return TestResult(False, message, int((time.monotonic() - started) * 1000))
        return TestResult(True, "Repository access verified.", int((time.monotonic() - started) * 1000),
                          {"name": repo.get("name"), "repository": repo.get("full_name")})
    try:
        payload = json.loads(http_get("https://api.github.com/rate_limit", headers))
    except Exception as exc:  # noqa: BLE001
        return TestResult(False, str(exc)[:300], int((time.monotonic() - started) * 1000))
    core = (payload.get("resources") or {}).get("core") or {}
    mode = "已认证" if token else "匿名（公开仓库可读，traffic 归档不可用）"
    return TestResult(True, f"连接成功 · {mode} · 剩余配额 {core.get('remaining')}/{core.get('limit')}",
                      int((time.monotonic() - started) * 1000))


COLLECTORS = (
    CollectorSpec(
        key="github.repos", provider="github", name="仓库快照",
        # connection 级：状态是合并的 {repo: ...} 字典，按 target 各跑会并发覆盖，
        # 见 collectors.py 模块注释
        scope="connection", default_cron="0 */6 * * *",
        run=collectors.collect_repos,
        produces=(DataLine("repos", "star / issue / release 分平台下载与社区脉冲", 0),
                  DataLine("star_history", "star 历史（事件级）", 1),
                  DataLine("traffic", "14 天流量永久归档（views / clones / referrers）", 1)),
        description="实时快照 + 每日 raw 兜底（含 Release 分平台资产下载拆解）；配置 Token 后额外采集社区 Issue 脉冲（Bug / 功能需求 / 30 天开闭与关闭耗时中位数），永久归档 GitHub 仅保留 14 天的访问/克隆与来源（views / clones / referrers），并可从评论收件箱直接创建 Issue",
    ),
    CollectorSpec(
        key="github.extended", provider="github", name="发布资产与仓库活动",
        scope="connection", default_cron="30 */6 * * *", run=extended.collect_extended,
        produces=(
            DataLine("github_release_assets", "发布资产下载快照", 1),
            DataLine("github_release_windows", "发布下载观察期", 1),
            DataLine("github_actions", "Actions 执行记录", 1),
            DataLine("github_action_jobs", "Actions 步骤与作业", 1),
            DataLine("github_deployments", "部署状态", 1),
            DataLine("github_issues", "Issue 与响应", 1),
            DataLine("github_pull_requests", "PR 与评审", 1),
            DataLine("github_discussions", "社区讨论与采纳答案", 1),
            DataLine("github_packages", "GitHub Packages 版本", 1),
        ),
        description="按仓库归档近期 Release 资产的累计下载快照，以及可授权读取的 Actions、部署、"
                    "社区动态和已绑定的软件包。页数上限和缺少权限的单项独立标注。",
    ),
)

PROVIDER = ProviderSpec(
    key="github",
    name="GitHub",
    collectors=COLLECTORS,
    credential_fields=(
        Field("GITHUB_TOKEN", "Token（可选）", type="secret", required=False,
              help="可留空：匿名能读公开仓库（60 次/小时，>500 Star 时跳过历史分页且无 traffic 归档）。"
                   "填 classic token 或 fine-grained token 提到 5000 次/小时："
                   "仓库只读可拉取完整 Star 历史；具备 push / Administration 只读权限可永久归档 14 天流量"
                   "（views / clones / referrers）；额外授予 Issues 写权限可从评论收件箱直接创建 Issue"),
        Field("GITHUB_WEBHOOK_SECRET", "Webhook 密钥（可选）", type="secret", required=False,
              help="启用 GitHub 仓库事件时使用。填入 GitHub webhook 配置中相同的密钥。"),
    ),
    target_field=Field("external_id", "仓库", required=True,
                       help="owner/repo 形式；一个 App 可挂多个仓库，主仓在 target 配置里标 main",
                       placeholder="example/orbit"),
    error_hints=(
        ("rate limit", "GitHub API 配额用尽——匿名 60 次/小时，配 token 提到 5000 次/小时"),
        ("HTTP 404", "仓库不存在或无权访问：检查 owner/repo 拼写；私有仓库需要 token"),
    ),
    test=test_connection,
)
