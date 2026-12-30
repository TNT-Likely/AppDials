"""单点版本号。构建时由 Dockerfile 的 ARG VERSION → ENV APP_VERSION 注入。"""

from __future__ import annotations

import os

__version__ = os.environ.get("APP_VERSION") or "0.11.0"
