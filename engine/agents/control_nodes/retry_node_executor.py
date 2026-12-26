"""
retry_node 执行器

修改前置条件：retry_node 已在 flow_control.py 中注册（L132），本文件新建执行器
约束：RetrySignal 由 workflow_flatten_execution.py 捕获，不在此文件处理
       RetrySignal 定义迁移至 services/execution_signals.py (解耦 agents→services 反向依赖)
"""
import asyncio
from typing import Any, Dict

# 向后兼容 re-export: 旧代码 `from agents.control_nodes.retry_node_executor import RetrySignal` 仍有效
from services.execution_signals import RetrySignal


class RetryNodeExecutor:
    """retry_node 执行器：读取配置，管理重试计数，抛出 RetrySignal"""

    async def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        node_config = input_data.get("config", {})
        target_node_id = node_config.get("target_node_id", "")
        if not target_node_id:
            target_node_id = input_data.get("target_node_id", "")
        max_retries = int(node_config.get("max_retries", 3))
        retry_delay_seconds = float(node_config.get("retry_delay_seconds", 0))

        if not target_node_id:
            return {"status": "error", "message": "target_node_id 未配置"}

        # 从 input_data 读取重试计数（由执行引擎在上一次 RetrySignal 后写入）
        retry_key = "_retry_count"
        current_count = input_data.get(retry_key, 0)

        if current_count >= max_retries:
            return {
                "status": "max_retries_exceeded",
                "retry_count": current_count,
                "max_retries": max_retries,
                "target_node_id": target_node_id,
            }

        if retry_delay_seconds > 0:
            await asyncio.sleep(retry_delay_seconds)

        raise RetrySignal(target_node_id=target_node_id, retry_count=current_count + 1)
