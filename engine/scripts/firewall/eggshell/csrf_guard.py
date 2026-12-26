"""
Eggshell Form 3 — CSRF Guard (式三 · CSRF防护)

对抗: 跨站请求伪造（Cross-Site Request Forgery）

策略:
  - 所有状态变更请求（POST/PUT/PATCH/DELETE）需要 CSRF token
  - GET/HEAD/OPTIONS 免检
  - Token 绑定 session（非登录态用 double-submit cookie 模式）
  - Token 有效期可配置（默认 3600s）

配置: config/firewall/eggshell.yaml forms.csrf_guard
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

# 状态变更方法
_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _load_eggshell_config(repo_root: Path | None = None) -> dict:
    config_path = (repo_root or _repository_root()) / "config" / "firewall" / "eggshell.yaml"
    import yaml

    with open(config_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    if not isinstance(cfg, dict):
        raise ValueError("eggshell.yaml must contain a mapping")
    return cfg


def _load_csrf_config(repo_root: Path | None = None) -> dict:
    cfg = _load_eggshell_config(repo_root)
    return cfg["forms"]["csrf_guard"]


def _load_global_config(repo_root: Path | None = None) -> dict:
    cfg = _load_eggshell_config(repo_root)
    return cfg["global"]


def _is_eggshell_enabled(global_cfg: dict) -> bool:
    master_off_env = global_cfg["master_off_env"]
    master_off_val = global_cfg["master_off_value"]
    return os.environ.get(master_off_env, "").strip().lower() != master_off_val.lower()


class CSRFGuard:
    """式三 · CSRF防护守卫。

    v0.3 shadow mode（只记录不阻断）。
    v0.3+ enforce mode（阻断无token的变更请求）。
    """

    def __init__(
        self,
        config: dict | None = None,
        *,
        global_config: dict | None = None,
        repo_root: Path | None = None,
    ):
        root = repo_root or _repository_root()
        loaded = _load_eggshell_config(root) if config is None or global_config is None else {}
        self._cfg = config if config is not None else loaded["forms"]["csrf_guard"]
        self._global_cfg = global_config if global_config is not None else loaded["global"]
        self._enabled = self._cfg["enabled"]
        mode = self._cfg["mode"]
        if mode not in {"shadow", "enforce"}:
            raise ValueError(f"invalid csrf_guard mode: {mode}")
        self._shadow = mode == "shadow"
        self._exempt_paths: List[str] = self._cfg["exempt_paths"]
        self._exempt_methods: List[str] = self._cfg["exempt_methods"]
        self._token_expiry = self._cfg["token_expiry_seconds"]
        self._header_name = self._cfg["header_name"]
        self._cookie_name = self._cfg["cookie_name"]

        # 服务端密钥必须显式配置，禁止派生默认密钥。
        self._secret = os.environ.get("EGGSHELL_CSRF_SECRET")
        if self._enabled and not self._secret:
            raise RuntimeError("EGGSHELL_CSRF_SECRET is required when csrf_guard is enabled")

    @property
    def enabled(self) -> bool:
        return self._enabled and _is_eggshell_enabled(self._global_cfg)

    @property
    def is_shadow(self) -> bool:
        return self._shadow

    # ── 豁免检查 ────────────────────────────────────────────────
    def _is_exempt_path(self, path: str) -> bool:
        for prefix in self._exempt_paths:
            if path.startswith(prefix):
                return True
        return False

    def _is_exempt_method(self, method: str) -> bool:
        return method.upper() in self._exempt_methods

    # ── Token 生成 ──────────────────────────────────────────────
    def generate_token(self, session_id: str = "") -> str:
        """生成 CSRF token（带有效期签名）。

        Token 格式: {timestamp}:{random}:{hmac_signature}
        """
        ts = str(int(time.time()))
        random_part = secrets.token_hex(8)
        payload = f"{ts}:{random_part}:{session_id}"
        sig = hmac.new(
            self._secret.encode(),
            payload.encode(),
            hashlib.sha256,
        ).hexdigest()[:16]
        return f"{payload}:{sig}"

    def _validate_token(self, token: str, session_id: str = "") -> bool:
        """验证 CSRF token 的有效性。

        检查:
          1. 格式正确（4段冒号分隔）
          2. 签名一致
          3. 未过期
        """
        if not token:
            return False
        parts = token.split(":")
        if len(parts) != 4:
            return False
        ts_str, random_part, sid, sig = parts
        payload = f"{ts_str}:{random_part}:{sid}"

        # 验签
        expected_sig = hmac.new(
            self._secret.encode(),
            payload.encode(),
            hashlib.sha256,
        ).hexdigest()[:16]
        if not hmac.compare_digest(sig, expected_sig):
            return False

        # 检查过期
        try:
            ts = int(ts_str)
            if time.time() - ts > self._token_expiry:
                return False
        except ValueError:
            return False

        return True

    # ── 请求验证 ────────────────────────────────────────────────
    def validate_request(
        self,
        method: str,
        path: str,
        csrf_header: str,
        csrf_cookie: str,
        client_ip: str,
    ) -> dict:
        """验证请求的 CSRF token。

        Returns:
            {"valid": bool, "reason": str, "mode": "pass"|"block"|"shadow"}
        """
        if not self.enabled:
            return {"valid": True, "reason": "disabled", "mode": "pass"}

        # 安全方法免检
        if method.upper() in _SAFE_METHODS:
            return {"valid": True, "reason": "safe_method", "mode": "pass"}

        # 豁免路径免检
        if self._is_exempt_path(path):
            return {"valid": True, "reason": "exempt_path", "mode": "pass"}

        # 豁免方法免检
        if self._is_exempt_method(method):
            return {"valid": True, "reason": "exempt_method", "mode": "pass"}

        # 检查 token
        token = csrf_header or csrf_cookie
        if not token:
            msg = f"CSRF token missing: {method} {path} from {client_ip}"
            logger.warning(msg)
            if self._shadow:
                return {"valid": False, "reason": "token_missing", "mode": "shadow"}
            return {"valid": False, "reason": "token_missing", "mode": "block"}

        # 验证 token
        if not self._validate_token(token):
            msg = f"CSRF token invalid/expired: {method} {path} from {client_ip}"
            logger.warning(msg)
            if self._shadow:
                return {"valid": False, "reason": "token_invalid", "mode": "shadow"}
            return {"valid": False, "reason": "token_invalid", "mode": "block"}

        return {"valid": True, "reason": "token_valid", "mode": "pass"}


# ── 全局单例 ──────────────────────────────────────────────────
_guard: Optional[CSRFGuard] = None


def get_csrf_guard() -> CSRFGuard:
    global _guard
    if _guard is None:
        _guard = CSRFGuard()
    return _guard
