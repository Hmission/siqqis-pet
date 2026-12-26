"""Return hook: 聚合全链路 LLM 用量（ModelGateway + MoE + Shadow）。
每次 return 时统计所有 LLM 调用量，包括本地模型和远端模型。
Token 开销: 0（纯本地文件读取，不注入上下文）。
"""

import json
from pathlib import Path

_DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"


def model_usage_audit_hook(ctx: dict) -> dict | None:
    """聚合全链路 LLM 用量：ModelGateway + MoE + Shadow。"""
    total_calls = 0
    errors = 0
    by_task_type: dict = {}

    try:
        from scripts.model.model_gateway import ModelGateway

        gw = ModelGateway()
        report = gw.usage_report()
        if report.get("ok"):
            total_calls += report.get("total_calls", 0)
            errors += report.get("errors", 0)
            for k, v in report.get("by_task_type", {}).items():
                by_task_type[k] = by_task_type.get(k, 0) + v
    except Exception:
        pass

    moe_log = _DATA_DIR / "moe_execution_log.jsonl"
    if moe_log.exists():
        try:
            for line in moe_log.read_text(encoding="utf-8", errors="replace").strip().split("\n"):
                if not line.strip():
                    continue
                entry = json.loads(line)
                total_calls += 1
                tt = entry.get("task_type", "moe_unknown")
                by_task_type[tt] = by_task_type.get(tt, 0) + 1
                if entry.get("outcome") == "error":
                    errors += 1
        except Exception:
            pass

    shadow_log = _DATA_DIR / "shadow_learning_log.jsonl"
    if shadow_log.exists():
        try:
            for line in shadow_log.read_text(encoding="utf-8", errors="replace").strip().split("\n"):
                if not line.strip():
                    continue
                total_calls += 2
                by_task_type["shadow_learning"] = by_task_type.get("shadow_learning", 0) + 2
        except Exception:
            pass

    return {
        "total_calls": total_calls,
        "errors": errors,
        "by_task_type": by_task_type,
    }
