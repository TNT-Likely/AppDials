"""export / import：整个实例打包成一个 tar.gz，可带走可还原。

原始件不入 git 之后，这就是唯一的异地副本手段（产品文档 §6.4）——
它的可靠性比功能多少重要得多，所以刻意保持"笨"：tar + gzip + 一份清单，
十年后没有 AppDials 也解得开。

主密钥默认**不进归档**：归档里已经有加密后的凭据，把钥匙放一起等于
归档泄露 = 凭据泄露。换机迁移用 --include-key 显式带上。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from contextlib import closing
import logging
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from ..config import get_settings
from ..version import __version__

logger = logging.getLogger("appdials.archive")


def export_archive(out: Path, *, include_key: bool = False) -> Path:
    settings = get_settings()
    data_dir = settings.data_dir
    out = out if out.suffix else out.with_suffix(".tar.gz")
    out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        # SQLite 在 WAL 下不能直接拷文件——用 backup API 拿一致性快照
        db_snapshot = Path(tmp) / "appdials.db"
        src = sqlite3.connect(settings.database_url.removeprefix("sqlite:///"))
        dst = sqlite3.connect(db_snapshot)
        with dst:
            src.backup(dst)
        src.close()
        dst.close()

        manifest = {
            "format": 2,
            "app": "appdials",
            "version": __version__,
            "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "includes_master_key": include_key and settings.master_key_path.exists(),
        }

        staging = Path(tmp) / "export.tar.gz"
        files = {"appdials.db": db_snapshot}
        raw = data_dir / "raw"
        if raw.is_dir():
            files.update({p.relative_to(data_dir).as_posix(): p for p in sorted(raw.rglob("*"))
                          if p.is_file() and not p.is_symlink()})
        if manifest["includes_master_key"]:
            files[".master_key"] = settings.master_key_path
        hashes = {}
        with tarfile.open(staging, "w:gz", dereference=True) as tar:
            for name, path in files.items():
                hashes[name] = digest(path)
                tar.add(path, arcname=name, recursive=False)
            manifest["sha256"] = hashes
            manifest_path = Path(tmp) / "MANIFEST.json"
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
            tar.add(manifest_path, arcname="MANIFEST.json")
        staging.chmod(0o600)
        verify_archive(staging)
        os.replace(staging, out)

    logger.info("已导出 %s（%d MB，含主密钥=%s）", out,
                out.stat().st_size // 1024 // 1024, include_key)
    return out


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _unpack(archive: Path, staging: Path) -> dict:
    """先在空目录校验，包括旧版未附摘要的归档。"""
    with tarfile.open(archive, "r:gz") as tar:
        files = set()
        for member in tar:
            name = member.name
            dest = Path(name)
            if (dest.is_absolute() or ".." in dest.parts or dest.as_posix() != name or
                    name not in {"appdials.db", "beemetrics.db", ".master_key", "MANIFEST.json", "raw"}
                    and not name.startswith("raw/")):
                raise ValueError("备份包含未知路径")
            if member.isdir() and dest.parts[0] == "raw":
                continue
            if not member.isfile() or name == "raw" or name in files:
                raise ValueError("备份包含重复或异常文件")
            files.add(name)
            tar.extract(member, staging, filter="data")

    if "MANIFEST.json" not in files:
        raise ValueError("Missing backup manifest")
    manifest = json.loads((staging / "MANIFEST.json").read_text())
    if manifest.get("app") not in ("appdials", "beemetrics") or manifest.get("format") not in (1, 2):
        raise ValueError("Unsupported backup format")
    db_name = manifest["app"] + ".db"
    if files.intersection({"appdials.db", "beemetrics.db"}) != {db_name}:
        raise ValueError("Invalid database entry")
    if manifest["format"] == 2:
        hashes = manifest["sha256"]
        if set(hashes) != files - {"MANIFEST.json"}:
            raise ValueError("文件清单不完整")
        for name, expected in hashes.items():
            if digest(staging / name) != expected:
                raise ValueError(f"文件校验失败：{name}")
    # First verify the manifest using the original archive names.
    if db_name != "appdials.db":
        (staging / db_name).rename(staging / "appdials.db")
    if ".master_key" in files:
        key = staging / ".master_key"
        if len(bytes.fromhex(key.read_text().strip())) != 32:
            raise ValueError("主密钥格式异常")
        key.chmod(0o600)
    with closing(sqlite3.connect(staging / "appdials.db")) as db:
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("数据库完整性检查失败")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"app", "series", "admin", "connection", "board_payload"} <= tables:
            raise ValueError("缺少 AppDials 数据表")
    return {"raw_files": sum(name.startswith("raw/") for name in files),
            "db": True, "master_key": ".master_key" in files, "format": manifest["format"]}


def verify_archive(archive: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        try:
            return _unpack(archive, Path(tmp))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, EOFError,
                sqlite3.Error, tarfile.TarError) as exc:
            raise RuntimeError(f"备份校验失败：{exc}") from exc


def import_archive(archive: Path, *, force: bool = False) -> dict:
    settings = get_settings()
    data_dir = settings.data_dir
    db_path = Path(settings.database_url.removeprefix("sqlite:///"))
    if db_path.exists() and not force:
        raise RuntimeError("数据库已存在。确认覆盖请勾选「覆盖当前数据」或在命令行加 --force")
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=data_dir) as tmp:
        staging = Path(tmp)
        try:
            result = _unpack(archive, staging)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, EOFError,
                sqlite3.Error, tarfile.TarError) as exc:
            raise RuntimeError(f"备份校验失败：{exc}") from exc

        from ..database import engine
        engine.dispose()
        # 用 SQLite 的在线备份接口完成事务替换，坏包或写入失败保留原库。
        raw = staging / "raw"
        if raw.is_dir():
            shutil.copytree(raw, data_dir / "raw", dirs_exist_ok=True)
        with closing(sqlite3.connect(staging / "appdials.db")) as src, \
                closing(sqlite3.connect(db_path)) as dst:
            src.backup(dst)
        if result["master_key"]:
            os.replace(staging / ".master_key", settings.master_key_path)
        os.replace(staging / "MANIFEST.json", data_dir / "MANIFEST.json")
    logger.info("导入完成：数据库已校验 · 原始文件 %d 个", result["raw_files"])
    return result
