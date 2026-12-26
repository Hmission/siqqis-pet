# D-FORMAT:v1
"""
Auth / 多租户启动前校验（preflight）

生产环境硬约束（生产必过）：
- `JWT_SECRET` 必须存在且长度 ≥ 32 字节（HS256 推荐）
- `AUTH_LOCAL_EXEMPT` 生产环境默认关闭；显式 true 视为有意开启（v2 不再强制）
- `AUTH_LOOPBACK_EXEMPT` 回环豁免必须为 True（硬编码，不可关闭）
- `argon2-cffi` 必须可导入（新密码强制 argon2id）
- `PyJWT` 必须可导入（access_token 依赖）

软提醒（非生产也会打印）：
- `STORAGE_BACKEND`、`AUTH_BACKEND` 是否已设置
- `pyotp` 是否安装（启用 MFA 时必须）

用法：
    # 返回 0 表示通过；返回非零表示不通过
    python scripts/preflight_auth.py

    # 强制 prod 档位（不依赖 ENVIRONMENT env；硬失败 → exit 1）
    python scripts/preflight_auth.py --prod

    # dev 严格模式（硬失败也 raise，用于 CI dev 档位）
    python scripts/preflight_auth.py --strict

    # 作为启动模块调用
    from scripts.preflight_auth import run_preflight
    run_preflight(strict=True, force_prod=True)
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import List, Tuple

_FORCE_PROD: bool = False


def _is_prod() -> bool:
    if _FORCE_PROD:
        return True
    return (os.getenv("ENVIRONMENT") or "").strip().lower() in ("production", "prod")


def _bool_env(name: str) -> bool:
    return (os.getenv(name) or "").strip().lower() in ("1", "true", "yes", "on")


def _check_jwt_secret() -> Tuple[bool, str]:
    s = (os.getenv("JWT_SECRET") or os.getenv("SIQQIS_JWT_SECRET") or "").strip()
    if not s:
        return False, "JWT_SECRET 未设置（HS256 要求 ≥32B 随机串）"
    if len(s.encode("utf-8")) < 32:
        return False, f"JWT_SECRET 长度 {len(s.encode('utf-8'))}B < 32B（HS256 最小建议）"
    return True, f"JWT_SECRET 长度 OK ({len(s.encode('utf-8'))}B)"


def _check_local_exempt_off_in_prod() -> Tuple[bool, str]:
    """ADR-0221 v2: 私网豁免检查。生产默认关；显式 true 视为有意开启（不再硬阻断）。"""
    raw_val = os.getenv("AUTH_LOCAL_EXEMPT")
    is_explicit = raw_val is not None
    is_on = _bool_env("AUTH_LOCAL_EXEMPT") or (raw_val is None)  # 未设置 → 默认 true
    if not _is_prod():
        return True, f"非生产环境，AUTH_LOCAL_EXEMPT={'on' if is_on else 'off'}（不强校验）"
    # 生产环境
    if is_on and not is_explicit:
        return (
            False,
            "生产环境 AUTH_LOCAL_EXEMPT 未显式设置（默认 true）。"
            "请在 .env.production 中显式写 AUTH_LOCAL_EXEMPT=false",
        )
    if is_on and is_explicit:
        return True, "AUTH_LOCAL_EXEMPT=true（生产环境显式开启 · v2 尊重用户意图）"
    return True, "AUTH_LOCAL_EXEMPT=false（生产合规）"


def _check_loopback_exempt() -> Tuple[bool, str]:
    """ADR-0221 v2: 回环豁免必须为 True（硬编码，不可关闭）。"""
    # AUTH_LOOPBACK_EXEMPT 是代码硬编码 True，此处仅验证未被环境变量覆盖
    raw = os.getenv("AUTH_LOOPBACK_EXEMPT")
    if raw is not None and not _bool_env("AUTH_LOOPBACK_EXEMPT"):
        return (
            False,
            "AUTH_LOOPBACK_EXEMPT 被环境变量设为 false！回环豁免必须永开，请勿设置此变量",
        )
    return True, "AUTH_LOOPBACK_EXEMPT=True（回环豁免永开 · 不可关闭）"


def _check_argon2() -> Tuple[bool, str]:
    try:
        import argon2  # noqa: F401

        return True, "argon2-cffi 已安装"
    except ImportError:
        return False, "argon2-cffi 未安装；新用户会回退 sha256（不满足多租户安全基线）"


def _check_pyjwt() -> Tuple[bool, str]:
    try:
        import jwt  # noqa: F401

        return True, "PyJWT 已安装"
    except ImportError:
        return False, "PyJWT 未安装；/api/auth/refresh 与 JWT access_token 将不可用"


def _check_pyotp_soft() -> Tuple[bool, str]:
    try:
        import pyotp  # noqa: F401

        return True, "pyotp 已安装（MFA 可用）"
    except ImportError:
        return True, "pyotp 未安装；/api/auth/mfa/* 将返回 501（非致命）"


def _check_backends_soft() -> Tuple[bool, str]:
    sb = os.getenv("STORAGE_BACKEND") or "(unset)"
    ab = os.getenv("AUTH_BACKEND") or "(unset)"
    return True, f"STORAGE_BACKEND={sb} | AUTH_BACKEND={ab}"


def _check_mfa_key() -> Tuple[bool, str]:
    """生产硬约束：AUTH_MFA_KEY 必须存在且能初始化 Fernet。"""
    try:
        from cryptography.fernet import Fernet  # noqa: F401
    except ImportError:
        return False, "cryptography 未安装；MFA 秘钥无法信封加密（pip install cryptography）"
    key = (os.getenv("AUTH_MFA_KEY") or "").strip()
    passphrase = (os.getenv("AUTH_MFA_KEY_PASSPHRASE") or "").strip()
    if not key and not passphrase:
        if _is_prod():
            return False, "AUTH_MFA_KEY / AUTH_MFA_KEY_PASSPHRASE 均未设置；生产必须显式指定"
        return True, "AUTH_MFA_KEY 未设置（开发环境回退由 JWT_SECRET 派生，生产必须显式指定）"
    if key:
        try:
            Fernet(key.encode("ascii"))
            return True, f"AUTH_MFA_KEY OK（{len(key)}B base64url）"
        except Exception as e:
            return (
                False,
                f"AUTH_MFA_KEY 不是合法 Fernet key: {e}（生成: python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'）",
            )
    return True, f"AUTH_MFA_KEY_PASSPHRASE OK（PBKDF2 派生，{len(passphrase)}B）"


def _check_rls_mode_soft() -> Tuple[bool, str]:
    raw = (os.getenv("SIQQIS_RLS_MODE") or "").strip().lower()
    if raw in ("shadow", "enforce", "disabled"):
        return True, f"SIQQIS_RLS_MODE={raw}"
    return True, "SIQQIS_RLS_MODE 未显式设置，默认 shadow（上线后稳定 7 天切 enforce）"


CHECKS_HARD = (
    ("JWT_SECRET", _check_jwt_secret),
    ("AUTH_LOOPBACK_EXEMPT", _check_loopback_exempt),
    ("AUTH_LOCAL_EXEMPT", _check_local_exempt_off_in_prod),
    ("argon2-cffi", _check_argon2),
    ("PyJWT", _check_pyjwt),
    ("AUTH_MFA_KEY", _check_mfa_key),
)

CHECKS_SOFT = (
    ("pyotp", _check_pyotp_soft),
    ("backends", _check_backends_soft),
    ("rls_mode", _check_rls_mode_soft),
)


def run_preflight(*, strict: bool = False, force_prod: bool = False) -> bool:
    """
    执行 preflight。
    strict=True 且存在硬校验失败时抛 RuntimeError。
    strict=False 仅打印警告并返回 False。
    force_prod=True 强制把所有校验按 prod 档位跑（等效 ENVIRONMENT=production）。
    """
    global _FORCE_PROD
    if force_prod:
        _FORCE_PROD = True
    prod = _is_prod()
    failures: List[str] = []
    print("  [preflight:auth] 开始校验（prod=%s）..." % prod)

    for name, fn in CHECKS_HARD:
        ok, msg = fn()
        tag = "OK " if ok else "FAIL"
        print(f"    [{tag}] {name}: {msg}")
        if not ok:
            failures.append(f"{name}: {msg}")

    for name, fn in CHECKS_SOFT:
        ok, msg = fn()
        tag = "OK " if ok else "WARN"
        print(f"    [{tag}] {name}: {msg}")

    if failures:
        header = "Auth preflight 未通过" + ("（生产）" if prod else "（开发/测试）")
        detail = "\n  - " + "\n  - ".join(failures)
        full = f"{header}:{detail}"
        # 硬失败：生产或 strict 显式开启
        if prod or strict:
            raise RuntimeError(full)
        print("  [preflight:auth] 警告：%s" % full)
        return False

    print("  [preflight:auth] 通过")
    return True


def _parse_args(argv: List[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="preflight_auth",
        description="Auth / 多租户启动前校验（班 E · NBA-2 支持 --prod 硬门）",
    )
    p.add_argument(
        "--strict",
        action="store_true",
        help="硬失败抛 RuntimeError（dev 档位常用，退出码 1）",
    )
    p.add_argument(
        "--prod",
        action="store_true",
        help="强制 prod 档位（不依赖 ENVIRONMENT env；隐含 --strict，退出码 1）",
    )
    return p.parse_args(argv)


if __name__ == "__main__":
    args = _parse_args(sys.argv[1:])
    force_prod = bool(args.prod)
    strict = bool(args.strict or args.prod)
    try:
        ok = run_preflight(strict=strict, force_prod=force_prod)
        sys.exit(0 if ok else (1 if force_prod else 2))
    except RuntimeError as e:
        print(f"  [preflight:auth] 致命: {e}")
        sys.exit(1)
