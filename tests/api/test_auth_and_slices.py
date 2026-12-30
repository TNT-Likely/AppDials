"""API 鉴权 + 看板分片防漂移。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from src.main import app
    return TestClient(app)


def test_api_requires_auth(client):
    for path in ("/api/boards/overview", "/api/boards/reputation/pending?app=example",
                 "/api/portfolio", "/api/notify/brief",
                 "/api/connections", "/api/runs",
                 "/api/system/doctor"):
        assert client.get(path).status_code == 401, f"{path} 未拦截未登录请求"


def test_login_and_masked_credentials(client):
    assert client.post("/api/auth/login", json={"password": "wrong"}).status_code == 401
    r = client.post("/api/auth/login", json={"password": "test-password-123"})
    assert r.status_code == 200
    assert client.get("/api/auth/me").status_code == 200
    # providers 声明可用（前端表单的数据源）
    providers = client.get("/api/system/providers").json()
    assert {p["key"] for p in providers} == {"apple", "play", "github"}
    apple = next(p for p in providers if p["key"] == "apple")
    assert any(f["key"] == "ASC_VENDOR_NUMBER" and "PARAMETER_ERROR" in f["help"]
               for f in apple["credential_fields"]), "help 文本是资产，不能丢"


def test_board_slices_cover_frontend_usage():
    """防漂移：板文件里引用的每个数据键必须在该板的分片清单（或 META）里。
    板文件新读了一个键而 slices.py 没加 → 这里红。"""
    from src.services.dashboard.slices import BOARD_KEYS, META_KEYS

    route_by_board = {
        "Overview": "overview", "Trends": "trends", "Acquisition": "acquisition", "Revenue": "revenue",
        "Engagement": "engagement", "Cohort": "cohort", "Devices": "devices",
        "Reputation": "reputation", "Play": "play", "PlayAcquisition": "play-acquisition",
        "PlayInstalls": "play-installs", "PlayDevices": "play-devices",
        "PlayStability": "play-stability", "PlayRevenue": "play-revenue",
        "PlayRatings": "play-ratings",
        "Community": "community", "Health": "health", "Releases": "releases",
    }
    boards_dir = REPO / "web" / "src" / "boards"
    assert boards_dir.exists()
    missing = []
    for tsx in boards_dir.glob("*.tsx"):
        board_key = route_by_board.get(tsx.stem)
        assert board_key, f"未登记的看板文件 {tsx.name}——route_by_board 要补"
        allowed = set(BOARD_KEYS[board_key]) | set(META_KEYS)
        used = set(re.findall(r"\bd\.([a-z_][a-z0-9_]*)", tsx.read_text()))
        for key in used - allowed:
            missing.append(f"{tsx.stem} 用了 {key}，但不在 {board_key} 的分片里")
    assert not missing, "\n".join(missing)


def test_board_payload_served(client):
    """conftest 的测试库没有 App——428 引导（有数据的情况已被迁移校验覆盖）。"""
    r = client.get("/api/boards/overview")
    assert r.status_code in (404, 428)
    assert client.get("/api/boards/not-a-board").status_code == 404
