"""
Eggshell Form 2 — Security Headers Injector (式二 · 安全头注入)

对抗: Clickjacking、MIME嗅探、XSS反射、中间人攻击、信息泄露
策略: enforce mode（安全头无风险·直接注入）

注入头:
  - Content-Security-Policy
  - X-Frame-Options
  - X-Content-Type-Options
  - Strict-Transport-Security
  - Referrer-Policy
  - Permissions-Policy

配置: config/firewall/eggshell.yaml forms.security_headers
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)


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


def _load_headers_config(repo_root: Path | None = None) -> dict:
    cfg = _load_eggshell_config(repo_root)
    return cfg["forms"]["security_headers"]


def _load_global_config(repo_root: Path | None = None) -> dict:
    cfg = _load_eggshell_config(repo_root)
    return cfg["global"]


def _is_eggshell_enabled(global_cfg: dict) -> bool:
    master_off_env = global_cfg["master_off_env"]
    master_off_val = global_cfg["master_off_value"]
    return os.environ.get(master_off_env, "").strip().lower() != master_off_val.lower()


class SecurityHeadersInjector:
    """式二 · 安全头注入器。

    对每个 HTTP 响应注入一组安全头。
    enforce mode（直接注入，无 shadow）。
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
        self._cfg = config if config is not None else loaded["forms"]["security_headers"]
        self._global_cfg = global_config if global_config is not None else loaded["global"]
        self._enabled = self._cfg["enabled"]
        if self._cfg["mode"] != "enforce":
            raise ValueError("security_headers mode must be enforce")
        self._exempt_paths: List[str] = self._cfg["exempt_paths"]

        # 安全头配置
        self._csp = self._cfg["csp"]
        self._x_frame_options = self._cfg["x_frame_options"]
        self._x_content_type_options = self._cfg["x_content_type_options"]
        self._hsts_max_age = self._cfg["hsts_max_age"]
        self._referrer_policy = self._cfg["referrer_policy"]
        self._permissions_policy = self._cfg["permissions_policy"]

    @property
    def enabled(self) -> bool:
        return self._enabled and _is_eggshell_enabled(self._global_cfg)

    def _is_exempt(self, path: str) -> bool:
        for prefix in self._exempt_paths:
            if path.startswith(prefix):
                return True
        return False

    def inject_headers(self, path: str) -> dict:
        """返回应注入的安全头字典。

        对豁免路径返回空字典。
        """
        if not self.enabled:
            return {}

        if self._is_exempt(path):
            return {}

        headers = {}

        headers["Content-Security-Policy"] = self._csp
        headers["X-Frame-Options"] = self._x_frame_options
        headers["X-Content-Type-Options"] = self._x_content_type_options
        headers["Referrer-Policy"] = self._referrer_policy
        headers["Permissions-Policy"] = self._permissions_policy

        # HSTS 仅在 HTTPS 响应中注入（避免在 localhost/dev 引发问题）
        # 实际判断在 middleware 层做
        headers["Strict-Transport-Security"] = f"max-age={self._hsts_max_age}; includeSubDomains"

        return headers


# ── 全局单例 ──────────────────────────────────────────────────
_injector: Optional[SecurityHeadersInjector] = None


def get_security_headers_injector() -> SecurityHeadersInjector:
    global _injector
    if _injector is None:
        _injector = SecurityHeadersInjector()
    return _injector
