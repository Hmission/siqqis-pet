# -*- coding: utf-8 -*-
"""
鉴权运行时异常检测器（Auth Runtime Monitor）。

2026-06-16 鉴权事故修复 · B2 落地。
填补"鉴权决策零告警"空白：
  - 滑动窗口计数（60s 窗口，进程内）
  - 生产环境 local_exempt 命中 → CRITICAL
  - 短时间鉴权失败激增 → WARNING
  - 暴露 get_auth_metrics() 供守护进程/dashboard 拉取

设计约束：
  - 零外部依赖（不 import FastAPI/uvicorn/数据库）
  - 线程安全（threading.Lock）
  - 所有计数仅内存，进程重启归零（历史数据靠审计日志）
  - 逃生口：SIQQIS_AUTH_MONITOR=false 关闭全部检测
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import defaultdict
from typing import Dict, Any, List, Tuple


_log = logging.getLogger("onetake.auth.monitor")

# ── 配置 ──────────────────────────────────────────────────────────────
_ENABLED = os.getenv("SIQQIS_AUTH_MONITOR", "true").strip().lower() not in (
    "false", "0", "no", "off",
)
_WINDOW_SECONDS = 60  # 滑动窗口宽度
_FAIL_THRESHOLD_PER_MIN = int(os.getenv("SIQQIS_AUTH_FAIL_THRESHOLD", "10"))
_IS_PROD = (os.getenv("ENVIRONMENT") or "").strip().lower() in ("production", "prod")

# ── 事件类型 ──────────────────────────────────────────────────────────
EVENT_LOCAL_EXEMPT = "local_exempt"       # 本地豁免命中
EVENT_AUTH_SUCCESS = "auth_success"       # JWT/session 认证成功
EVENT_AUTH_FAIL = "auth_fail"             # 有凭证但认证失败
EVENT_ANONYMOUS = "anonymous"             # 无凭证（正常未登录）
EVENT_SUPER_ADMIN = "super_admin"         # super_admin 访问


class _SlidingWindowCounter:
    """线程安全的滑动窗口计数器。"""

    def __init__(self, window_s: int = _WINDOW_SECONDS):
        self._window_s = window_s
        self._lock = threading.Lock()
        # {event_type: [(timestamp, ip_or_key), ...]}
        self._events: Dict[str, List[Tuple[float, str]]] = defaultdict(list)

    def record(self, event_type: str, key: str = "") -> None:
        now = time.time()
        with self._lock:
            self._events[event_type].append((now, key))
            self._prune_locked(now)

    def count(self, event_type: str) -> int:
        now = time.time()
        with self._lock:
            self._prune_locked(now)
            return len(self._events.get(event_type, []))

    def snapshot(self) -> Dict[str, int]:
        now = time.time()
        with self._lock:
            self._prune_locked(now)
            return {k: len(v) for k, v in self._events.items() if v}

    def _prune_locked(self, now: float) -> None:
        cutoff = now - self._window_s
        for event_type in list(self._events.keys()):
            events = self._events[event_type]
            while events and events[0][0] < cutoff:
                events.pop(0)
            if not events:
                del self._events[event_type]


# ── 全局实例 ──────────────────────────────────────────────────────────
_counter = _SlidingWindowCounter()
_alert_lock = threading.Lock()
_last_alert_at: Dict[str, float] = {}
_ALERT_COOLDOWN_S = 300  # 同类告警 5 分钟内不重复


def _should_alert(alert_key: str) -> bool:
    """冷却期去重：同类告警 5 分钟内只发一次。"""
    now = time.time()
    with _alert_lock:
        last = _last_alert_at.get(alert_key, 0)
        if now - last < _ALERT_COOLDOWN_S:
            return False
        _last_alert_at[alert_key] = now
        return True


# ── 公开接口 ──────────────────────────────────────────────────────────

def record_auth_event(
    event_type: str,
    *,
    ip: str = "",
    user_id: str = "",
    auth_mode: str = "",
    path: str = "",
) -> None:
    """记录一次鉴权事件，触发异常检测。

    由 auth/middleware.py 的 _audit_auth_decision 调用。
    """
    if not _ENABLED:
        return

    key = ip or user_id or "-"
    _counter.record(event_type, key)

    # ── 规则 1: 生产环境私网豁免 → CRITICAL（回环豁免 v2 后永开，不告警）──
    if event_type == EVENT_LOCAL_EXEMPT and _IS_PROD:
        # ADR-0221 v2: 回环地址（127.0.0.1/::1）豁免是安全的，仅私网 IP 豁免需告警
        _is_loopback_ip = ip in ("127.0.0.1", "::1", "localhost", "0.0.0.0") if ip else False
        if not _is_loopback_ip:
            if _should_alert("local_exempt_prod"):
                _log.critical(
                    "[AUTH_MONITOR] 生产环境私网豁免命中（非回环）！"
                    "ip=%s user=%s path=%s auth_mode=%s — "
                    "检查 AUTH_LOCAL_EXEMPT / ENVIRONMENT 配置是否漂移。"
                    "（回环豁免由 AUTH_LOOPBACK_EXEMPT 永开，不触发此告警）",
                    ip, user_id, path, auth_mode,
                )

    # ── 规则 2: 鉴权失败激增 → WARNING ──
    elif event_type == EVENT_AUTH_FAIL:
        fail_count = _counter.count(EVENT_AUTH_FAIL)
        if fail_count >= _FAIL_THRESHOLD_PER_MIN:
            if _should_alert("auth_fail_spike"):
                _log.warning(
                    "[AUTH_MONITOR] 鉴权失败 %d 次/%ds（阈值 %d）。"
                    "可能存在暴力破解或 token 过期风暴。",
                    fail_count, _WINDOW_SECONDS, _FAIL_THRESHOLD_PER_MIN,
                )

    # ── 规则 3: super_admin 远程访问 → INFO ──
    elif event_type == EVENT_SUPER_ADMIN:
        if ip and ip not in ("127.0.0.1", "localhost", "::1", "0.0.0.0"):
            if _should_alert(f"super_admin_remote_{ip}"):
                _log.info(
                    "[AUTH_MONITOR] super_admin 远程访问 ip=%s user=%s path=%s",
                    ip, user_id, path,
                )


def get_auth_metrics() -> Dict[str, Any]:
    """返回当前滑动窗口鉴权指标快照。

    供守护进程 / /api/internal/auth_metrics 端点调用。
    """
    snapshot = _counter.snapshot()
    return {
        "enabled": _ENABLED,
        "is_production": _IS_PROD,
        "window_seconds": _WINDOW_SECONDS,
        "fail_threshold_per_min": _FAIL_THRESHOLD_PER_MIN,
        "events": {
            "local_exempt": snapshot.get(EVENT_LOCAL_EXEMPT, 0),
            "auth_success": snapshot.get(EVENT_AUTH_SUCCESS, 0),
            "auth_fail": snapshot.get(EVENT_AUTH_FAIL, 0),
            "anonymous": snapshot.get(EVENT_ANONYMOUS, 0),
            "super_admin": snapshot.get(EVENT_SUPER_ADMIN, 0),
        },
        "alerts": {
            "local_exempt_prod_active": (
                _IS_PROD and snapshot.get(EVENT_LOCAL_EXEMPT, 0) > 0
            ),
            "auth_fail_spike_active": (
                snapshot.get(EVENT_AUTH_FAIL, 0) >= _FAIL_THRESHOLD_PER_MIN
            ),
        },
        "timestamp": time.time(),
    }
