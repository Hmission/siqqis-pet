"""Native auth risk decision primitives.

修改前置条件:
- 先读 `docs/platform/NATIVE_AUTH_RISK_DECISION_CONTRACT_20260430.md`。
- 本地免登录边界归 `auth/middleware.py` 管；本模块不得改变 `AUTH_LOCAL_EXEMPT` 语义。

修改约束:
- `product_context` 只能作为风险线索，不能作为授权来源。
- 跨产品能力只能来自系统用户组，不得从 admin/owner 角色自动推出。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from ipaddress import ip_address
from typing import Any, Iterable, Optional

POLICY_VERSION = "native-auth-risk-v0.1"
SYSTEM_GROUP_SLUGS = {"system", "system-users", "system_users", "siqqis_core-system"}
HIGH_RISK_ACTIONS = {
    "siqqis_core.config.write",
    "siqqis_core.rule.write",
    "tenant.suspend",
    "tenant.transfer_ownership",
    "secret.rotate",
    "system.users.bulk_revoke_sessions",
    "archive.external_llm.opt_in",
    "archive.batch.export",
    "videos.certification.issue",
    "videos.playback.ticket",
    "meiyu.student_data.export",
}


def _clean_product(value: Optional[str]) -> str:
    return (value or "onetake").strip().lower() or "onetake"


def _is_local_or_private(ip: Optional[str]) -> bool:
    if not ip:
        return False
    try:
        parsed = ip_address(ip)
    except ValueError:
        return ip in {"localhost"}
    return parsed.is_loopback or parsed.is_private


def _group_value(group: Any, key: str) -> str:
    if isinstance(group, dict):
        return str(group.get(key) or "").strip().lower()
    return str(getattr(group, key, "") or "").strip().lower()


def is_system_user_group(groups: Optional[Iterable[Any]]) -> bool:
    """Return true only for explicit system-user groups."""
    for group in groups or []:
        kind = _group_value(group, "kind")
        slug = _group_value(group, "slug")
        group_id = _group_value(group, "group_id") or _group_value(group, "id")
        if kind in {"system", "system_user", "system_users"}:
            return True
        if slug in SYSTEM_GROUP_SLUGS or group_id in SYSTEM_GROUP_SLUGS:
            return True
    return False


@dataclass(frozen=True)
class AuthSubject:
    user_id: Optional[str] = None
    tenant_id: Optional[str] = None
    tenant_roles: list[str] = field(default_factory=list)
    groups: list[Any] = field(default_factory=list)
    is_system_user: bool = False
    system_user_scope: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ProductScope:
    requested_product: str = "onetake"
    allowed_products: list[str] = field(default_factory=list)
    module_id: Optional[str] = None
    feature: Optional[str] = None
    resource_id: Optional[str] = None


@dataclass(frozen=True)
class RequestRiskContext:
    action: Optional[str] = None
    ip_address: Optional[str] = None
    user_agent_hash: Optional[str] = None
    browser_fingerprint: Optional[str] = None
    session_id: Optional[str] = None
    redirect_from: Optional[str] = None


@dataclass(frozen=True)
class NativeAuthRiskInput:
    """Structured input shell for the contract; authorization still lives upstream."""

    subject: AuthSubject = field(default_factory=AuthSubject)
    product: ProductScope = field(default_factory=ProductScope)
    request: RequestRiskContext = field(default_factory=RequestRiskContext)
    signals: dict[str, Any] = field(default_factory=dict)

    def evaluate_product_isolation(self) -> "NativeAuthRiskDecision":
        groups = list(self.subject.groups)
        if self.subject.is_system_user:
            groups.append({"kind": "system"})
        return NativeAuthRiskDecision.product_isolation(
            requested_product=self.product.requested_product,
            allowed_products=self.product.allowed_products,
            groups=groups,
            action=self.request.action,
        )


@dataclass(frozen=True)
class NativeAuthRiskDecision:
    decision: str
    risk_level: str
    risk_tags: list[str] = field(default_factory=list)
    challenge_required: bool = False
    challenge_type: Optional[str] = None
    user_message_code: str = "OK"
    admin_reason: str = "policy passed"
    policy_version: str = POLICY_VERSION
    evidence_refs: list[str] = field(default_factory=list)
    audit_required: bool = True
    retry_after_seconds: int = 0

    @classmethod
    def allow(cls, *, evidence_refs: Optional[list[str]] = None) -> "NativeAuthRiskDecision":
        return cls(
            decision="allow",
            risk_level="low",
            evidence_refs=evidence_refs or [],
        )

    @classmethod
    def from_rate_limiter(
        cls,
        legacy: Any,
        *,
        product_context: Optional[str],
        tenant_hint: Optional[str],
        ip_address: Optional[str],
        browser_fingerprint: Optional[str],
    ) -> "NativeAuthRiskDecision":
        """Wrap the existing login limiter without changing its behavior."""
        tags: list[str] = []
        product = _clean_product(product_context)
        if product != "onetake":
            tags.append(f"product:{product}")
        if tenant_hint:
            tags.append("tenant_hint_present")
        if browser_fingerprint:
            tags.append("browser_fingerprint_present")

        remote_surface = bool(ip_address) and not _is_local_or_private(ip_address)
        if getattr(legacy, "locked", False):
            if remote_surface:
                tags.append("offensive_firewall_remote_block")
            tags.append("login_rate_block")
            return cls(
                decision="deny",
                risk_level="high",
                risk_tags=tags,
                challenge_required=False,
                challenge_type=None,
                user_message_code="AUTH_RATE_LIMITED",
                admin_reason=getattr(legacy, "reason", "") or "rate limiter locked",
                evidence_refs=["auth_login_attempt_log"],
                retry_after_seconds=int(getattr(legacy, "retry_after_seconds", 0) or 0),
            )

        if getattr(legacy, "captcha_required", False):
            if remote_surface:
                tags.append("offensive_firewall_remote_challenge")
            tags.append("login_challenge_required")
            return cls(
                decision="challenge",
                risk_level="medium",
                risk_tags=tags,
                challenge_required=True,
                challenge_type="captcha",
                user_message_code="AUTH_CHALLENGE_REQUIRED",
                admin_reason=getattr(legacy, "reason", "") or "captcha threshold hit",
                evidence_refs=["auth_login_attempt_log"],
                retry_after_seconds=int(getattr(legacy, "retry_after_seconds", 0) or 0),
            )

        return cls.allow(evidence_refs=["auth_login_attempt_log"])

    @classmethod
    def product_isolation(
        cls,
        *,
        requested_product: str,
        allowed_products: Iterable[str],
        groups: Optional[Iterable[Any]] = None,
        action: Optional[str] = None,
    ) -> "NativeAuthRiskDecision":
        requested = _clean_product(requested_product)
        allowed = {_clean_product(p) for p in allowed_products if p}
        system_user = is_system_user_group(groups)
        high_risk = bool(action and action in HIGH_RISK_ACTIONS)

        if system_user:
            if high_risk:
                return cls(
                    decision="challenge",
                    risk_level="high",
                    risk_tags=["system_cross_product_high_risk_action"],
                    challenge_required=True,
                    challenge_type="confirm_token",
                    user_message_code="AUTH_CONFIRM_REQUIRED",
                    admin_reason="system user high-risk cross-product action",
                    evidence_refs=["auth_groups:system_user"],
                )
            return cls(
                decision="audit_only",
                risk_level="medium",
                risk_tags=["system_cross_product_view"],
                user_message_code="AUTH_AUDIT_ONLY",
                admin_reason="system user cross-product view",
                evidence_refs=["auth_groups:system_user"],
            )

        if allowed and requested not in allowed:
            return cls(
                decision="deny",
                risk_level="high",
                risk_tags=["cross_product_denied"],
                user_message_code="AUTH_PRODUCT_FORBIDDEN",
                admin_reason=f"requested product {requested} outside {sorted(allowed)}",
                evidence_refs=["auth_tenant_module_entitlements", "auth_memberships"],
            )

        return cls.allow(evidence_refs=["auth_tenant_module_entitlements", "auth_memberships"])

    def as_headers(self) -> dict[str, str]:
        headers = {
            "X-Native-Risk-Level": self.risk_level,
            "X-Native-Risk-Policy": self.policy_version,
        }
        if self.risk_tags:
            headers["X-Native-Risk-Tags"] = ",".join(self.risk_tags[:6])
        return headers
