"""ES256（苹果）/ RS256（Google）JWT 签名——走系统 openssl，免掉 PyJWT + cryptography。

密钥以**内容**传入（不是路径）：凭据现在从加密存储来，落临时文件只为喂 openssl，
用完即删。由旧 metrics/core.py 与 metrics/play.py 迁入。
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path

from ._http import b64u


def _der_len(buf: bytes, i: int) -> tuple[int, int]:
    n = buf[i]
    i += 1
    if n < 0x80:
        return n, i
    k = n & 0x7F
    return int.from_bytes(buf[i : i + k], "big"), i + k


def _der_to_rs(der: bytes) -> bytes:
    """把 openssl 输出的 DER ECDSA-Sig-Value 转成 JWS 要的 r||s（各 32 字节）。"""
    if der[0] != 0x30:
        raise ValueError("签名不是 DER SEQUENCE")
    _, i = _der_len(der, 1)
    if der[i] != 0x02:
        raise ValueError("DER 里没找到 r")
    r_len, i = _der_len(der, i + 1)
    r = der[i : i + r_len]
    i += r_len
    if der[i] != 0x02:
        raise ValueError("DER 里没找到 s")
    s_len, i = _der_len(der, i + 1)
    s = der[i : i + s_len]
    # DER 的 INTEGER 会为最高位为 1 的值加一个 0x00 前缀，去掉后左侧补零到 32
    return r.lstrip(b"\x00").rjust(32, b"\x00") + s.lstrip(b"\x00").rjust(32, b"\x00")


def _openssl_sign(key_pem: str, signing_input: bytes) -> bytes:
    """openssl 需要密钥落在文件上，用完即删；权限 600 防同机窥视。"""
    with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False) as fh:
        fh.write(key_pem)
        key_path = fh.name
    Path(key_path).chmod(0o600)
    try:
        proc = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", key_path],
            input=signing_input,
            capture_output=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"openssl 签名失败: {proc.stderr.decode('utf-8', 'replace')[:300]}")
        return proc.stdout
    finally:
        Path(key_path).unlink(missing_ok=True)


def es256_jwt(issuer: str, key_id: str, p8_pem: str, *, audience: str, ttl_seconds: int = 1200) -> str:
    """App Store Connect 的 ES256 JWT。苹果规定有效期最长 20 分钟。"""
    now = int(time.time())
    header = {"alg": "ES256", "kid": key_id, "typ": "JWT"}
    payload = {"iss": issuer, "iat": now, "exp": now + ttl_seconds, "aud": audience}
    signing_input = (
        f"{b64u(json.dumps(header, separators=(',', ':')).encode())}."
        f"{b64u(json.dumps(payload, separators=(',', ':')).encode())}"
    ).encode()
    der = _openssl_sign(p8_pem, signing_input)
    return f"{signing_input.decode()}.{b64u(_der_to_rs(der))}"


def rs256_assertion(client_email: str, private_key_pem: str, *, scope: str) -> str:
    """Google service account 的 RS256 JWT assertion（换 access token 用）。"""
    now = int(time.time())
    header = {"alg": "RS256", "typ": "JWT"}
    claims = {
        "iss": client_email,
        "scope": scope,
        "aud": "https://oauth2.googleapis.com/token",
        "iat": now,
        "exp": now + 3600,
    }
    signing_input = (
        f"{b64u(json.dumps(header, separators=(',', ':')).encode())}."
        f"{b64u(json.dumps(claims, separators=(',', ':')).encode())}"
    ).encode()
    sig = _openssl_sign(private_key_pem, signing_input)
    return f"{signing_input.decode()}.{b64u(sig)}"
