"""Return hook: MoE 执行统计（Phase 4 闭环监控）。

每次 return 时读取 moe_execution_log.jsonl + shadow_learning_log.jsonl，
输出本轮 MoE 架构核心 KPI：本地成功率（moe_execution_log）、历史字段 opus_intervened 占比、token 节省量。
Token 开销: 0（纯本地文件读取，不注入上下文）。
"""


def moe_stats_hook(ctx: dict) -> dict | None:
    """聚合 MoE 执行日志，输出核心 KPI。"""
    try:
        from services.moe_logger import get_moe_logger

        moe = get_moe_logger()
        moe_summary = moe.summary(last_n=0)

        shadow_summary = {}
        try:
            from services.shadow_learner import get_shadow_learner

            shadow = get_shadow_learner()
            shadow_summary = shadow.report(last_n=0)
        except Exception:
            pass

        result = {
            "moe_calls": moe_summary.get("total", 0),
            "local_success_rate": moe_summary.get("local_success_rate", 0),
            "opus_intervention_rate": moe_summary.get("opus_intervention_rate", 0),
            "tokens_saved": moe_summary.get("total_tokens_saved", 0),
            "retries": moe_summary.get("total_retries", 0),
        }

        if shadow_summary.get("total", 0) > 0:
            result["shadow"] = {
                "total": shadow_summary["total"],
                "local_success_rate": shadow_summary.get("local_success_rate", 0),
            }

        return result
    except Exception:
        return None
