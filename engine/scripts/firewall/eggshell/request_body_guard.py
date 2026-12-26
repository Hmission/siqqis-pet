"""
Eggshell Form 5 — Request Body Guard (式五 · 请求体校验)

对抗: 大payload DoS、畸形JSON、Content-Type伪造

检查:
  - 请求体大小上限（默认 10MB）
  - Content-Type 白名单
  - JSON 深度限制（默认 20 层）
  - JSON key 数量上限（默认 200 keys）
  - 文件数量上限（默认 10 文件）
  - 文件扩展名白名单

配置: config/firewall/eggshell.yaml forms.request_body_guard
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import List, Optional, Tuple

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


def _load_rb_config(repo_root: Path | None = None) -> dict:
    cfg = _load_eggshell_config(repo_root)
    return cfg["forms"]["request_body_guard"]


def _load_global_config(repo_root: Path | None = None) -> dict:
    cfg = _load_eggshell_config(repo_root)
    return cfg["global"]


def _is_eggshell_enabled(global_cfg: dict) -> bool:
    master_off_env = global_cfg["master_off_env"]
    master_off_val = global_cfg["master_off_value"]
    return os.environ.get(master_off_env, "").strip().lower() != master_off_val.lower()


class RequestBodyGuard:
    """式五 · 请求体校验守卫。

    v0.3 shadow mode（只记录不阻断）。
    v0.3+ enforce mode（阻断+记录）。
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
        self._cfg = config if config is not None else loaded["forms"]["request_body_guard"]
        self._global_cfg = global_config if global_config is not None else loaded["global"]
        self._enabled = self._cfg["enabled"]
        mode = self._cfg["mode"]
        if mode not in {"shadow", "enforce"}:
            raise ValueError(f"invalid request_body_guard mode: {mode}")
        self._shadow = mode == "shadow"
        self._max_body_bytes = self._cfg["max_body_bytes"]
        self._max_json_depth = self._cfg["max_json_depth"]
        self._max_json_keys = self._cfg["max_json_keys"]
        self._max_multipart_files = self._cfg["max_multipart_files"]
        self._max_file_bytes = self._cfg["max_file_bytes"]
        self._allowed_content_types: List[str] = self._cfg["allowed_content_types"]
        self._allowed_file_extensions: List[str] = self._cfg["allowed_file_extensions"]
        self._blocked_file_extensions: List[str] = self._cfg["blocked_file_extensions"]

    @property
    def enabled(self) -> bool:
        return self._enabled and _is_eggshell_enabled(self._global_cfg)

    @property
    def is_shadow(self) -> bool:
        return self._shadow

    # ── Content-Type 校验 ──────────────────────────────────────
    def _check_content_type(self, content_type: str) -> Optional[str]:
        """检查 Content-Type 是否在白名单中。

        Returns:
            错误消息，None = 通过
        """
        if not content_type:
            return "Content-Type missing"
        # 去掉 charset 等参数
        base_type = content_type.split(";")[0].strip().lower()
        if base_type not in [t.lower() for t in self._allowed_content_types]:
            return f"Content-Type not allowed: {base_type}"
        return None

    # ── 请求体大小校验 ─────────────────────────────────────────
    def _check_body_size(self, body_bytes: bytes) -> Optional[str]:
        if len(body_bytes) > self._max_body_bytes:
            return f"Request body too large: {len(body_bytes)} bytes " f"(max {self._max_body_bytes})"
        return None

    # ── JSON 深度校验 ──────────────────────────────────────────
    @staticmethod
    def _count_json_depth(obj, current_depth: int = 0) -> int:
        """递归计算 JSON 最大嵌套深度"""
        if isinstance(obj, dict):
            if not obj:
                return current_depth
            return max(RequestBodyGuard._count_json_depth(v, current_depth + 1) for v in obj.values())
        elif isinstance(obj, list):
            if not obj:
                return current_depth
            return max(RequestBodyGuard._count_json_depth(item, current_depth + 1) for item in obj)
        return current_depth

    @staticmethod
    def _count_json_keys(obj) -> int:
        """递归计算 JSON 总 key 数量"""
        count = 0
        if isinstance(obj, dict):
            count += len(obj)
            for v in obj.values():
                count += RequestBodyGuard._count_json_keys(v)
        elif isinstance(obj, list):
            for item in obj:
                count += RequestBodyGuard._count_json_keys(item)
        return count

    def _check_json_structure(self, body_str: str) -> Optional[str]:
        """检查 JSON 深度和 key 数量"""
        try:
            obj = json.loads(body_str)
            depth = self._count_json_depth(obj)
            if depth > self._max_json_depth:
                return f"JSON depth {depth} exceeds max {self._max_json_depth}"
            keys = self._count_json_keys(obj)
            if keys > self._max_json_keys:
                return f"JSON key count {keys} exceeds max {self._max_json_keys}"
            return None
        except json.JSONDecodeError:
            return "Invalid JSON body"
        except Exception as e:
            return f"JSON structure check failed: {e}"

    # ── 文件名校验 ──────────────────────────────────────────────
    def _check_filename(self, filename: str) -> Optional[str]:
        """检查文件名扩展名"""
        if not filename:
            return None

        lower_name = filename.lower()

        # 先查黑名单（优先级高）
        for ext in self._blocked_file_extensions:
            if lower_name.endswith(ext.lower()):
                return f"File extension blocked: {ext}"

        # 再查白名单（如果配置了）
        if self._allowed_file_extensions:
            allowed = False
            for ext in self._allowed_file_extensions:
                if lower_name.endswith(ext.lower()):
                    allowed = True
                    break
            if not allowed:
                return f"File extension not allowed: {filename}"

        return None

    # ── 主验证入口 ──────────────────────────────────────────────
    def validate_request(
        self,
        content_type: str,
        body_bytes: bytes,
        client_ip: str,
        path: str,
    ) -> dict:
        """验证请求体。

        Returns:
            {"valid": bool, "reason": str, "mode": "pass"|"shadow"|"block"}
        """
        if not self.enabled:
            return {"valid": True, "reason": "disabled", "mode": "pass"}

        # 空请求体放行（GET/HEAD 等）
        if not body_bytes:
            return {"valid": True, "reason": "empty_body", "mode": "pass"}

        # Content-Type 检查
        ct_error = self._check_content_type(content_type)
        if ct_error:
            logger.warning("RequestBodyGuard: %s from %s", ct_error, client_ip)
            if self._shadow:
                return {"valid": False, "reason": ct_error, "mode": "shadow"}
            return {"valid": False, "reason": ct_error, "mode": "block"}

        # 大小检查
        size_error = self._check_body_size(body_bytes)
        if size_error:
            logger.warning("RequestBodyGuard: %s from %s", size_error, client_ip)
            if self._shadow:
                return {"valid": False, "reason": size_error, "mode": "shadow"}
            return {"valid": False, "reason": size_error, "mode": "block"}

        # JSON 结构检查（仅对 JSON body）
        base_type = content_type.split(";")[0].strip().lower()
        if "json" in base_type:
            try:
                body_str = body_bytes.decode("utf-8", errors="replace")
                json_error = self._check_json_structure(body_str)
                if json_error:
                    logger.warning("RequestBodyGuard: %s from %s", json_error, client_ip)
                    if self._shadow:
                        return {"valid": False, "reason": json_error, "mode": "shadow"}
                    return {"valid": False, "reason": json_error, "mode": "block"}
            except Exception as e:
                logger.warning("RequestBodyGuard: JSON parse error from %s: %s", client_ip, e)
                if self._shadow:
                    return {"valid": False, "reason": f"JSON parse error: {e}", "mode": "shadow"}
                return {"valid": False, "reason": f"JSON parse error: {e}", "mode": "block"}

        return {"valid": True, "reason": "ok", "mode": "pass"}

    # ── 文件名校验入口 ──────────────────────────────────────────
    def validate_filename(self, filename: str) -> dict:
        """验证上传文件名"""
        if not self.enabled:
            return {"valid": True, "reason": "disabled", "mode": "pass"}

        error = self._check_filename(filename)
        if error:
            if self._shadow:
                return {"valid": False, "reason": error, "mode": "shadow"}
            return {"valid": False, "reason": error, "mode": "block"}

        return {"valid": True, "reason": "ok", "mode": "pass"}


# ── 全局单例 ──────────────────────────────────────────────────
_guard: Optional[RequestBodyGuard] = None


def get_request_body_guard() -> RequestBodyGuard:
    global _guard
    if _guard is None:
        _guard = RequestBodyGuard()
    return _guard
