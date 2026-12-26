"""密码哈希 / JWT / 凭据加解密。

三样东西都从同一把主密钥派生（HKDF 风格的域分隔），主密钥在 data/.master_key：
换机器只要带上 data/ 这个卷，登录态和凭据都还能用。

密码用 PBKDF2-SHA256（stdlib，60 万次迭代 + 随机盐）——不是裸 sha256；
凭据用 Fernet（AES128-CBC + HMAC，cryptography 库），字段级明文绝不落库。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone

import jwt as pyjwt
from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings

PBKDF2_ITERATIONS = 600_000
# 前端回传这个哨兵值表示「该字段不改」——脱敏回显后用户没动过的 secret 字段就是它
SECRET_SENTINEL = "******"


# ── 主密钥 ──────────────────────────────────────────────────────────────


def load_master_key() -> bytes:
    """读主密钥。bootstrap.ensure_master_key() 保证它已存在。"""
    settings = get_settings()
    if settings.secret_key:
        return bytes.fromhex(settings.secret_key)
    return bytes.fromhex(settings.master_key_path.read_text().strip())


def _derive(purpose: bytes) -> bytes:
    # Persisted credentials, sessions and signed report links use this original domain.
    return hashlib.sha256(load_master_key() + b"|beemetrics|" + purpose).digest()


# ── 密码 ────────────────────────────────────────────────────────────────


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _algo, iters, salt_hex, digest_hex = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(),
                                     bytes.fromhex(salt_hex), int(iters))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, AttributeError):
        return False


# ── JWT session ────────────────────────────────────────────────────────


def issue_token() -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    return pyjwt.encode(
        {"sub": "admin", "iat": now, "exp": now + timedelta(days=settings.session_days)},
        _derive(b"jwt"),
        algorithm="HS256",
    )


def verify_token(token: str) -> bool:
    try:
        payload = pyjwt.decode(token, _derive(b"jwt"), algorithms=["HS256"])
        return payload.get("sub") == "admin"
    except pyjwt.InvalidTokenError:
        return False


# ── 凭据加解密 ──────────────────────────────────────────────────────────


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(_derive(b"credentials")))


def encrypt_credentials(creds: dict[str, str]) -> str:
    return _fernet().encrypt(json.dumps(creds, ensure_ascii=False).encode()).decode()


def decrypt_credentials(blob: str | None) -> dict[str, str]:
    """解不开返回空 dict 而不是抛——主密钥丢了的实例还得能起来让用户重新录入。"""
    if not blob:
        return {}
    try:
        return json.loads(_fernet().decrypt(blob.encode()))
    except (InvalidToken, ValueError):
        return {}


# ── 报告分享 token ──────────────────────────────────────────────────────


def report_token(app_key: str, cadence: str, period: str) -> str:
    """签名一个只解锁「这一期报告」的链接 token——订阅消息里的链接要在手机上
    免登录打开，但绝不能因此把整个系统敞开。token 绑定到 (app, 周期)，
    换周期就换 token；不设过期（同 Grafana 快照链接的取舍，自托管场景可接受）。"""
    return hmac.new(_derive(b"report-link"),
                    f"{app_key}|{cadence}|{period}".encode(),
                    hashlib.sha256).hexdigest()[:32]


def verify_report_token(token: str, app_key: str, cadence: str, period: str) -> bool:
    return hmac.compare_digest(token or "", report_token(app_key, cadence, period))


def mask_credentials(creds: dict[str, str], secret_keys: set[str]) -> dict[str, str]:
    """回显脱敏：secret/file 字段一律替换成哨兵值，明文永不出服务器。"""
    return {k: (SECRET_SENTINEL if k in secret_keys and v else v)
            for k, v in creds.items()}


def merge_credential_update(old: dict[str, str], incoming: dict[str, str]) -> dict[str, str]:
    """写入合并：收到哨兵值表示该字段保持不变。"""
    merged = dict(old)
    for k, v in incoming.items():
        if v == SECRET_SENTINEL:
            continue
        if v == "" and k in merged:
            merged.pop(k)      # 显式清空
            continue
        if v != "":
            merged[k] = v
    return merged
