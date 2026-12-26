# D-FORMAT:v1
"""
#711 PromMetrics — OneTake 自定义 Prometheus 指标

## 位置指针 (WHERE)
  文件: observability/prom_metrics.py
  层级: L3 可观测性层 / Prometheus 指标定义
  角色: 定义并暴露 OneTake 全站 Prometheus 指标（认证+SSE+执行）

## 文档指针 (DOCS)
  SSOT: docs/adr/ADR-0232-canvas-sse-bridge-realtime-execution-status.md
  ADR: ADR-0232 (P5 SSE Gauge 指标)

## 心智指针 (COMPASS)
  六维坐标: TR=prom_metrics_chain|CL=observability|LY=L3可观测性层|CP=prometheus|ST=collecting|SG=expose
  错误锚点: CP-PROM-001 Gauge 更新线程不安全 | CP-PROM-002 /metrics 端点未注册

## 测试指针 (TESTS)
  验证方式: curl /metrics | grep onetake_sse
  覆盖铁律: BT07 (观测不为SPOF)

## 铁律指针 (IRON_RULES)
  BT07: 观测不为SPOF — _sse_metrics_lock 线程安全，缺失指标不影响业务

## 上下文锚点 (CONTEXT)
  入口: set_sse_active_connections(counts: dict) (execution_stream_endpoints 调用)
  出口: generate_latest() → /metrics 端点
  副作用: Gauge 值全局可变

---

OneTake 自定义 Prometheus 指标（Track E 四件套）：

  - auth_login_total{outcome,tenant_id,mfa}  Counter
  - auth_mfa_challenge_total{outcome}        Counter
  - auth_refresh_rotation_total{outcome}     Counter
  - auth_argon2_seconds                      Histogram

暴露：
  - FastAPI 路由挂在 `/metrics`，Content-Type: text/plain; version=0.0.4
  - K8s ServiceMonitor 直接抓取即可

埋点位点：
  - auth/user_manager.authenticate 成功 / 失败
  - auth/mfa.verify_totp 成功 / 失败
  - api/auth_endpoints./refresh 轮换成功 / reuse 检测
  - auth/user_manager 的 Argon2 哈希开销（record_argon2_latency(seconds)）
"""
from __future__ import annotations

import logging
import time
from typing import Optional

logger = logging.getLogger(__name__)

try:
    from prometheus_client import Counter, Gauge, Histogram, generate_latest, CONTENT_TYPE_LATEST

    _AVAILABLE = True
except Exception:  # prometheus_client 未安装时全降级
    _AVAILABLE = False


if _AVAILABLE:
    LOGIN_TOTAL = Counter(
        "auth_login_total",
        "登录尝试计数（按 outcome 分桶）",
        ["outcome", "tenant_id", "mfa"],
    )
    MFA_CHALLENGE_TOTAL = Counter(
        "auth_mfa_challenge_total",
        "MFA 挑战结果计数",
        ["outcome"],
    )
    REFRESH_ROTATION_TOTAL = Counter(
        "auth_refresh_rotation_total",
        "refresh token 轮换结果计数",
        ["outcome"],
    )
    ARGON2_SECONDS = Histogram(
        "auth_argon2_seconds",
        "Argon2id 哈希单次耗时（秒）",
        buckets=(0.01, 0.025, 0.05, 0.1, 0.2, 0.5, 1.0, 2.5, 5.0),
    )
    GROUP_CREATE_TOTAL = Counter(
        "onetake_group_create_total",
        "用户组创建次数",
        ["tenant_id"],
    )
    GROUP_MEMBER_CHANGE_TOTAL = Counter(
        "onetake_group_member_change_total",
        "组成员变更",
        ["op", "tenant_id"],
    )
    EFFECTIVE_ROLE_UNION_SIZE = Histogram(
        "onetake_effective_role_union_size",
        "JWT 签发时租户内有效 canonical 角色并集大小",
        buckets=(1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 14.0),
    )
    # 波 C-4 · ADR-0013 · JWT 签发时 fallback hit 计数
    # 含义：effective_tenant_roles_union 返回空 → 硬降 viewer 的次数
    # 正常应 ≈ 0（每个 user 登录时都有 membership）· 持续非零 = 前端/后端流程有漏
    EFFECTIVE_ROLE_FALLBACK_HIT_TOTAL = Counter(
        "onetake_effective_role_fallback_hit_total",
        "JWT 签发无 membership · 硬降 viewer 的次数（应接近 0）",
        ["tenant_id"],
    )
    # W16-B: 剪辑台装填受阻的 reason_code 分布
    # ------------------------------------------
    # 背景：retro §3.2.5 指出决定"下一轮修哪个 reason_code"只能拍脑袋，没有
    # 用户侧真实分布数据。该 counter 在 services/review_editing_entry_service.
    # evaluate_task_editing_loadable 返回 editing_loadable=False 时 inc 一次，
    # label 为细粒度 reason_code（empty_editing_payload / normalize_failed /
    # no_master_video / multi_master_video / invalid_master_duration /
    # master_coverage_mismatch / artifact_missing / unknown）。
    #
    # Dashboard 查询示例：
    #   sum by (reason_code) (rate(editing_loadable_blocked_total[1h]))
    # 回答："过去 1 小时哪种失败最常见？应该优先修哪条契约链路？"
    EDITING_LOADABLE_BLOCKED_TOTAL = Counter(
        "editing_loadable_blocked_total",
        "剪辑台装填受阻次数（按 reason_code 细粒度分桶）",
        ["reason_code"],
    )
    UNKNOWN_VIDEO_PROVIDER_TOTAL = Counter(
        "onetake_unknown_video_provider_total",
        "未注册 video provider 走兜底过滤的次数（按 provider_id 分桶）",
        ["provider_id"],
    )
    # ADR-0232 P5: SSE 连接数监控
    SSE_CONNECTIONS_ACTIVE = Gauge(
        "onetake_sse_connections_active",
        "当前活跃 SSE 连接数（按 execution_id 分标签）",
        ["execution_id"],
    )
    SSE_CONNECTIONS_TOTAL = Gauge(
        "onetake_sse_connections_total",
        "全局活跃 SSE 连接总数",
    )
else:  # no-op stubs
    class _Noop:
        def labels(self, **kw):  # noqa: D401
            return self

        def inc(self, *_a, **_kw):  # noqa: D401
            return None

        def observe(self, *_a, **_kw):  # noqa: D401
            return None

    LOGIN_TOTAL = _Noop()  # type: ignore
    MFA_CHALLENGE_TOTAL = _Noop()  # type: ignore
    REFRESH_ROTATION_TOTAL = _Noop()  # type: ignore
    ARGON2_SECONDS = _Noop()  # type: ignore
    GROUP_CREATE_TOTAL = _Noop()  # type: ignore
    GROUP_MEMBER_CHANGE_TOTAL = _Noop()  # type: ignore
    EFFECTIVE_ROLE_UNION_SIZE = _Noop()  # type: ignore
    EFFECTIVE_ROLE_FALLBACK_HIT_TOTAL = _Noop()  # type: ignore
    EDITING_LOADABLE_BLOCKED_TOTAL = _Noop()  # type: ignore
    UNKNOWN_VIDEO_PROVIDER_TOTAL = _Noop()  # type: ignore
    SSE_CONNECTIONS_ACTIVE = _Noop()  # type: ignore
    SSE_CONNECTIONS_TOTAL = _Noop()  # type: ignore


def set_sse_active_connections(total: int, per_execution: dict[str, int] | None = None) -> None:
    """ADR-0232 P5: 更新 SSE 活跃连接数 Prometheus Gauge。

    调用点：
      - api/execution_stream_endpoints._increment_active_connection
      - api/execution_stream_endpoints._decrement_active_connection

    Dashboard 告警建议：
      ``onetake_sse_connections_total > 10`` → 连接泄漏预警
      ``onetake_sse_connections_active{execution_id="..."} >= 6`` → 单执行订阅压力
    """
    try:
        SSE_CONNECTIONS_TOTAL.set(float(total))
        if per_execution:
            # Gauge labels 是累加的 — 先清后设避免僵尸标签
            SSE_CONNECTIONS_ACTIVE.clear()
            for exec_id, count in per_execution.items():
                if count > 0:
                    SSE_CONNECTIONS_ACTIVE.labels(execution_id=exec_id).set(float(count))
    except Exception:
        logger.debug("set_sse_active_connections failed", exc_info=True)


def record_unknown_video_provider(provider_id: str = "") -> None:
    """P3.3+ · 记录未知 video provider 走了兜底 fallback 过滤路径的次数。

    正常场景应接近 0。非零 → 说明：
      · 有未注册 provider 的 video service_type 配置（缺失 model_contracts）
      · 或 pin_contracts 未为其建立 pass-through 分支

    Dashboard 告警建议：``rate(onetake_unknown_video_provider_total[5m]) > 0.01``
    """
    try:
        UNKNOWN_VIDEO_PROVIDER_TOTAL.labels(provider_id=provider_id or "-").inc()
    except Exception:
        logger.debug("record_unknown_video_provider failed", exc_info=True)


def record_effective_role_union_size(n: int) -> None:
    """记录 effective_tenant_roles_union 后的角色个数（canonical 去重后）。"""
    try:
        EFFECTIVE_ROLE_UNION_SIZE.observe(float(max(1, min(n, 64))))
    except Exception:
        logger.debug("record_effective_role_union_size failed", exc_info=True)


def record_effective_role_fallback_hit(user_id: str = "", tenant_id: str = "") -> None:
    """波 C-4 · 记录 effective_roles_for_jwt 没有 membership 走 viewer 硬默认的次数。

    正常场景应接近 0。持续非零 → 说明：
      · 登录流程没给用户建 membership
      · 或某 tenant 的 membership 被意外删掉（事故排查线索）

    Dashboard 告警建议：`rate(onetake_effective_role_fallback_hit_total[5m]) > 0.01`
    """
    try:
        EFFECTIVE_ROLE_FALLBACK_HIT_TOTAL.labels(tenant_id=tenant_id or "-").inc()
    except Exception:
        logger.debug("record_effective_role_fallback_hit failed", exc_info=True)


def record_group_create(tenant_id: Optional[str] = None) -> None:
    try:
        GROUP_CREATE_TOTAL.labels(tenant_id=tenant_id or "-").inc()
    except Exception:
        logger.debug("record_group_create failed", exc_info=True)


def record_group_member_change(op: str, tenant_id: Optional[str] = None) -> None:
    try:
        GROUP_MEMBER_CHANGE_TOTAL.labels(op=op, tenant_id=tenant_id or "-").inc()
    except Exception:
        logger.debug("record_group_member_change failed", exc_info=True)


def record_login(outcome: str, *, tenant_id: Optional[str] = None, mfa: bool = False) -> None:
    try:
        LOGIN_TOTAL.labels(
            outcome=outcome,
            tenant_id=tenant_id or "-",
            mfa="true" if mfa else "false",
        ).inc()
    except Exception:
        logger.debug("record_login failed", exc_info=True)


def record_mfa_challenge(outcome: str) -> None:
    try:
        MFA_CHALLENGE_TOTAL.labels(outcome=outcome).inc()
    except Exception:
        logger.debug("record_mfa_challenge failed", exc_info=True)


def record_refresh_rotation(outcome: str) -> None:
    try:
        REFRESH_ROTATION_TOTAL.labels(outcome=outcome).inc()
    except Exception:
        logger.debug("record_refresh_rotation failed", exc_info=True)


def record_editing_loadable_blocked(reason_code: Optional[str]) -> None:
    """W16-B: 剪辑台装填受阻埋点。

    调用点：services.review_editing_entry_service.evaluate_task_editing_loadable
    在返回 editing_loadable=False 的路径上，用细粒度 reason_code 作 label inc 一次。
    reason_code 为空时降级到 "unknown" 避免 label 污染空串。
    """
    try:
        code = (reason_code or "").strip() or "unknown"
        EDITING_LOADABLE_BLOCKED_TOTAL.labels(reason_code=code).inc()
    except Exception:
        logger.debug("record_editing_loadable_blocked failed", exc_info=True)


class Argon2Timer:
    """上下文管理器：``with Argon2Timer(): ...`` 自动写入 Histogram。"""

    def __enter__(self):
        self._t0 = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            ARGON2_SECONDS.observe(time.perf_counter() - self._t0)
        except Exception:
            logger.debug("Argon2Timer observe failed", exc_info=True)


def metrics_text() -> bytes:
    """返回 Prometheus 文本格式的字节串。未启用 prometheus_client 时返回空串。"""
    if not _AVAILABLE:
        return "# prometheus_client 未安装\n".encode("utf-8")
    return generate_latest()


def content_type() -> str:
    return CONTENT_TYPE_LATEST if _AVAILABLE else "text/plain; charset=utf-8"
