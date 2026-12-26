"""
登录速率限制 + 风控滑动窗口

两套能力：
1. 进程本地软限制（JSON 文件，保留历史兼容，主要是单机/开发用）
   - 5 次失败 → 锁定 15 分钟
2. 分布式滑动窗口（PG auth_login_attempt_log，生产主路径）
   - 5 分钟内 identifier 连续失败 ≥5 → `captcha` 挑战
   - 5 分钟内 identifier 连续失败 ≥10 → 锁定 15 分钟
   - 5 分钟内 IP 连续失败 ≥20 → IP 风控降级（captcha 或 straight-up block）

两套并用：先 PG 窗口，命中任意高位阈值直接 block；未命中再退回 JSON 软限制。
`captcha_challenge_required()` 暴露“需要图形验证码”的状态，前端/接入网关
可据此弹出验证码。
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional, Tuple

logger = logging.getLogger(__name__)


def _int_env(name: str, default: int) -> int:
    try:
        return max(1, int((os.getenv(name) or str(default)).strip()))
    except ValueError:
        return default


@dataclass
class RiskDecision:
    locked: bool
    captcha_required: bool
    reason: str
    retry_after_seconds: int = 0


class LoginRateLimiter:
    """登录速率限制器"""

    def __init__(self):
        self.attempts_file = Path("data/logs/login_attempts.json")
        self.attempts_file.parent.mkdir(parents=True, exist_ok=True)
        self.max_attempts = _int_env("AUTH_LOCAL_MAX_ATTEMPTS", 5)
        self.lockout_duration_minutes = _int_env("AUTH_LOCAL_LOCK_MINUTES", 15)

        # 分布式滑动窗口参数
        self.window_seconds = _int_env("AUTH_RISK_WINDOW_SECONDS", 300)
        self.captcha_threshold = _int_env("AUTH_RISK_CAPTCHA_THRESHOLD", 5)
        self.block_threshold = _int_env("AUTH_RISK_BLOCK_THRESHOLD", 10)
        self.ip_block_threshold = _int_env("AUTH_RISK_IP_BLOCK_THRESHOLD", 20)

    def _context_identifier(
        self,
        identifier: Optional[str],
        *,
        product_context: Optional[str] = None,
        tenant_hint: Optional[str] = None,
        browser_fingerprint: Optional[str] = None,
    ) -> str:
        """撞库防护组合键：产品/租户/账号/设备指纹同桶。"""
        base = (identifier or "").strip().lower()
        product = (product_context or "onetake").strip().lower() or "onetake"
        tenant = (tenant_hint or "-").strip().lower() or "-"
        fp = (browser_fingerprint or "-").strip().lower()[:48] or "-"
        return f"ctx:{product}:{tenant}:{base}:{fp}"

    def _record_local_failure(self, identifier: str) -> None:
        attempts = self._load_attempts()
        if identifier not in attempts:
            attempts[identifier] = {
                "count": 0,
                "first_attempt": None,
                "last_attempt": None,
                "locked_until": None,
            }
        record = attempts[identifier]
        now = datetime.now().isoformat()
        if record.get("locked_until"):
            locked_until = datetime.fromisoformat(record["locked_until"])
            if datetime.now() < locked_until:
                return
        record["count"] = record.get("count", 0) + 1
        if not record.get("first_attempt"):
            record["first_attempt"] = now
        record["last_attempt"] = now
        if record["count"] >= self.max_attempts:
            locked_until = datetime.now() + timedelta(
                minutes=self.lockout_duration_minutes
            )
            record["locked_until"] = locked_until.isoformat()
        attempts[identifier] = record
        self._save_attempts(attempts)

    # ─── JSON 本地软限制（兼容旧行为） ──────────────────────

    def _load_attempts(self) -> Dict:
        if self.attempts_file.exists():
            try:
                with open(self.attempts_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return {}
        return {}

    def _save_attempts(self, attempts: Dict):
        with open(self.attempts_file, "w", encoding="utf-8") as f:
            json.dump(attempts, f, indent=2, ensure_ascii=False)

    def record_failure(
        self,
        identifier: str,
        ip_address: Optional[str] = None,
        *,
        product_context: Optional[str] = None,
        tenant_hint: Optional[str] = None,
        browser_fingerprint: Optional[str] = None,
    ):
        # 1) JSON 本地（保留历史行为）
        try:
            self._record_local_failure(identifier)
            ctx_identifier = self._context_identifier(
                identifier,
                product_context=product_context,
                tenant_hint=tenant_hint,
                browser_fingerprint=browser_fingerprint,
            )
            if ctx_identifier != identifier:
                self._record_local_failure(ctx_identifier)
        except Exception as e:
            logger.warning("local rate limiter record failed: %s", e)

        # 2) PG 分布式日志（生产主路径）
        self._pg_log_attempt(
            identifier=identifier,
            ip_address=ip_address,
            success=False,
            failure_reason="password",
        )
        ctx_identifier = self._context_identifier(
            identifier,
            product_context=product_context,
            tenant_hint=tenant_hint,
            browser_fingerprint=browser_fingerprint,
        )
        if ctx_identifier != identifier:
            self._pg_log_attempt(
                identifier=ctx_identifier,
                ip_address=ip_address,
                success=False,
                failure_reason="password_context",
            )

    def record_success(
        self,
        identifier: str,
        ip_address: Optional[str] = None,
        *,
        product_context: Optional[str] = None,
        tenant_hint: Optional[str] = None,
        browser_fingerprint: Optional[str] = None,
    ):
        try:
            attempts = self._load_attempts()
            changed = False
            if identifier in attempts:
                del attempts[identifier]
                changed = True
            ctx_identifier = self._context_identifier(
                identifier,
                product_context=product_context,
                tenant_hint=tenant_hint,
                browser_fingerprint=browser_fingerprint,
            )
            if ctx_identifier in attempts:
                del attempts[ctx_identifier]
                changed = True
            if changed:
                self._save_attempts(attempts)
        except Exception as e:
            logger.warning("local rate limiter clear failed: %s", e)

        self._pg_log_attempt(
            identifier=identifier,
            ip_address=ip_address,
            success=True,
            failure_reason=None,
        )

    def is_locked(self, identifier: str) -> Tuple[bool, Optional[str]]:
        try:
            attempts = self._load_attempts()
        except Exception:
            return False, None
        if identifier not in attempts:
            return False, None
        record = attempts[identifier]
        locked_until = record.get("locked_until")
        if not locked_until:
            return False, None
        locked_time = datetime.fromisoformat(locked_until)
        if datetime.now() < locked_time:
            remaining_minutes = int(
                (locked_time - datetime.now()).total_seconds() / 60
            ) + 1
            return (
                True,
                f"登录失败次数过多，请等待 {remaining_minutes} 分钟后重试",
            )
        del attempts[identifier]
        self._save_attempts(attempts)
        return False, None

    def get_remaining_attempts(self, identifier: str) -> int:
        try:
            attempts = self._load_attempts()
        except Exception:
            return self.max_attempts
        if identifier not in attempts:
            return self.max_attempts
        record = attempts[identifier]
        count = record.get("count", 0)
        return max(0, self.max_attempts - count)

    # ─── PG 分布式滑动窗口 ────────────────────────────────

    def _pg_log_attempt(
        self,
        *,
        identifier: str,
        ip_address: Optional[str],
        success: bool,
        failure_reason: Optional[str],
    ) -> None:
        try:
            from database.storage_bridge import storage

            if not getattr(storage, "is_db", False):
                return
            storage.auth_domain.append_login_attempt_log(
                identifier=identifier,
                ip_address=ip_address,
                user_agent=None,
                success=success,
                failure_reason=failure_reason,
            )
        except Exception as e:
            logger.warning("pg login log failed: %s", e)

    def evaluate_risk(
        self,
        *,
        identifier: Optional[str],
        ip_address: Optional[str],
        product_context: Optional[str] = None,
        tenant_hint: Optional[str] = None,
        browser_fingerprint: Optional[str] = None,
    ) -> RiskDecision:
        """
        综合评估：先查 JSON 本地锁定，再查 PG 滑动窗口。
        返回 RiskDecision。
        """
        # 本地锁定优先
        if identifier:
            locked, msg = self.is_locked(identifier)
            if locked:
                return RiskDecision(
                    locked=True,
                    captcha_required=True,
                    reason=msg or "本地速率限制锁定",
                    retry_after_seconds=self.lockout_duration_minutes * 60,
                )
            ctx_identifier = self._context_identifier(
                identifier,
                product_context=product_context,
                tenant_hint=tenant_hint,
                browser_fingerprint=browser_fingerprint,
            )
            locked, msg = self.is_locked(ctx_identifier)
            if locked:
                return RiskDecision(
                    locked=True,
                    captcha_required=True,
                    reason=msg or "产品入口上下文速率限制锁定",
                    retry_after_seconds=self.lockout_duration_minutes * 60,
                )

        # PG 滑动窗口
        try:
            from database.storage_bridge import storage

            if not getattr(storage, "is_db", False):
                return RiskDecision(False, False, "no-pg")

            id_fail = 0
            ctx_fail = 0
            ip_fail = 0
            if identifier:
                id_fail = storage.auth_domain.count_recent_login_failures(
                    identifier=identifier, within_seconds=self.window_seconds
                )
                ctx_identifier = self._context_identifier(
                    identifier,
                    product_context=product_context,
                    tenant_hint=tenant_hint,
                    browser_fingerprint=browser_fingerprint,
                )
                ctx_fail = storage.auth_domain.count_recent_login_failures(
                    identifier=ctx_identifier, within_seconds=self.window_seconds
                )
            if ip_address:
                ip_fail = storage.auth_domain.count_recent_login_failures(
                    ip_address=ip_address, within_seconds=self.window_seconds
                )

            if (
                id_fail >= self.block_threshold
                or ctx_fail >= self.block_threshold
                or ip_fail >= self.ip_block_threshold
            ):
                return RiskDecision(
                    locked=True,
                    captcha_required=True,
                    reason=f"滑动窗口阈值命中 id={id_fail} ctx={ctx_fail} ip={ip_fail}",
                    retry_after_seconds=self.window_seconds,
                )
            if id_fail >= self.captcha_threshold or ctx_fail >= self.captcha_threshold:
                return RiskDecision(
                    locked=False,
                    captcha_required=True,
                    reason=f"连续失败 id={id_fail} ctx={ctx_fail} 次，请完成验证码",
                    retry_after_seconds=0,
                )
            return RiskDecision(False, False, "ok")
        except Exception as e:
            logger.warning("pg risk evaluation failed: %s", e)
            return RiskDecision(False, False, f"evaluate error: {e}")


_rate_limiter_instance = None


def get_rate_limiter() -> LoginRateLimiter:
    global _rate_limiter_instance
    if _rate_limiter_instance is None:
        _rate_limiter_instance = LoginRateLimiter()
    return _rate_limiter_instance
