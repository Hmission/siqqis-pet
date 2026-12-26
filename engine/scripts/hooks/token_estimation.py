"""Return hook: Session token 估算累加器（MoE v4）。

每次 return 累加 session_estimated_tokens（校准值 ~4.7K/轮）。
超过阈值时在输出中添加上下文压力信号。
Token 开销: 0（纯本地状态读写）。
"""

TOKENS_PER_RETURN = 4700
WARN_THRESHOLD = 100_000
HIGH_THRESHOLD = 150_000


def token_estimation_hook(ctx: dict) -> dict | None:
    """累加 session token 估算，返回压力信号。"""
    try:
        from scripts.agent.agent_router_state import read_state, write_state

        state = read_state()
        current = state.get("session_estimated_tokens", 0)
        updated = current + TOKENS_PER_RETURN
        state["session_estimated_tokens"] = updated
        write_state(state)

        result = {
            "session_estimated_tokens": updated,
            "tokens_per_return": TOKENS_PER_RETURN,
        }

        if updated >= HIGH_THRESHOLD:
            result["context_pressure"] = "high"
            result["recon_refresh_needed"] = True
        elif updated >= WARN_THRESHOLD:
            result["context_pressure"] = "moderate"
            result["recon_refresh_needed"] = True

        return result
    except Exception:
        return None
