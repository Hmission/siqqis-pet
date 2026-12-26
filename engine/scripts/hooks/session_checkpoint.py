"""Return hook: 自动保存 session checkpoint（W5b 接线）。
每次 return 时自动调用 session_manager.checkpoint() 保存路由状态+git状态快照。
Token 开销: 0（仅写文件，不注入上下文）。
"""


def session_checkpoint_hook(ctx: dict) -> dict | None:
    """保存 session checkpoint，降级静默。"""
    try:
        from scripts.session.session_manager import SessionManager

        sm = SessionManager()
        result = sm.checkpoint()
        return {"checkpoint_id": result.get("checkpoint_id")}
    except Exception as e:
        return {"error": str(e)[:100]}
