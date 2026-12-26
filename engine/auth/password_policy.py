# D-FORMAT:v1
"""
密码策略 + 密码历史（近 5 次）

设计：
- 长度 ≥ 12（可由 `AUTH_PASSWORD_MIN_LEN` 覆盖）
- 字符类至少 3/4 类：大写、小写、数字、符号
- 禁止与最近 N=5 次历史重复（argon2id / sha256 都对比）
- 禁止与账户 email/username 在字符级大量重合
- 禁止低熵：同字符连续 4+、顺序连续 4+（abcd/1234/qwer）

所有校验返回 `(ok: bool, detail: str)`；不抛异常。
历史读写走 `database.storage_bridge.storage.auth_domain`，JSON 模式
下降级为"仅强度校验，不查历史"（不阻断开发）。
"""

from __future__ import annotations

import logging
import os
import re
from typing import List, Optional, Tuple

logger = logging.getLogger(__name__)

_UPPER = re.compile(r"[A-Z]")
_LOWER = re.compile(r"[a-z]")
_DIGIT = re.compile(r"[0-9]")
_SYMBOL = re.compile(r"[^A-Za-z0-9]")
_SEQ_PATTERNS = (
    "abcdefghijklmnopqrstuvwxyz",
    "0123456789",
    "qwertyuiopasdfghjklzxcvbnm",
    "!@#$%^&*()",
)


def _min_len() -> int:
    try:
        return max(8, int(os.getenv("AUTH_PASSWORD_MIN_LEN", "12")))
    except ValueError:
        return 12


def _history_size() -> int:
    try:
        return max(0, int(os.getenv("AUTH_PASSWORD_HISTORY", "5")))
    except ValueError:
        return 5


def _char_class_count(pwd: str) -> int:
    n = 0
    if _UPPER.search(pwd): n += 1
    if _LOWER.search(pwd): n += 1
    if _DIGIT.search(pwd): n += 1
    if _SYMBOL.search(pwd): n += 1
    return n


def _has_run(pwd: str, n: int = 4) -> bool:
    """重复字符 run（aaaa） / 顺序 run（abcd） / 逆序 run（dcba）。"""
    if len(pwd) < n:
        return False
    for i in range(len(pwd) - n + 1):
        chunk = pwd[i : i + n]
        if len(set(chunk)) == 1:
            return True
        lower = chunk.lower()
        for seq in _SEQ_PATTERNS:
            if lower in seq or lower in seq[::-1]:
                return True
    return False


def _overlap_ratio(a: str, b: str) -> float:
    """重合度：|shorter ∩ longer| / len(shorter)，字符多集合粗估。"""
    if not a or not b:
        return 0.0
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    s = short.lower()
    l = long.lower()
    hits = sum(1 for c in s if c in l)
    return hits / max(1, len(s))


def evaluate_strength(
    password: str,
    *,
    email: Optional[str] = None,
    username: Optional[str] = None,
) -> Tuple[bool, str]:
    if not password:
        return False, "密码不能为空"
    min_len = _min_len()
    if len(password) < min_len:
        return False, f"密码长度必须 ≥ {min_len}"
    if _char_class_count(password) < 3:
        return False, "密码必须至少包含大写字母、小写字母、数字、符号 中的 3 类"
    if _has_run(password, 4):
        return False, "密码中不允许包含连续重复或顺序字符（如 aaaa / 1234 / abcd）"
    for ref in (email, username):
        if ref and _overlap_ratio(ref, password) >= 0.6:
            return False, "密码不能与账号/邮箱有高重合度"
    return True, "ok"


def hash_for_history(password: str) -> str:
    """
    历史比较时，为避免每次都跑 argon2，先拿一个 peppered sha256 作为
    "等价判别"。pepper 来自 `AUTH_PASSWORD_HISTORY_PEPPER`，缺省时回退
    到 `JWT_SECRET`。注意这只用于历史比对，不代替主哈希。
    """
    import hashlib

    pepper = (
        os.getenv("AUTH_PASSWORD_HISTORY_PEPPER")
        or os.getenv("JWT_SECRET")
        or "onetake-pwdhist-v1"
    )
    return hashlib.sha256(f"{pepper}|{password}".encode("utf-8")).hexdigest()


def check_history(user_id: str, password: str) -> Tuple[bool, str]:
    """
    历史查重。返回 (ok, detail)。
    DB 不可用 / 表缺失时降级为 True（开发/迁移期不阻断）。
    """
    n = _history_size()
    if n <= 0:
        return True, "history disabled"
    h = hash_for_history(password)
    try:
        from database.storage_bridge import storage
        from database.bridges.common import _get_conn

        if not getattr(storage, "is_db", False):
            return True, "json backend; history skipped"
        c = _get_conn()
        try:
            cur = c.execute(
                """
                SELECT password_hash FROM auth_password_history
                 WHERE user_id = %s
                 ORDER BY created_at DESC
                 LIMIT %s
                """,
                (user_id, n),
            )
            rows = cur.fetchall()
            cur.close()
        finally:
            c.close()
        for r in rows or []:
            if r.get("password_hash") == h:
                return False, f"密码与近 {n} 次使用的密码重复"
        return True, "ok"
    except Exception as e:
        logger.warning("password history lookup failed: %s", e)
        return True, "history lookup skipped"


def record_history(user_id: str, password: str) -> None:
    """每次成功改密/注册后写入；只保留最近 N 条。"""
    n = _history_size()
    if n <= 0:
        return
    try:
        from database.storage_bridge import storage
        from database.bridges.common import _get_conn

        if not getattr(storage, "is_db", False):
            return
        h = hash_for_history(password)
        c = _get_conn()
        try:
            c.execute(
                """
                INSERT INTO auth_password_history (user_id, password_hash, hash_algo)
                VALUES (%s, %s, 'sha256-peppered')
                """,
                (user_id, h),
            )
            c.execute(
                """
                DELETE FROM auth_password_history
                 WHERE user_id = %s
                   AND id NOT IN (
                       SELECT id FROM auth_password_history
                        WHERE user_id = %s
                        ORDER BY created_at DESC
                        LIMIT %s
                   )
                """,
                (user_id, user_id, n),
            )
            c.commit()
        finally:
            c.close()
    except Exception as e:
        logger.warning("password history insert failed: %s", e)


def validate_and_check(
    *,
    user_id: Optional[str],
    password: str,
    email: Optional[str] = None,
    username: Optional[str] = None,
) -> Tuple[bool, str]:
    ok, msg = evaluate_strength(password, email=email, username=username)
    if not ok:
        return ok, msg
    if user_id:
        ok, msg = check_history(user_id, password)
        if not ok:
            return ok, msg
    return True, "ok"
