"""看板分片：board_key → 该板需要的数据键。

META_KEYS 随每个页面下发（页头、导航徽章、Alerts 组件都要），
其余按板切。tests/api/test_board_slices.py 会 grep 前端源码防漂移——
板文件里新引用了某个键而这里没加，测试直接红。
"""

from __future__ import annotations

# 持久化的旧分片在首次读取时按这个版本重建。
SLICE_VERSION = 4

# 每个页面都要的：页头（app / generated_at）、导航徽章（reviews.pending）、
# Alerts 组件（coverage / reviews）
META_KEYS = ("generated_at", "app", "reviews", "coverage", "summary")

# board_key 与前端路由一致（web/src/App.tsx 的 path 去掉开头的 /）
BOARD_KEYS: dict[str, tuple[str, ...]] = {
    "overview": ("kpi", "daily_downloads", "platform_compare", "releases",
                 "sessions_daily", "play_installs_daily", "sources", "recent_releases"),
    "trends": ("daily_downloads", "monthly_downloads", "moving_average_7d",
               "period_compare", "release_impact", "weekly_downloads"),
    "acquisition": ("benchmarks", "discovery_daily", "funnel", "github",
                    "referrers", "sources", "territories", "acquisition"),
    "revenue": ("purchases",),
    "engagement": ("benchmarks", "crashes_by_version", "engagement",
                   "install_delete_daily", "retention", "sessions_daily",
                   "sessions_monthly", "sessions_weekly"),
    "cohort": ("active_aging", "cohorts"),
    "devices": ("download_dimensions", "download_type_daily"),
    "reputation": ("ratings", "ratings_global"),
    "play": ("android_reach", "github", "kpi", "play_installs_daily",
             "play_traffic_daily", "ratings", "source_status"),
    "play-acquisition": ("play_traffic_by_source", "play_traffic_daily",
                         "play_traffic_monthly", "play_traffic_weekly"),
    "play-installs": ("play_installs_daily", "play_installs_monthly",
                      "play_installs_weekly"),
    "play-devices": ("play_dimension_date", "play_dimensions",
                     "play_version_adoption", "play_version_top"),
    "play-stability": ("play_crash_dimensions", "play_crashes_daily"),
    "play-ratings": ("play_rating_dims", "play_ratings_daily", "play_reviews", "ratings"),
    "releases": ("retrospective",),
    "community": ("github", "kpi", "star_history"),
    "health": ("freshness", "source_status"),
}


def slice_payload(full: dict) -> dict[str, dict]:
    """完整载荷 → {"meta": {...}, "<board_key>": {...}}。"""
    out = {"meta": {k: full.get(k) for k in META_KEYS}}
    out["meta"]["slice_version"] = SLICE_VERSION
    out["meta"]["app"] = {
        **(full.get("app") or {}),
        "github_through": next((r["latest"] for r in full.get("freshness", [])
                                if r["platform"] == "GitHub"), None),
    }
    for board, keys in BOARD_KEYS.items():
        out[board] = {k: full.get(k) for k in keys}
    # 总览最多比较两个 90 天窗口，版本卡只用汇总，无需下发逐日明细和评论。
    overview = out["overview"]
    # Fresh installations get the discovery breakdown from App Downloads.
    overview["download_dimensions"] = {
        "source": (full.get("download_dimensions") or {}).get("source", []),
    }
    for key in ("sessions_daily", "play_installs_daily"):
        overview[key] = (overview[key] or [])[-180:]
    releases = full.get("retrospective") or []
    overview["recent_releases"] = [
        {key: row[key] for key in ("source", "date", "version", "before", "after")}
        for source in ("ios", "play")
        for row in [r for r in releases if r["source"] == source][:3]
    ]
    return out
