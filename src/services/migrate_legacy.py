"""从旧布局（metrics/ + data/*.json + .env + secrets/）导入到新系统。

四步：建配置（连接/App/Target）→ 导凭据（加密入库）→ 搬原始件 → 状态进 series 表。
随后必须跑 verify()：逐字段 diff 新构建的看板载荷与旧 data.json——
「看板数字与现在逐项一致」必须是能跑的命令，不能靠人眼看 15 个页面。

原始件用 copy2 而不是 move：保留 mtime（Play 的 updated 比对靠它），
且旧管线在迁移验证通过前继续可用（回退点）。
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from datetime import date
from pathlib import Path

from .._paths import ROOT
from ..config import get_settings
from ..database import SessionLocal
from ..models import App, Connection, Target
from ..security import encrypt_credentials

logger = logging.getLogger("appdials.migrate")


def _read_file(path_env: str, default_rel: str) -> str | None:
    rel = os.environ.get(path_env, default_rel)
    p = Path(rel) if Path(rel).is_absolute() else ROOT / rel
    return p.read_text(encoding="utf-8") if p.exists() else None


def _load_json(rel: str, default=None):
    p = ROOT / rel
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return default


def import_legacy(legacy_root: Path | None = None) -> dict:
    """幂等：连接/App/Target 按唯一键跳过已有；raw 只复制缺失的文件；状态整体覆盖
    （旧文件就是当前真相）。"""
    src_root = legacy_root or ROOT
    settings = get_settings()
    report: dict[str, int | str] = {}

    apps_spec = os.environ.get("ASC_APPS", "").split(",")[0]
    app_key, _, apple_id = apps_spec.partition(":")
    app_key, apple_id = app_key.strip(), apple_id.strip()
    package = os.environ.get("PLAY_PACKAGE", "").strip()
    repos = [r.strip() for r in os.environ.get("GITHUB_REPOS", "").split(",") if r.strip()]
    if not app_key or not apple_id.isdigit() or not package or not repos:
        raise ValueError("Legacy import needs ASC_APPS=name:appleID, PLAY_PACKAGE and GITHUB_REPOS.")

    with SessionLocal() as db:
        # ① 连接（凭据从 .env + secrets/ 收敛进加密存储）
        def ensure_conn(provider: str, name: str, creds: dict[str, str]) -> Connection:
            row = (db.query(Connection)
                   .filter(Connection.provider == provider, Connection.key == "default")
                   .first())
            if row is None:
                row = Connection(provider=provider, key="default", name=name)
                db.add(row)
            row.credentials_enc = encrypt_credentials({k: v for k, v in creds.items() if v})
            db.flush()
            return row

        p8 = _read_file("ASC_P8_PATH", "secrets/AuthKey_XXXXXXXXXX.p8")
        apple_conn = ensure_conn("apple", "App Store Connect", {
            "ASC_ISSUER_ID": os.environ.get("ASC_ISSUER_ID", ""),
            "ASC_KEY_ID": os.environ.get("ASC_KEY_ID", ""),
            "ASC_VENDOR_NUMBER": os.environ.get("ASC_VENDOR_NUMBER", ""),
            "ASC_P8": p8 or "",
        })
        sa = _read_file("PLAY_SA_JSON_PATH", "secrets/play-service-account.json")
        play_conn = ensure_conn("play", "Google Play", {
            "PLAY_SA_JSON": sa or "",
            "PLAY_GCS_BUCKET": os.environ.get("PLAY_GCS_BUCKET", ""),
        })
        github_conn = ensure_conn("github", "GitHub", {
            "GITHUB_TOKEN": os.environ.get("GITHUB_TOKEN", ""),
        })

        # ② App 与 Target。app.key 必须等于旧 ASC_APPS 的名字——
        #    ratings/reviews/versions 状态都按这个名字键控，换了就对不上（models.App 注释）
        app = db.query(App).filter(App.key == app_key).first()
        if app is None:
            app = App(key=app_key, name=app_key)
            db.add(app)
            db.flush()

        def ensure_target(conn: Connection, external_id: str, config: dict | None = None):
            row = (db.query(Target)
                   .filter(Target.connection_id == conn.id,
                           Target.external_id == external_id).first())
            if row is None:
                db.add(Target(app_id=app.id, connection_id=conn.id,
                              external_id=external_id,
                              config=json.dumps(config) if config else None))

        ensure_target(apple_conn, apple_id)
        ensure_target(play_conn, package)
        for i, repo in enumerate(repos):
            ensure_target(github_conn, repo, {"main": True} if i == 0 else None)
        db.commit()

        # ③ 原始件 → 新布局（第一层是连接 key，target 级再加一层标识）
        raw_src = src_root / "data" / "raw"
        raw_dst = settings.raw_dir
        moves = [
            (raw_src / "apple" / "sales", raw_dst / "apple/default/sales"),
            (raw_src / "apple" / "sales_monthly", raw_dst / "apple/default/sales_monthly"),
            (raw_src / "apple" / "sales_weekly", raw_dst / "apple/default/sales_weekly"),
            (raw_src / "apple" / "sales_yearly", raw_dst / "apple/default/sales_yearly"),
            (raw_src / "apple" / "analytics",
             raw_dst / f"apple/default/{apple_id}/analytics"),
            (raw_src / "play", raw_dst / f"play/default/{package}"),
        ]
        copied = 0
        for src, dst in moves:
            if not src.exists():
                continue
            # dst 可能嵌在 src 里（例如 data/raw/play/default/）。
            # 先收集文件并排除目标子树，以免递归复制刚写入的文件。
            files = [f for f in sorted(src.rglob("*"))
                     if f.is_file() and dst.resolve() not in f.resolve().parents]
            for f in files:
                target = dst / f.relative_to(src)
                if target.exists():
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, target)  # copy2：保 mtime，Play 的 updated 比对靠它
                copied += 1
        report["raw_files_copied"] = copied

        # ④ 状态 → series 表
        from .stores import DbStateStore

        apple_conn_state = DbStateStore(f"apple:default")
        apple_target_state = DbStateStore(f"apple:default:{apple_id}", app_id=app.id)
        play_target_state = DbStateStore(f"play:default:{package}", app_id=app.id)
        github_conn_state = DbStateStore("github:default")

        def imp(store: DbStateStore, state_key: str, rel: str) -> bool:
            value = _load_json(rel)
            if value is None:
                return False
            store.save(state_key, value)
            return True

        imported = 0
        # 基线文件名带日期，取最新的一份
        apple_baselines = sorted((src_root / "data" / "apple").glob("baseline_*.json"))
        play_baselines = sorted((src_root / "data" / "play").glob("baseline_*.json"))

        for ok in [
            imp(apple_conn_state, "sales_daily", "data/apple/sales_daily.json"),
            imp(apple_conn_state, "sales_periodic", "data/apple/sales_periodic.json"),
            imp(apple_conn_state, "coverage", "data/apple/coverage.json"),
            imp(apple_target_state, "reviews", "data/apple/reviews.json"),
            imp(apple_target_state, "ratings_summary", "data/apple/ratings_summary.json"),
            imp(apple_target_state, "versions", "data/apple/versions.json"),
            imp(apple_target_state, "analytics_requests", "data/apple/analytics_requests.json"),
            imp(apple_target_state, "review_overrides", "data/apple/review_overrides.json"),
            imp(apple_target_state, "analytics_index", "data/apple/analytics/index.json"),
            imp(apple_target_state, "analytics_series", "data/apple/analytics/series.json"),
            imp(play_target_state, "public_listing", "data/play/public_listing.json"),
            imp(play_target_state, "series", "data/play/series.json"),
            imp(play_target_state, "vitals", "data/play/vitals.json"),
            imp(play_target_state, "reviews", "data/play/reviews.json"),
            imp(play_target_state, "gcs_index", "data/play/gcs_index.json"),
            imp(github_conn_state, "repos", "data/github/repos.json"),
        ]:
            imported += int(ok)
        if apple_baselines:
            apple_target_state.save("baseline",
                                    json.loads(apple_baselines[-1].read_text()))
            imported += 1
        if play_baselines:
            play_target_state.save("baseline",
                                   json.loads(play_baselines[-1].read_text()))
            imported += 1
        report["states_imported"] = imported
        report["app"] = app_key

    # 采集器配置对账（新建的连接/target 要挂上 11 个采集器）
    from ..bootstrap import reconcile_collectors
    reconcile_collectors()

    logger.info("旧数据导入完成：raw 复制 %s 个 · 状态 %s 份",
                report["raw_files_copied"], report["states_imported"])
    return report


def deep_diff(a, b, path="$", out=None) -> list[str]:
    """新旧看板载荷的逐字段 diff。列出差异路径，供人判断而不是只给红绿。"""
    if out is None:
        out = []
    if len(out) > 200:
        return out
    if type(a) is not type(b):
        out.append(f"{path}: 类型 {type(a).__name__} != {type(b).__name__}（{a!r} vs {b!r}）")
        return out
    if isinstance(a, dict):
        for k in sorted(a.keys() | b.keys()):
            if k not in a:
                out.append(f"{path}.{k}: 仅旧侧有")
            elif k not in b:
                out.append(f"{path}.{k}: 仅新侧有")
            else:
                deep_diff(a[k], b[k], f"{path}.{k}", out)
        return out
    if isinstance(a, list):
        if len(a) != len(b):
            out.append(f"{path}: 长度 {len(a)} != {len(b)}")
            return out
        for i, (x, y) in enumerate(zip(a, b)):
            deep_diff(x, y, f"{path}[{i}]", out)
        return out
    if a != b:
        out.append(f"{path}: {a!r} != {b!r}")
    return out


def verify(against: Path, app_key: str | None = None) -> list[str]:
    """新构建的完整载荷 vs 旧 data.json。0 条差异才算迁移通过。"""
    old = json.loads(against.read_text(encoding="utf-8"))
    as_of = date.fromisoformat(old["generated_at"][:10])

    from .dashboard.rebuild import rebuild_app

    with SessionLocal() as db:
        query = db.query(App)
        app = (query.filter(App.key == app_key).first() if app_key
               else query.order_by(App.sort, App.id).first())
        if app is None:
            return ["数据库里没有 App——先跑 import"]
        new = rebuild_app(db, app, as_of=as_of)

    # generated_at 是构建时刻，必然不同
    old.pop("generated_at", None)
    new = {k: v for k, v in new.items() if k != "generated_at"}
    # JSON 往返一次，把 tuple/int 键等 Python 侧形态归一成 JSON 形态再比
    new = json.loads(json.dumps(new, ensure_ascii=False))
    return deep_diff(new, old)
