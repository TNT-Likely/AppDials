"""凭据加密往返、脱敏、哨兵合并、密码哈希。"""

from __future__ import annotations


def test_credentials_roundtrip_and_no_plaintext():
    from src.security import decrypt_credentials, encrypt_credentials

    creds = {"ASC_P8": "-----BEGIN PRIVATE KEY-----\nsecret\n-----END PRIVATE KEY-----",
             "ASC_ISSUER_ID": "abc-123"}
    blob = encrypt_credentials(creds)
    assert "PRIVATE KEY" not in blob and "abc-123" not in blob, "密文里不能出现明文"
    assert decrypt_credentials(blob) == creds


def test_decrypt_garbage_returns_empty():
    """主密钥丢了的实例要能起来让用户重录凭据，而不是抛异常。"""
    from src.security import decrypt_credentials

    assert decrypt_credentials("not-a-fernet-token") == {}
    assert decrypt_credentials(None) == {}


def test_mask_and_sentinel_merge():
    from src.security import (
        SECRET_SENTINEL,
        mask_credentials,
        merge_credential_update,
    )

    creds = {"TOKEN": "real-value", "PLAIN": "visible"}
    masked = mask_credentials(creds, {"TOKEN"})
    assert masked == {"TOKEN": SECRET_SENTINEL, "PLAIN": "visible"}

    # 前端把脱敏表单原样提交（没改 TOKEN，改了 PLAIN）→ TOKEN 保持原值
    merged = merge_credential_update(creds, {"TOKEN": SECRET_SENTINEL, "PLAIN": "new"})
    assert merged == {"TOKEN": "real-value", "PLAIN": "new"}

    # 显式清空
    merged = merge_credential_update(creds, {"TOKEN": ""})
    assert "TOKEN" not in merged


def test_password_hash_is_salted_pbkdf2():
    from src.security import hash_password, verify_password

    h1, h2 = hash_password("hunter22"), hash_password("hunter22")
    assert h1 != h2, "同密码两次哈希必须不同（有盐）"
    assert h1.startswith("pbkdf2$")
    assert verify_password("hunter22", h1)
    assert not verify_password("wrong", h1)
    assert not verify_password("hunter22", "garbage")
