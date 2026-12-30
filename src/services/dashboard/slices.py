"""看板分片：board_key → 该板需要的数据键。

META_KEYS 随每个页面下发（页头、导航徽章、Alerts 组件都要），
其余按板切。tests/api/test_board_slices.py 会 grep 前端源码防漂移——
板文件里新引用了某个键而这里没加，测试直接红。
"""

from __future__ import annotations

# 持久化的旧分片在首次读取时按这个版本重建。
SLICE_VERSION = 6

# 每个页面都要的：页头（app / generated_at）、导航徽章（reviews.pending）、
# Alerts 组件（coverage / reviews）
META_KEYS = ("generated_at", "app", "reviews", "coverage", "summary")

# board_key 与前端路由一致（web/src/App.tsx 的 path 去掉开头的 /）
BOARD_KEYS: dict[str, tuple[str, ...]] = {
    "overview": ("kpi", "daily_downloads", "platform_compare", "releases",
                 "sessions_daily", "play_installs_daily", "recent_releases",
                 "purchases", "play_commerce"),
    "trends": ("daily_downloads", "monthly_downloads", "moving_average_7d",
               "period_compare", "release_impact", "weekly_downloads"),
    "acquisition": ("discovery_daily", "funnel", "github", "referrers",
                    "territories", "acquisition", "web_preview_daily",
                    "web_preview_dims", "install_channels",
                    "discovery_campaigns", "preorder_daily",
                    "storefront_experiments", "aso_ranks"),
    "revenue": ("purchases", "apple_finance", "apple_subscriptions",
                "apple_subscriber_cohorts", "apple_reconciliation"),
    "engagement": ("crashes_by_version", "crashes_daily", "engagement",
                   "install_delete_daily", "retention", "sessions_daily",
                   "sessions_monthly", "sessions_weekly", "sessions_period",
                   "apple_diagnostics"),
    "cohort": ("active_aging", "cohorts"),
    "devices": ("download_dimensions", "download_type_daily",
                "install_perf_daily", "install_channels"),
    "reputation": ("ratings", "ratings_global"),
    "play": ("android_reach", "github", "kpi", "play_installs_daily",
             "play_traffic_daily", "ratings", "source_status"),
    "play-acquisition": ("play_traffic_by_source", "play_traffic_daily",
                         "play_traffic_monthly", "play_traffic_weekly",
                         "play_traffic_by_country"),
    "play-installs": ("play_installs_daily", "play_installs_monthly",
                      "play_installs_weekly"),
    "play-devices": ("play_dimension_date", "play_dimensions",
                     "play_version_adoption", "play_version_top"),
    "play-stability": ("play_crash_dimensions", "play_crashes_daily",
                       "play_vitals_daily", "play_error_issues",
                       "play_vitals_anomalies"),
    "play-revenue": ("play_commerce", "play_reconciliation"),
    "play-ratings": ("play_rating_dims", "play_ratings_daily", "play_reviews", "ratings"),
    "releases": ("retrospective", "releases", "apple_diagnostics",
                 "play_error_issues", "play_tracks", "storefront_experiments"),
    "community": ("github", "kpi", "star_history", "github_traffic"),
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
    if isinstance(overview.get("purchases"), dict):
        p = overview["purchases"]
        overview["purchases"] = {
            "daily": (p.get("daily") or [])[-180:],
            "lifetime_purchases": p.get("lifetime_purchases"),
            "lifetime_proceeds_usd": p.get("lifetime_proceeds_usd"),
            "first_date": p.get("first_date"),
            "last_date": p.get("last_date"),
        }
    if isinstance(overview.get("play_commerce"), dict):
        pc = overview["play_commerce"]
        overview["play_commerce"] = {
            "permission_denied": pc.get("permission_denied", False),
            "daily": (pc.get("daily") or [])[-180:],
            "earnings_monthly": (pc.get("earnings_monthly") or [])[-12:],
            "subscriptions_daily": (pc.get("subscriptions_daily") or [])[-180:],
        }
    releases = full.get("retrospective") or []
    overview["recent_releases"] = [
        {key: row[key] for key in ("source", "date", "version", "before", "after")}
        for source in ("ios", "play")
        for row in [r for r in releases if r["source"] == source][:3]
    ]
    return out
