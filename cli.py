#!/usr/bin/env python3
"""AppDials command-line tools for collection, diagnostics and backups."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from src import _paths  # noqa: F401 — 先挂 packages 路径
from src.bootstrap import bootstrap_all


def _logging():
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(message)s",
                        datefmt="%H:%M:%S")
    # CLI 跑采集也要把日志按 trace 落进 run_log——排障看的是 Run 详情页，
    # 不能因为是命令行触发的就少一份现场
    from src.trace import install_run_log_handler
    install_run_log_handler()


def main() -> int:
    parser = argparse.ArgumentParser(prog="appdials", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("serve", help="Run the web server on 127.0.0.1:8080")
    p = sub.add_parser("collect", help="Run collectors, optionally filtered by platform or collector key")
    p.add_argument("--provider", choices=["apple", "play", "github"])
    p.add_argument("--collector")
    sub.add_parser("rebuild", help="Rebuild dashboards from stored reports")
    replay = sub.add_parser("replay-apple", help="Reparse saved Apple Analytics reports offline")
    replay.add_argument("--app", help="Only reparse the app with this key")
    p = sub.add_parser("import-legacy", help="Import a legacy file-based installation")
    p.add_argument("--from", dest="src", default=None)
    p = sub.add_parser("verify-migration", help="Compare a migrated app with a legacy dashboard file")
    p.add_argument("--against", required=True)
    p.add_argument("--app", default=None)
    p = sub.add_parser("export", help="Back up the database and raw reports")
    p.add_argument("--out", required=True)
    p.add_argument("--include-key", action="store_true",
                   help="Include the master key for migration. Anyone with this archive can decrypt saved credentials.")
    p = sub.add_parser("import-archive", help="Restore a verified backup archive")
    p.add_argument("archive")
    p.add_argument("--force", action="store_true", help="Overwrite the current database and matching files")
    sub.add_parser("doctor", help="Check the database, scheduler and connections")
    p = sub.add_parser("reset-password", help="Set or generate a new admin password")
    p.add_argument("password", nargs="?")

    verify = sub.add_parser("verify-archive", help="Verify a backup manifest and SQLite integrity offline")
    verify.add_argument("archive")
    args = parser.parse_args()
    _logging()

    # import-archive 必须在自举之前：bootstrap 会先建出一个空库，
    # 导入看到「db 已存在」就会拒绝——而那个空库根本不是用户的数据
    if args.cmd == "verify-archive":
        from src.services.archive import verify_archive
        print(verify_archive(Path(args.archive)))
        return 0

    if args.cmd == "import-archive":
        from src.bootstrap import ensure_master_key, load_dotenv_min
        from src.services.archive import import_archive
        load_dotenv_min()
        ensure_master_key()
        report = import_archive(Path(args.archive), force=args.force)
        bootstrap_all()   # 导入后再自举：迁移到最新 schema、清理中断的 Run
        print(f"Import complete. {report}")
        return 0

    if args.cmd == "replay-apple":
        from src.bootstrap import ensure_db, ensure_master_key, load_dotenv_min, reconcile_collectors

        load_dotenv_min()
        ensure_master_key()
        from src.database import SessionLocal
        from src.models import App, CollectorConfig, Run, Target
        from src.services.runner import execute

        ensure_db()
        reconcile_collectors()
        with SessionLocal() as db:
            queries = (db.query(CollectorConfig.id).join(Target, CollectorConfig.target_id == Target.id)
                       .join(App, Target.app_id == App.id).filter(CollectorConfig.collector_key == "apple.analytics"))
            if args.app:
                queries = queries.filter(App.key == args.app)
            ids = [row.id for row in queries]
        failed = False
        replayed = False
        for config_id in ids:
            run_id = execute(config_id, "replay", offline_replay=True)
            with SessionLocal() as db:
                run = db.get(Run, run_id)
                print(f"Replay #{run.id}: {run.status} (dashboard {run.rebuild_status or 'unchanged'})")
                if run.error:
                    print(f"  {run.error}")
                replayed |= run.status == "ok" and run.rebuild_status == "ok"
                failed |= run.status == "failed" or run.rebuild_status == "failed"
        if not ids:
            print("No matching Apple Analytics configuration.")
        return int(failed or (bool(args.app) and not replayed))

    bootstrap_all()

    if args.cmd == "serve":
        import uvicorn
        uvicorn.run("server:app", host="127.0.0.1", port=8080, reload=False)
        return 0

    if args.cmd == "collect":
        from src.services import runner
        run_ids = runner.execute_all(trigger="cli", provider=args.provider,
                                     collector=args.collector)
        from src.database import SessionLocal
        from src.models import Run
        failed = 0
        with SessionLocal() as db:
            for rid in run_ids:
                run = db.get(Run, rid)
                mark = {"ok": "✔", "partial": "⚠", "failed": "✘", "skipped": "⊘"}.get(run.status, "?")
                print(f"  {mark} {run.collector_key:<22} {run.status:<8} "
                      f"Fetched {run.fetched} · Skipped {run.skipped}"
                      + (f" · {run.error}" if run.error else ""))
                failed += run.status in ("failed", "partial")
        return 1 if failed else 0

    if args.cmd == "rebuild":
        from src.services.dashboard.rebuild import rebuild_all
        n = rebuild_all()
        print(f"Dashboard rebuild complete. Apps processed: {n}")
        return 0

    if args.cmd == "import-legacy":
        from src.services.migrate_legacy import import_legacy
        report = import_legacy(Path(args.src) if args.src else None)
        print(f"Import complete. {report}")
        from src.services.dashboard.rebuild import rebuild_all
        rebuild_all()
        print("Dashboards rebuilt. Run verify-migration --against <old-dashboard.json> to compare.")
        return 0

    if args.cmd == "verify-migration":
        from src.services.migrate_legacy import verify
        diffs = verify(Path(args.against), app_key=args.app)
        if not diffs:
            print("All dashboard fields match the legacy data.")
            return 0
        print(f"Found {len(diffs)} differences (showing up to 200)")
        for d in diffs:
            print("  ", d)
        return 1

    if args.cmd == "export":
        from src.services.archive import export_archive
        path = export_archive(Path(args.out), include_key=args.include_key)
        print(f"Exported {path} ({path.stat().st_size / 1024 / 1024:.2f} MiB)")
        if not args.include_key:
            print("Store the master key separately to restore saved credentials. "
                  "Use --include-key to bundle the local key for migration.")
        return 0

    if args.cmd == "doctor":
        from src.services.doctor import run_doctor
        checks = run_doctor()
        worst = 0
        for c in checks:
            mark = {"ok": "✔", "warn": "⚠", "fail": "✘"}[c["status"]]
            print(f"  {mark} {c['name']}: {c['detail']}")
            if c.get("hint"):
                print(f"      → {c['hint']}")
            worst = max(worst, {"ok": 0, "warn": 1, "fail": 2}[c["status"]])
        return 0 if worst < 2 else 1

    if args.cmd == "reset-password":
        import secrets as _secrets

        from src.database import session_scope
        from src.models import Admin
        from src.security import hash_password
        password = args.password or _secrets.token_urlsafe(12)
        with session_scope() as db:
            admin = db.get(Admin, 1)
            admin.password_hash = hash_password(password)
        print(f"New admin password: {password}" if not args.password else "Admin password updated.")
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
