"""Wave 71 / Wave 69：return 写入 chain_log 的 extra.memory_arbitration 最小样本。

供 memory_bus.parse_chain_entry_arbitration 消费；字段与 tests/platform/test_memory_bus_arbitration.py 对齐。
"""

from __future__ import annotations


def build_memory_arbitration_extra(
    *,
    trace_id: str,
    session_id: str,
    activation_id: str | None,
    return_status: str,
    source: str,
) -> dict:
    """构造可复核的裁决元数据（非第二存储；仅随 return 链路落盘）。"""
    return {
        "precedence": 50,
        "stale_after": 86400,
        "supersedes": [],
        "producer": "agent_router_return",
        "wave_tag": "W71-F1",
        "trace_id": trace_id,
        "session_id": session_id,
        "activation_id": activation_id,
        "return_status": return_status,
        "source": source,
    }
