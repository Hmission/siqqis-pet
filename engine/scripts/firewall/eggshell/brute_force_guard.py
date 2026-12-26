"""
Eggshell Form 4 — Brute Force Guard (式四 · 暴力破解防护)

对抗: 凭证猜测、密码爆破、API Key 枚举

策略:
  - 登录端点独立限流（单IP 5次/分钟）
  - 连续失败后指数退避（1s → 2s → 4s → 8s → 16s → 32s）
  - 超过阈值后 IP 入临时黑名单（15分钟）
  - 再超过后 IP 入长期黑名单（24小时）
  - 黑名单内请求直接返回 429 + 写入 attack_log

与 rate_limit_middleware.py 的关系:
  - rate_limit_middleware: 粗粒度全局限流（tier based）
  - brute_force_guard: 细粒度反爆破（login 特化）
  - 两者互补不冲突

配置: config/firewall/eggshell.yaml forms.brute_force_guard
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


# ── 配置加载 ──────────────────────────────────────────────────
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


def _load_bf_config(repo_root: Path | None = None) -> dict:
    cfg = _load_eggshell_config(repo_root)
    return cfg["forms"]["brute_force_guard"]


def _load_global_config(repo_root: Path | None = None) -> dict:
    cfg = _load_eggshell_config(repo_root)
    return cfg["global"]


def _is_eggshell_enabled(global_cfg: dict) -> bool:
    master_off_env = global_cfg["master_off_env"]
    master_off_val = global_cfg["master_off_value"]
    return os.environ.get(master_off_env, "").strip().lower() != master_off_val.lower()


# ── 指数退避映射 ──────────────────────────────────────────────


class BruteForceGuard:
    """式四 · 暴力破解防护守卫。

    v0.3 shadow mode（只记录不阻断）。
    v0.3+ enforce mode（阻断+黑名单）。

    数据结构（内存内）:
      _attempts: {client_ip -> [timestamp, ...]}  最近失败尝试的时间戳
      _blacklist: {client_ip -> expires_at}       临时黑名单
      _long_blacklist: {client_ip -> expires_at}  长期黑名单
    """

    def __init__(
        self,
        config: dict | None = None,
        *,
        global_config: dict | None = None,
        repo_root: Path | None = None,
        event_sink: Callable[[dict], None] | None = None,
    ):
        root = repo_root or _repository_root()
        loaded = _load_eggshell_config(root) if config is None or global_config is None else {}
        self._cfg = config if config is not None else loaded["forms"]["brute_force_guard"]
        self._global_cfg = global_config if global_config is not None else loaded["global"]
        self._enabled = self._cfg["enabled"]
        mode = self._cfg["mode"]
        if mode not in {"shadow", "enforce"}:
            raise ValueError(f"invalid brute_force_guard mode: {mode}")
        self._shadow = mode == "shadow"
        self._login_path = self._cfg["login_path"]
        self._max_per_minute = self._cfg["max_attempts_per_minute"]
        self._blacklist_after = self._cfg["blacklist_after_failures"]
        self._blacklist_duration = self._cfg["blacklist_duration_minutes"]
        self._long_blacklist_after = self._cfg["long_blacklist_after_failures"]
        self._long_blacklist_duration = self._cfg["long_blacklist_duration_minutes"]
        self._exponential_backoff = self._cfg["exponential_backoff"]
        self._backoff_map: Dict[int, int] = self._cfg["backoff_mapping"]
        self._event_sink = event_sink
        self._log_path = root / "data" / "firewall" / "attack_log.jsonl"

        # 内存存储（简单实现，v0.4 可升级为文件持久化）
        self._attempts: Dict[str, List[float]] = {}
        self._blacklist: Dict[str, float] = {}
        self._long_blacklist: Dict[str, float] = {}

    @property
    def enabled(self) -> bool:
        return self._enabled and _is_eggshell_enabled(self._global_cfg)

    @property
    def is_shadow(self) -> bool:
        return self._shadow

    # ── 清理过期数据 ──────────────────────────────────────────
    def _clean_attempts(self, client_ip: str, now: float) -> None:
        """清理超过 60 秒的旧尝试记录"""
        if client_ip in self._attempts:
            cutoff = now - 60
            self._attempts[client_ip] = [ts for ts in self._attempts[client_ip] if ts > cutoff]
            if not self._attempts[client_ip]:
                del self._attempts[client_ip]

    def _clean_blacklist(self, now: float) -> None:
        """清理过期的黑名单"""
        expired = []
        for ip, expires in self._blacklist.items():
            if now > expires:
                expired.append(ip)
        for ip in expired:
            del self._blacklist[ip]

        expired = []
        for ip, expires in self._long_blacklist.items():
            if now > expires:
                expired.append(ip)
        for ip in expired:
            del self._long_blacklist[ip]

    # ── 黑名单检查 ────────────────────────────────────────────
    def _is_blacklisted(self, client_ip: str, now: float) -> Tuple[bool, str]:
        """检查 IP 是否在黑名单中。

        Returns:
            (is_blocked, reason)
        """
        self._clean_blacklist(now)

        if client_ip in self._long_blacklist:
            remaining = int(self._long_blacklist[client_ip] - now)
            return True, f"long_blacklist:{remaining}s"

        if client_ip in self._blacklist:
            remaining = int(self._blacklist[client_ip] - now)
            return True, f"temp_blacklist:{remaining}s"

        return False, ""

    # ── 失败记录 ──────────────────────────────────────────────
    def record_failure(self, client_ip: str, path: str) -> Tuple[bool, str, float]:
        """记录一次登录失败。

        Returns:
            (should_block, reason, backoff_seconds)
        """
        now = time.time()

        # 清理旧数据
        self._clean_attempts(client_ip, now)
        self._clean_blacklist(now)

        # 获取当前失败次数
        attempts = self._attempts.get(client_ip, [])
        failure_count = len(attempts) + 1

        # 检查是否达到黑名单阈值
        if failure_count >= self._long_blacklist_after:
            expires = now + self._long_blacklist_duration * 60
            self._long_blacklist[client_ip] = expires
            self._log_block(client_ip, path, failure_count, "long_blacklist")
            return True, "long_blacklist", 0

        if failure_count >= self._blacklist_after:
            expires = now + self._blacklist_duration * 60
            self._blacklist[client_ip] = expires
            self._log_block(client_ip, path, failure_count, "temp_blacklist")
            return True, "temp_blacklist", 0

        # 记录失败
        self._attempts.setdefault(client_ip, []).append(now)

        # 计算指数退避
        backoff = 0
        if self._exponential_backoff and failure_count in self._backoff_map:
            backoff = self._backoff_map[failure_count]

        # 检查速率
        if len(self._attempts[client_ip]) >= self._max_per_minute:
            if self._shadow:
                return False, "rate_exceeded_shadow", backoff
            return True, "rate_exceeded", backoff

        return False, f"failure_{failure_count}", backoff

    def reset_ip(self, client_ip: str) -> None:
        """登录成功时清除失败记录"""
        self._attempts.pop(client_ip, None)
        self._blacklist.pop(client_ip, None)

    # ── 登录端点判断 ──────────────────────────────────────────
    def _is_login_path(self, path: str) -> bool:
        return path.startswith(self._login_path) or path == self._login_path

    # ── 验证入口 ──────────────────────────────────────────────
    def check_request(
        self,
        path: str,
        client_ip: str,
    ) -> dict:
        """验证请求是否被暴力破解防护拦截。

        Returns:
            {"blocked": bool, "reason": str, "backoff_seconds": float, "mode": "shadow"|"block"}
        """
        if not self.enabled:
            return {"blocked": False, "reason": "disabled", "backoff_seconds": 0, "mode": "pass"}

        if not self._is_login_path(path):
            return {"blocked": False, "reason": "not_login_path", "backoff_seconds": 0, "mode": "pass"}

        now = time.time()
        blocked, reason = self._is_blacklisted(client_ip, now)
        if blocked:
            if self._shadow:
                return {
                    "blocked": False,
                    "reason": f"blacklisted_shadow:{reason}",
                    "backoff_seconds": 0,
                    "mode": "shadow",
                }
            return {"blocked": True, "reason": f"blacklisted:{reason}", "backoff_seconds": 0, "mode": "block"}

        # 检查速率
        self._clean_attempts(client_ip, now)
        attempts = self._attempts.get(client_ip, [])
        if len(attempts) >= self._max_per_minute:
            if self._shadow:
                return {"blocked": False, "reason": "rate_exceeded_shadow", "backoff_seconds": 0, "mode": "shadow"}
            return {"blocked": True, "reason": "rate_exceeded", "backoff_seconds": 0, "mode": "block"}

        return {"blocked": False, "reason": "ok", "backoff_seconds": 0, "mode": "pass"}

    # ── 日志记录 ──────────────────────────────────────────────
    def _log_block(self, client_ip: str, path: str, count: int, level: str) -> None:
        entry = {
            "event_type": "eggshell_blocked",
            "category": "brute_force",
            "path": path,
            "client_ip": client_ip,
            "failure_count": count,
            "block_level": level,
            "timestamp": time.time(),
            "form": "brute_force_guard",
            "mode": "shadow" if self._shadow else "enforce",
        }
        if self._event_sink is not None:
            self._event_sink(entry)
            return
        try:
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as e:
            logger.error("Failed to write brute_force block to attack_log: %s", e)


# ── 全局单例 ──────────────────────────────────────────────────
_guard: Optional[BruteForceGuard] = None


def get_brute_force_guard() -> BruteForceGuard:
    global _guard
    if _guard is None:
        _guard = BruteForceGuard()
    return _guard
