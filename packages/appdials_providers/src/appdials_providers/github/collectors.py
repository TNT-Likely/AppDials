"""GitHub 仓库指标采集。

与设计文档 05 的表格有一处**有意的偏离**：scope 定为 connection 而不是 target。
原因：状态是一份合并的 {repo: {...}} 字典 + 按日历史，若按 target 各跑各的，
多个 Run 并发写同一份状态会互相覆盖。connection 级一次跑完该连接下的全部仓库
（清单由宿主经 options["targets"] 注入），保持单一写者。

star / issue / release 下载量是「站外热度」的代理指标——安卓直装没有自动更新，
单版本 APK 下载量 ≈ 主动更新的活跃用户，是推算直装侧活跃规模的唯一依据。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess

from .._http import PermissionDenied, http_get, log, now_iso, today_utc
from ..types import CollectContext, RunResult


def _gh_rest(path: str, token: str, *, paginate: bool,
             accept: str | None = None, max_pages: int = 10) -> object:
    """不依赖 gh CLI 的 GitHub REST 调用（Docker 容器里走这条路）。

    公共仓库匿名也能读（60 次/小时，够每天采几次）；traffic 这类需要 push 权限的
    端点没 token 会 403——上层本来就按可选处理。
    accept 给需要特殊媒体类型的端点用（如 stargazers 的 star+json 才带时间戳）。
    """
    headers = {
        "Accept": accept or "application/vnd.github+json",
        "User-Agent": "appdials",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    base = f"https://api.github.com/{path.lstrip('/')}"
    if not paginate:
        return json.loads(http_get(base, headers))
    sep = "&" if "?" in base else "?"
    out: list = []
    for page in range(1, max_pages + 1):
        batch = json.loads(http_get(f"{base}{sep}page={page}", headers))
        if not isinstance(batch, list):
            return batch
        out.extend(batch)
        if len(batch) < 100:
            break
    return out


def gh_api(path: str, token: str = "", *, paginate: bool = False,
           accept: str | None = None, max_pages: int = 10) -> object:
    """GitHub API。有 token 或环境里没有 gh CLI 时走 REST 直连，
    否则沿用本机已登录的 gh（省得自己管 token）。

    gh 的 CLI 路径与 _http 同一套代理语义：默认跟随环境，
    METRICS_BYPASS_PROXY=1 时摘掉代理变量强制直连（开发机 Zscaler 特例）。
    """
    if token or shutil.which("gh") is None:
        return _gh_rest(path, token, paginate=paginate, accept=accept,
                        max_pages=max_pages)

    env = dict(os.environ)
    if os.environ.get("METRICS_BYPASS_PROXY", "0") == "1":
        env = {k: v for k, v in env.items() if k.lower() not in
               ("http_proxy", "https_proxy", "all_proxy")}
    cmd = ["gh", "api", path]
    if accept:
        cmd += ["-H", f"Accept: {accept}"]
    if paginate:
        cmd.append("--paginate")
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        stderr = proc.stderr.strip()[:400]
        if "HTTP 403" in stderr:
            raise PermissionDenied(f"gh api {path} 失败: {stderr}")
        raise RuntimeError(f"gh api {path} 失败: {stderr}")
    out = proc.stdout.strip()
    if paginate and out.startswith("["):
        # --paginate 会把多页数组拼成 ][ 相连，规整成一个数组
        out = out.replace("][", ",")
    return json.loads(out) if out else {}


def fold_star_history(starred_dates: "list[str]") -> dict:
    """star 事件日期列表 → 按日累计序列。

    GitHub 只返回当前可见的加星时间。分页过程中新增或取消 star
    会影响采集到的事件数，仓库当前总数以 stargazers_count 为准。
    """
    by_day: dict[str, int] = {}
    for d in starred_dates:
        day = (d or "")[:10]
        if day:
            by_day[day] = by_day.get(day, 0) + 1
    cum, series = 0, []
    for day in sorted(by_day):
        cum += by_day[day]
        series.append({"date": day, "stars": cum})
    return {"events_total": cum, "series": series}


def _clean_referrers(items: object) -> list[dict]:
    out: list[dict] = []
    if not isinstance(items, list):
        return out
    for item in items:
        if not isinstance(item, dict) or not item.get("referrer"):
            continue
        out.append({
            "referrer": str(item["referrer"]),
            "count": int(item.get("count") or 0),
            "uniques": int(item.get("uniques") or 0),
        })
    return out


def _clean_paths(items: object) -> list[dict]:
    out: list[dict] = []
    if not isinstance(items, list):
        return out
    for item in items:
        if not isinstance(item, dict) or not item.get("path"):
            continue
        out.append({
            "path": str(item["path"]),
            "title": str(item.get("title") or ""),
            "count": int(item.get("count") or 0),
            "uniques": int(item.get("uniques") or 0),
        })
    return out


def merge_traffic_history(
    existing: dict,
    views_payload: dict | None,
    clones_payload: dict | None,
    referrers: list | None,
    paths: list | None,
    *,
    today: str,
    updated_at: str,
) -> dict:
    """把 GitHub 14 天滚动窗口的 traffic 数据幂等合并进永久归档。

    - 超过 14 天、已滑出 GitHub 窗口的历史日期原样保留；
    - 重叠的近 14 天以 GitHub 返回的最新计数更新；
    - referrers_history 按日保留最近 90 天快照以控制状态体积。
    """
    prev = existing if isinstance(existing, dict) else {}
    daily: dict[str, dict] = {}
    for day, vals in (prev.get("daily") or {}).items():
        if isinstance(vals, dict):
            daily[str(day)] = {
                "views": int(vals.get("views") or 0),
                "views_uniques": int(vals.get("views_uniques") or 0),
                "clones": int(vals.get("clones") or 0),
                "clones_uniques": int(vals.get("clones_uniques") or 0),
            }

    if isinstance(views_payload, dict):
        for item in views_payload.get("views") or []:
            if not isinstance(item, dict):
                continue
            day = str(item.get("timestamp") or "")[:10]
            if not day:
                continue
            slot = daily.setdefault(day, {
                "views": 0, "views_uniques": 0, "clones": 0, "clones_uniques": 0,
            })
            slot["views"] = int(item.get("count") or 0)
            slot["views_uniques"] = int(item.get("uniques") or 0)

    if isinstance(clones_payload, dict):
        for item in clones_payload.get("clones") or []:
            if not isinstance(item, dict):
                continue
            day = str(item.get("timestamp") or "")[:10]
            if not day:
                continue
            slot = daily.setdefault(day, {
                "views": 0, "views_uniques": 0, "clones": 0, "clones_uniques": 0,
            })
            slot["clones"] = int(item.get("count") or 0)
            slot["clones_uniques"] = int(item.get("uniques") or 0)

    if referrers is not None:
        latest_referrers = _clean_referrers(referrers)
    else:
        latest_referrers = _clean_referrers(prev.get("referrers"))

    if paths is not None:
        latest_paths = _clean_paths(paths)
    else:
        latest_paths = _clean_paths(prev.get("paths"))

    ref_history: dict[str, list[dict]] = {}
    for day, snap in (prev.get("referrers_history") or {}).items():
        if isinstance(snap, list):
            ref_history[str(day)] = _clean_referrers(snap)
    if referrers is not None and today:
        ref_history[today] = [dict(r) for r in latest_referrers]
    kept_days = sorted(ref_history)[-90:]
    ref_history = {day: ref_history[day] for day in kept_days}

    merged: dict = {
        "status": "ok",
        "updated_at": updated_at,
        "daily": {day: daily[day] for day in sorted(daily)},
        "referrers": latest_referrers,
        "paths": latest_paths,
        "referrers_history": ref_history,
    }
    if isinstance(views_payload, dict):
        if views_payload.get("count") is not None:
            merged["views_14d"] = int(views_payload["count"])
        if views_payload.get("uniques") is not None:
            merged["views_14d_uniques"] = int(views_payload["uniques"])
    else:
        for key in ("views_14d", "views_14d_uniques"):
            if key in prev:
                merged[key] = prev[key]
    if isinstance(clones_payload, dict):
        if clones_payload.get("count") is not None:
            merged["clones_14d"] = int(clones_payload["count"])
        if clones_payload.get("uniques") is not None:
            merged["clones_14d_uniques"] = int(clones_payload["uniques"])
    else:
        for key in ("clones_14d", "clones_14d_uniques"):
            if key in prev:
                merged[key] = prev[key]
    return merged


def _preserve_traffic_entry(existing: object, *, status: str, updated_at: str) -> dict:
    """匿名或 403 时更新状态标记，同时完整保留历史归档。"""
    prev = existing if isinstance(existing, dict) else {}
    return {
        **prev,
        "status": status,
        "updated_at": updated_at,
        "daily": {
            str(day): dict(vals)
            for day, vals in (prev.get("daily") or {}).items()
            if isinstance(vals, dict)
        },
        "referrers": _clean_referrers(prev.get("referrers")),
        "paths": _clean_paths(prev.get("paths")),
        "referrers_history": {
            str(day): _clean_referrers(snap)
            for day, snap in (prev.get("referrers_history") or {}).items()
            if isinstance(snap, list)
        },
    }


def _collect_repo_traffic(
    repo: str,
    token: str,
    existing: object,
    *,
    today: str,
    updated_at: str,
) -> tuple[dict, dict | None, dict | None]:
    """拉取单个仓库的 14 天 traffic 并归档到 traffic_store[repo]。

    遇到 HTTP 403（PermissionDenied）不失败：记录 status="denied" 并保留已归档历史。
    """
    def _fetch(endpoint: str) -> object | None:
        try:
            return gh_api(f"repos/{repo}/traffic/{endpoint}", token)
        except PermissionDenied:
            raise
        except (RuntimeError, ValueError) as exc:
            log(f"⚠️  {repo} traffic/{endpoint} 拉取失败：{exc}")
            return None

    views_payload: dict | None = None
    clones_payload: dict | None = None
    referrers: list | None = None
    paths: list | None = None
    got_any = False

    try:
        raw_views = _fetch("views")
        if isinstance(raw_views, dict):
            views_payload = raw_views
            got_any = True
        raw_clones = _fetch("clones")
        if isinstance(raw_clones, dict):
            clones_payload = raw_clones
            got_any = True
        raw_referrers = _fetch("popular/referrers")
        if isinstance(raw_referrers, list):
            referrers = raw_referrers
            got_any = True
        raw_paths = _fetch("popular/paths")
        if isinstance(raw_paths, list):
            paths = raw_paths
            got_any = True
    except PermissionDenied:
        log(f"  {repo} 流量接口返回 403（Token 缺少 push 或 Administration 只读权限），"
            "已保留历史归档并跳过本轮采集")
        return (
            _preserve_traffic_entry(existing, status="denied", updated_at=updated_at),
            views_payload,
            clones_payload,
        )

    if not got_any:
        prev_status = existing.get("status") if isinstance(existing, dict) else None
        return (
            _preserve_traffic_entry(existing, status=prev_status or "error", updated_at=updated_at),
            None,
            None,
        )

    merged = merge_traffic_history(
        existing if isinstance(existing, dict) else {},
        views_payload,
        clones_payload,
        referrers,
        paths,
        today=today,
        updated_at=updated_at,
    )
    log(f"  {repo} 流量归档：累计 {len(merged['daily'])} 天 · "
        f"14 天浏览 {merged.get('views_14d', '-')} · 克隆 {merged.get('clones_14d', '-')} · "
        f"来源 {len(merged['referrers'])} 条")
    return merged, views_payload, clones_payload


def _refresh_star_history(ctx: CollectContext, repo: str, token: str,
                          current_stars: int, hist: dict) -> bool:
    """星标历史：首次全量回填，之后 star 数一变就整体重拉（自愈取消 star 的漂移）。

    限制每轮回填的页数，避免大仓库占用过多 API 请求额度；匿名配额仅 60 次/小时，
    超过 500 Star 时跳过分页回填，避免耗尽配额拖垮主快照。
    """
    if not token and not shutil.which("gh") and current_stars > 500:
        log(f"  {repo}：仓库超过 500 Star，匿名配额不足以分页回填历史，"
            "添加 GitHub Token 后自动开启完整 Star 历史与 14 天流量归档")
        return False
    entry = hist.get(repo)
    if current_stars > 3900:
        return False
    if entry and entry.get("events_total") == current_stars:
        return False   # 没变化（含取消/新增抵消的情形，可接受）
    try:
        events = gh_api(f"repos/{repo}/stargazers?per_page=100", token,
                        paginate=True, max_pages=40,
                        accept="application/vnd.github.star+json")
    except RuntimeError as exc:
        log(f"⚠️  {repo} star 历史拉取失败（下轮再试）：{exc}")
        return False
    dates = [e.get("starred_at", "") for e in events if isinstance(e, dict)]
    folded = fold_star_history(dates)
    folded["refreshed_at"] = now_iso()
    folded["net_stars_now"] = current_stars
    hist[repo] = folded
    log(f"  {repo} star 历史：{folded['events_total']} 个事件 / "
        f"{len(folded['series'])} 天（当前净值 {current_stars}）")
    return True


def collect_repos(ctx: CollectContext) -> RunResult:
    token = ctx.cred.get("GITHUB_TOKEN") or ""
    repos = [t["external_id"] for t in ctx.options.get("targets", []) if t.get("external_id")]
    if not repos:
        log("GitHub：该连接下还没有配置任何仓库 target")
        return RunResult()

    store = ctx.state.load("repos", {"history": {}})
    traffic_store = ctx.state.load("traffic", {})
    if not isinstance(traffic_store, dict):
        traffic_store = {}
    previous = store.get("latest") or {}
    snapshot: dict[str, dict] = {}
    failed_repos: list[str] = []
    failed_releases: list[str] = []
    refresh_time = now_iso()
    today = today_utc().isoformat()
    can_read_traffic = bool(token or shutil.which("gh"))
    for repo in repos:
        try:
            info = gh_api(f"repos/{repo}", token)
            if not isinstance(info, dict) or not isinstance(info.get("stargazers_count"), int):
                raise RuntimeError("Missing repository snapshot in GitHub's response")
        except (RuntimeError, ValueError) as exc:
            log(f"⚠️  {repo} 拉取失败：{exc}")
            failed_repos.append(repo)
            # A failed refresh must not replace the previous snapshot with an empty one.
            if len(failed_repos) == len(repos):
                raise
            continue

        entry = {
            "collected_at": refresh_time,
            "stars": info.get("stargazers_count"),
            "forks": info.get("forks_count"),
            "watchers": info.get("subscribers_count"),
            "open_issues": info.get("open_issues_count"),
            "pushed_at": info.get("pushed_at"),
            "license": (info.get("license") or {}).get("spdx_id"),
        }

        # Release 资产下载量：反映有多少人绕过商店直接装 APK / 自建镜像
        try:
            releases = gh_api(f"repos/{repo}/releases?per_page=100", token, paginate=True)
            if not isinstance(releases, list):
                raise RuntimeError("Missing release list in GitHub's response")
            downloads = 0
            per_release = {}
            timeline = []
            for rel in releases:
                count = sum(a.get("download_count", 0) for a in rel.get("assets", []))
                tag = rel.get("tag_name", "?")
                if count:
                    per_release[tag] = count
                downloads += count
                # 带发布时间的明细：安卓直装没有自动更新，单版本下载量 ≈ 主动更新的活跃用户，
                # 是推算直装侧活跃规模的唯一依据，所以时间必须留下
                timeline.append({
                    "tag": tag,
                    "published_at": (rel.get("published_at") or "")[:10],
                    "downloads": count,
                })
            entry["release_downloads_total"] = downloads
            entry["release_downloads_by_tag"] = per_release
            entry["release_count"] = len(releases)
            entry["release_timeline"] = timeline[:40]
        except (RuntimeError, ValueError) as exc:
            log(f"⚠️  {repo} release 拉取失败：{exc}")
            failed_releases.append(repo)
            for key in ("release_downloads_total", "release_downloads_by_tag", "release_count", "release_timeline"):
                if key in previous.get(repo, {}):
                    entry[key] = previous[repo][key]
            entry["releases_stale"] = True

        # GitHub 仅保留 14 天滚动流量，永久归档到 connection 级状态 "traffic"
        if can_read_traffic:
            traffic_entry, views_payload, clones_payload = _collect_repo_traffic(
                repo, token, traffic_store.get(repo),
                today=today, updated_at=refresh_time,
            )
            traffic_store[repo] = traffic_entry
            if isinstance(views_payload, dict):
                entry["views_14d"] = views_payload.get("count")
                entry["views_14d_uniques"] = views_payload.get("uniques")
            if isinstance(clones_payload, dict):
                entry["clones_14d"] = clones_payload.get("count")
                entry["clones_14d_uniques"] = clones_payload.get("uniques")
        else:
            traffic_store[repo] = _preserve_traffic_entry(
                traffic_store.get(repo), status="anonymous", updated_at=refresh_time,
            )

        snapshot[repo] = entry
        log(f"GitHub：{repo} ★{entry['stars']} · issue {entry['open_issues']} · "
            f"release 下载 {entry.get('release_downloads_total', '-')}")

    history = store.setdefault("history", {})
    latest = dict(snapshot)
    for repo in failed_repos:
        last_day = max((day for day, entries in history.items() if repo in entries), default=None)
        latest[repo] = {"collected_at": last_day, **previous.get(repo, {}), "stale": True}
    store["latest"] = latest
    earlier_today = history.get(today, {})
    daily = {
        repo: {"stars": v.get("stars"), "forks": v.get("forks"),
               "open_issues": v.get("open_issues"),
               "release_downloads_total": (earlier_today.get(repo, {}).get("release_downloads_total")
                                           if repo in failed_releases else v.get("release_downloads_total"))}
        for repo, v in snapshot.items()
    }
    # Preserve the last complete same-day aggregate. On a new day, a subset of
    # successful repos can still supply a snapshot for apps bound only to those repos.
    if not failed_repos:
        history[today] = daily
    elif not all(repo in history.get(today, {}) for repo in repos):
        # The successful subset belongs to this refresh alone.
        history[today] = daily
    store["_updated_at"] = refresh_time
    ctx.state.save("repos", store)

    traffic_store["_updated_at"] = refresh_time
    ctx.state.save("traffic", traffic_store)

    # star 历史（事件级回填 + 变化时刷新）——独立状态，失败不影响主快照
    hist = ctx.state.load("star_history", {})
    changed = False
    for repo, entry in snapshot.items():
        stars = entry.get("stars") or 0
        if stars and _refresh_star_history(ctx, repo, token, stars, hist):
            changed = True
    if changed:
        hist["_updated_at"] = now_iso()
        ctx.state.save("star_history", hist)

    # star 历史本来没有「原始件」（是我们自己轮询构造的），按日落一份快照进 raw，
    # 否则 DB 一丢这条历史就没了——参见产品文档 §6.3
    if not failed_repos and not failed_releases:
        ctx.raw.write(f"repos/{today}.json",
                      json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True))
    failure_types = []
    if failed_repos:
        failure_types.append(f"Repository refresh failed ({', '.join(failed_repos)})")
    if failed_releases:
        failure_types.append(f"Release refresh failed ({', '.join(failed_releases)})")

    return RunResult(fetched=len(snapshot), partial_error=". ".join(failure_types) or None,
                     stats={"repos": len(snapshot), "failed_repos": failed_repos,
                            "failed_releases": failed_releases})
