"""Initialize the master key before loading API routers and starting the scheduler."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from . import _paths  # noqa: F401 — 挂 packages 路径，必须最先
from .bootstrap import ensure_master_key, load_dotenv_min
from .config import get_settings

load_dotenv_min()
ensure_master_key()
get_settings.cache_clear()   # 双保险：主密钥落盘后再冻结 settings

logging.basicConfig(level=logging.INFO, format="%(message)s")

from fastapi import FastAPI  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402

from ._paths import ROOT  # noqa: E402
from .error_handling import install_error_handlers  # noqa: E402
from .logging_ring import install_ring_handler  # noqa: E402
from .observability import install_observability  # noqa: E402
from .routers import (  # noqa: E402
    apple_notifications, apps, aso, auth, boards, collectors, connections, data_tools, inbox, notify,
    platform_events, portfolio, public_profiles, releases, reports, runs, system,
)
from .trace import install_run_log_handler  # noqa: E402


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 每步 try/except：一个数据源配错了不该让整个系统起不来——
    # 否则用户连进界面改配置的机会都没有
    from .bootstrap import (
        ensure_admin,
        ensure_db,
        mark_stale_runs,
        purge_legacy_baselines,
        reconcile_collectors,
    )
    from .services import scheduler

    logger = logging.getLogger("appdials")
    for step in (ensure_db, purge_legacy_baselines, ensure_admin, reconcile_collectors,
                 mark_stale_runs, install_ring_handler, install_run_log_handler, scheduler.start):
        try:
            step()
        except Exception:  # noqa: BLE001
            logger.exception("启动步骤 %s 失败（继续启动）", step.__name__)
    yield
    scheduler.shutdown()


app = FastAPI(title="AppDials", lifespan=lifespan, docs_url=None, redoc_url=None)

install_observability(app)
install_error_handlers(app)

# 健康检查挂根路径不挂 /api 前缀——挂在 API 前缀下会让容器健康检查
# 每 30 秒制造一条 404 日志噪声
@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    from sqlalchemy import text

    from .database import SessionLocal
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return {"status": "ready"}
    except Exception as exc:  # noqa: BLE001
        return JSONResponse(status_code=503, content={"status": str(exc)[:200]})


for module in (auth, connections, apps, aso, collectors, runs, boards, data_tools, releases, reports,
               inbox, notify, portfolio, public_profiles, system, platform_events, apple_notifications):
    app.include_router(module.router)


# ── SPA 托管：必须注册在所有 API 路由之后，否则 catch-all 会把 API 抢走 ──
_STATIC = ROOT / "static"
if not _STATIC.exists():
    _STATIC = ROOT / "web" / "dist"   # 本地开发跑过 build 时的位置

_PROTECTED = ("api/", "healthz", "ready", "docs", "openapi.json")


@app.get("/{full_path:path}", include_in_schema=False)
def spa(full_path: str):
    if full_path.startswith(_PROTECTED):
        return JSONResponse(status_code=404, content={"error": {"code": "not_found",
                                                                "message": full_path}})
    if _STATIC.exists():
        candidate = (_STATIC / full_path).resolve()
        if (full_path and candidate.is_file()
                and candidate.is_relative_to(_STATIC.resolve())):
            return FileResponse(candidate)
        index = _STATIC / "index.html"
        if index.exists():
            return FileResponse(index)
    return JSONResponse(status_code=503, content={"error": {
        "code": "frontend_not_built",
        "message": "Run pnpm --dir web build to serve the dashboard."}})
