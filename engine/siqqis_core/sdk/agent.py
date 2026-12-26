"""SIQQIS_CORE SDK AgentHandle — route→exec→return 闭环的上下文管理器"""

from __future__ import annotations

from typing import Any

from siqqis_core.sdk.router import route, return_activation


class AgentHandle:
    """AgentHandle — route→exec→return 闭环上下文管理器

    用法：
        with AgentHandle("nv-yao", "分析当前状态") as handle:
            aid = handle.activation_id
            # 在 activation 上下文中执行业务逻辑
            # with 块退出时自动 return_activation
    """

    def __init__(
        self,
        agent_id: str,
        context: str,
        session_id: str | None = None,
    ):
        self.agent_id = agent_id
        self.context = context
        self.session_id = session_id
        self.activation_id: str | None = None
        self._entered = False

    def __enter__(self) -> "AgentHandle":
        self._entered = True
        result = route(self.agent_id, self.context, self.session_id)
        if not result.ok:
            raise RuntimeError(
                f"route 失败: agent={self.agent_id}, "
                f"error={result.error_code}: {result.error_message}"
            )
        self.activation_id = result.activation_id
        return self

    def __exit__(self, exc_type: type, exc_val: Exception, exc_tb: Any) -> bool:
        if self.activation_id:
            status = "failed" if exc_type is not None else "done"
            return_activation(self.activation_id, status, self.session_id)
        self.activation_id = None
        # 不吞异常
        return False
