"""测试基座：每个会话一个隔离的 data 目录 + 内存外的临时 SQLite。

必须在 import src.* 之前设好环境变量——settings 是 lru_cache 的，晚了就冻住真库。
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

# Use an isolated installation even on a machine with live app settings.
_TEST_DIR = tempfile.TemporaryDirectory(prefix="appdials-test-")
for key in list(os.environ):
    if key.startswith(("ASC_", "PLAY_", "GITHUB_", "APPDIALS_", "BEEMETRICS_")):
        os.environ.pop(key)
os.environ["APPDIALS_DATA_DIR"] = _TEST_DIR.name
os.environ["APPDIALS_ADMIN_PASSWORD"] = "test-password-123"
os.environ["TZ"] = "Asia/Shanghai"

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "packages" / "appdials_providers" / "src"))

import pytest  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _bootstrap():
    """建库建管理员。不 load_dotenv（见上）。"""
    from src import bootstrap
    from src.config import Settings, get_settings

    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(Settings.model_config, "env_file", None)
        patch.setattr(bootstrap, "load_dotenv_min", lambda: None)
        get_settings.cache_clear()
        bootstrap.ensure_master_key()
        bootstrap.ensure_db()
        bootstrap.ensure_admin()
        yield


@pytest.fixture
def db():
    from src.database import SessionLocal

    with SessionLocal() as session:
        yield session
