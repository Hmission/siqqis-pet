"""
OBS-METRICS-1: 运行时指标收集器。
内存计数器 + 定时快照写入 data/governance/runtime_metrics_history.jsonl。

指标项:
    api_requests_total, api_errors_total,
    api_latency_p50 / p95 / p99,
    llm_tokens_used, active_executions, queue_depth, memory_usage_mb

线程安全，全局单例。
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from utils.governance_metrics import append_runtime_metrics_record

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 路径
# ---------------------------------------------------------------------------
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_METRICS_HISTORY_FILE = _PROJECT_ROOT / "data" / "governance" / "runtime_metrics_history.jsonl"
_METRICS_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)

# 快照间隔（秒）
_SNAPSHOT_INTERVAL = int(os.getenv("METRICS_SNAPSHOT_INTERVAL", "60"))


# ---------------------------------------------------------------------------
# 百分位计算辅助
# ---------------------------------------------------------------------------
def _percentile(sorted_values: List[float], pct: float) -> float:
    """计算百分位数 (0~100)。sorted_values 必须已排序。"""
    if not sorted_values:
        return 0.0
    k = (len(sorted_values) - 1) * (pct / 100.0)
    f = int(k)
    c = f + 1
    if c >= len(sorted_values):
        return sorted_values[-1]
    return sorted_values[f] + (k - f) * (sorted_values[c] - sorted_values[f])


# ---------------------------------------------------------------------------
# RuntimeMetricsCollector
# ---------------------------------------------------------------------------
class RuntimeMetricsCollector:
    """运行时指标收集器 — 线程安全、全局单例。

    核心接口:
        record_request(module, status, latency_ms)  — 记录一次 API 请求
        record_llm_usage(provider, tokens)           — 记录 LLM Token 消耗
        snapshot() -> dict                           — 生成当前快照
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()

        # ── 计数器 ──
        self._api_requests_total: int = 0
        self._api_errors_total: int = 0
        self._llm_tokens_used: int = 0
        self._active_executions: int = 0
        self._queue_depth: int = 0

        # ── 延迟样本（滑动窗口，最近 1000 条） ──
        self._latency_samples: List[float] = []
        self._max_latency_samples: int = 1000

        # ── 按模块 / provider 细分 ──
        self._requests_by_module: Dict[str, int] = defaultdict(int)
        self._errors_by_module: Dict[str, int] = defaultdict(int)
        self._tokens_by_provider: Dict[str, int] = defaultdict(int)

        # ── 后台写快照线程 ──
        self._running = True
        self._timer_thread = threading.Thread(
            target=self._snapshot_loop, daemon=True, name="metrics-snapshot"
        )
        self._timer_thread.start()

    # ------------------------------------------------------------------
    # 公共方法
    # ------------------------------------------------------------------
    def record_request(
        self,
        module: str,
        status: str,
        latency_ms: float,
    ) -> None:
        """记录一次 API 请求。

        Args:
            module: 来源模块，如 "gateway", "pipeline"
            status: HTTP 状态码字符串或 "ok" / "error"
            latency_ms: 请求耗时（毫秒）
        """
        with self._lock:
            self._api_requests_total += 1
            self._requests_by_module[module] += 1
            if status.startswith(("4", "5")) or status == "error":
                self._api_errors_total += 1
                self._errors_by_module[module] += 1
            # 滑动窗口
            self._latency_samples.append(latency_ms)
            if len(self._latency_samples) > self._max_latency_samples:
                self._latency_samples = self._latency_samples[-self._max_latency_samples:]

    def record_llm_usage(self, provider: str, tokens: int) -> None:
        """记录一次 LLM Token 消耗。

        Args:
            provider: 供应商名，如 "openai", "deepseek"
            tokens: 本次消耗的 token 数
        """
        with self._lock:
            self._llm_tokens_used += tokens
            self._tokens_by_provider[provider] += tokens

    def set_active_executions(self, count: int) -> None:
        """设置当前活跃执行数。"""
        with self._lock:
            self._active_executions = count

    def set_queue_depth(self, depth: int) -> None:
        """设置当前队列深度。"""
        with self._lock:
            self._queue_depth = depth

    def snapshot(self) -> Dict[str, Any]:
        """生成当前指标快照。"""
        with self._lock:
            sorted_lat = sorted(self._latency_samples) if self._latency_samples else []
            mem_mb = self._get_memory_usage_mb()

            snap: Dict[str, Any] = {
                "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "kind": "runtime",
                "schema_version": 2,
                "source": "runtime_metrics_collector",
                "api_requests_total": self._api_requests_total,
                "api_errors_total": self._api_errors_total,
                "api_latency_p50": round(_percentile(sorted_lat, 50), 2),
                "api_latency_p95": round(_percentile(sorted_lat, 95), 2),
                "api_latency_p99": round(_percentile(sorted_lat, 99), 2),
                "llm_tokens_used": self._llm_tokens_used,
                "active_executions": self._active_executions,
                "queue_depth": self._queue_depth,
                "memory_usage_mb": mem_mb,
                "requests_by_module": dict(self._requests_by_module),
                "errors_by_module": dict(self._errors_by_module),
                "tokens_by_provider": dict(self._tokens_by_provider),
            }
            return snap

    def stop(self) -> None:
        """停止后台快照线程。"""
        self._running = False

    # ------------------------------------------------------------------
    # 私有方法
    # ------------------------------------------------------------------
    @staticmethod
    def _get_memory_usage_mb() -> float:
        """获取当前进程内存使用（MB）。"""
        try:
            import psutil  # type: ignore[import-untyped]

            proc = psutil.Process(os.getpid())
            return round(proc.memory_info().rss / (1024 * 1024), 2)
        except Exception:  # noqa: BLE001
            # psutil 不可用时回退：读 /proc 或返回 0
            try:
                import resource  # type: ignore[import-untyped]

                usage = resource.getrusage(resource.RUSAGE_SELF)
                return round(usage.ru_maxrss / 1024, 2)
            except Exception:  # noqa: BLE001
                return 0.0

    def _write_snapshot(self) -> None:
        """将快照追加写入 runtime_metrics_history.jsonl。"""
        try:
            snap = self.snapshot()
            append_runtime_metrics_record(snap)
        except OSError as exc:
            logger.warning("指标快照写入失败: %s", exc)

    def _snapshot_loop(self) -> None:
        """后台线程：每隔固定间隔写一次快照。"""
        while self._running:
            time.sleep(_SNAPSHOT_INTERVAL)
            if self._running:
                try:
                    self._write_snapshot()
                except Exception:  # noqa: BLE001
                    pass


# ---------------------------------------------------------------------------
# 全局单例
# ---------------------------------------------------------------------------
_instance: Optional[RuntimeMetricsCollector] = None
_instance_lock = threading.Lock()


def get_runtime_metrics() -> RuntimeMetricsCollector:
    """获取全局运行时指标收集器单例。"""
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = RuntimeMetricsCollector()
    return _instance
