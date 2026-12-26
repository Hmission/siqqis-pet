"""学情记录字段级加密（CR-MEIYU-09 · M4）。

设计：
- 以**主密钥** `MEIYU_RECORDS_MASTER_KEY`（env，≥32 字节，base64 或明文均可）为根。
- 每用户**派生盐** = HKDF(master_key, salt=sha256("meiyu_user:"+user_id))；派生出的 **user_key** 用于 AES-GCM。
- 每条密文结构：`v1.<base64(nonce_12)>.<base64(ct+tag)>`，便于在 JSON 中直接存字符串。
- 本模块对**字符串**字段做加解密；二进制资产仍通过文件系统（不在此加密）。

Wave 3 CR-MEIYU-10 可把主密钥换成 KMS；接口不变。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import secrets
from typing import Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from utils.secret_resolver import resolve_secret_value

logger = logging.getLogger(__name__)

_VERSION = "v1"
_NONCE_LEN = 12
_KEY_LEN = 32


class RecordsCryptoError(RuntimeError):
    """主密钥缺失 / 解密失败。"""


def _load_master_key() -> bytes:
    """从环境读主密钥；开发/测试可由 SIQQIS_DEV_SECRET_SEED 派生。"""
    raw = resolve_secret_value(
        "MEIYU_RECORDS_MASTER_KEY",
        purpose="Meiyu records encryption master key",
        allow_dev_fallback=True,
    )
    try:
        # 允许 base64
        decoded = base64.b64decode(raw, validate=True)
        if len(decoded) >= _KEY_LEN:
            return decoded[:_KEY_LEN]
    except Exception:
        pass
    # 明文字符串 → sha256 派生
    return hashlib.sha256(raw.encode("utf-8")).digest()


def _hkdf_extract(salt: bytes, ikm: bytes) -> bytes:
    return hmac.new(salt, ikm, hashlib.sha256).digest()


def _hkdf_expand(prk: bytes, info: bytes, length: int = _KEY_LEN) -> bytes:
    out = b""
    prev = b""
    i = 1
    while len(out) < length:
        prev = hmac.new(prk, prev + info + bytes([i]), hashlib.sha256).digest()
        out += prev
        i += 1
    return out[:length]


def derive_user_key(user_id: str, master_key: Optional[bytes] = None) -> bytes:
    """HKDF-SHA256(master_key, salt=sha256("meiyu_user:"+user_id)) → 32B。"""
    mk = master_key if master_key is not None else _load_master_key()
    salt = hashlib.sha256(f"meiyu_user:{user_id}".encode("utf-8")).digest()
    prk = _hkdf_extract(salt, mk)
    return _hkdf_expand(prk, info=b"meiyu/records/v1", length=_KEY_LEN)


def encrypt_text(plain: str, user_id: str) -> str:
    if not plain:
        return plain
    key = derive_user_key(user_id)
    aes = AESGCM(key)
    nonce = secrets.token_bytes(_NONCE_LEN)
    ct = aes.encrypt(nonce, plain.encode("utf-8"), associated_data=user_id.encode("utf-8"))
    return f"{_VERSION}.{base64.urlsafe_b64encode(nonce).decode('ascii').rstrip('=')}.{base64.urlsafe_b64encode(ct).decode('ascii').rstrip('=')}"


def _b64d(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def decrypt_text(cipher: str, user_id: str) -> str:
    if not isinstance(cipher, str) or not cipher:
        return cipher
    if not cipher.startswith(_VERSION + "."):
        # 未加密的历史记录兜底：直接返回原值
        return cipher
    try:
        _, nonce_b64, ct_b64 = cipher.split(".", 2)
    except ValueError:
        return cipher
    try:
        key = derive_user_key(user_id)
        aes = AESGCM(key)
        pt = aes.decrypt(_b64d(nonce_b64), _b64d(ct_b64), associated_data=user_id.encode("utf-8"))
        return pt.decode("utf-8")
    except Exception as exc:
        raise RecordsCryptoError(f"decrypt failed: {exc}") from exc


def is_ciphertext(s: str) -> bool:
    return isinstance(s, str) and s.startswith(_VERSION + ".") and s.count(".") >= 2


def install_records_store_hooks() -> None:
    """一键将加密钩子接到 services.meiyu_records_store。"""
    from services.meiyu_records_store import set_crypto_hooks

    set_crypto_hooks(encrypt_text, decrypt_text)
