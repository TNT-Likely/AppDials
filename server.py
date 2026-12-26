"""uvicorn 入口 shim：uvicorn server:app。真正的装配在 src/main.py。"""

from src.main import app  # noqa: F401
