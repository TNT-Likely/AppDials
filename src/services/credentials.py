"""凭据解析：env 覆盖 > DB 解密。

env 优先而不是 DB 优先，是为了让「临时换个 key 试一下」不需要动数据库，
也让容器化 / GitOps 部署可以完全不进界面。旧 .env 的变量名原样沿用
（ASC_ISSUER_ID / PLAY_GCS_BUCKET / …），现有部署一行不用改。
"""

from __future__ import annotations

import os
from pathlib import Path

from ..models import Connection
from ..security import decrypt_credentials

# 旧 .env 用"路径"配文件型凭据（ASC_P8_PATH），新体系里统一为"内容"（ASC_P8）。
# env 层做一次桥接：内容变量缺席时读路径变量指向的文件，旧部署无感。
_PATH_ALIASES = {
    "ASC_P8": "ASC_P8_PATH",
    "PLAY_SA_JSON": "PLAY_SA_JSON_PATH",
}


class LayeredCredentials:
    """实现 appdials_providers.ports.CredentialStore。"""

    def __init__(self, db_credentials: dict[str, str]):
        self._db = db_credentials

    def get(self, key: str) -> str | None:
        value = os.environ.get(key)
        if value:
            return value
        path_var = _PATH_ALIASES.get(key)
        if path_var:
            path_value = os.environ.get(path_var)
            if path_value:
                p = Path(path_value)
                if not p.is_absolute():
                    from .._paths import ROOT
                    p = ROOT / p
                if p.exists():
                    return p.read_text(encoding="utf-8")
        return self._db.get(key) or None


def credentials_for(conn: Connection) -> LayeredCredentials:
    return LayeredCredentials(decrypt_credentials(conn.credentials_enc))
