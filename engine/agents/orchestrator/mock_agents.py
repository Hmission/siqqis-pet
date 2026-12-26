"""
模拟智能体实现
用于测试编排引擎，返回固定的成功结果和模拟数据
"""

from typing import Dict, Any
import asyncio
import uuid
from datetime import datetime

from core.agent import BaseAgent, AgentStatus
from .models import AgentType


class MockLLMAgent(BaseAgent):
    """
    模拟LLM智能体
    
    返回固定的成功结果和模拟数据，用于测试编排引擎
    """
    
    def __init__(self, agent_id: str, agent_name: str = "Mock LLM Agent"):
        """
        初始化模拟LLM智能体
        
        Args:
            agent_id: 智能体ID
            agent_name: 智能体名称
        """
        super().__init__(agent_name=agent_name, agent_id=agent_id)
        self.mock_output = {
            "content": f"这是来自 {agent_name} 的模拟输出",
            "tokens_used": 150,
            "model": "mock-llm-model",
            "timestamp": datetime.now().isoformat(),
        }
    
    async def execute(self, task_context: Dict[str, Any]) -> Dict[str, Any]:
        """
        执行模拟LLM任务
        
        Args:
            task_context: 任务上下文
            
        Returns:
            模拟的输出结果
        """
        # 模拟异步处理延迟
        await asyncio.sleep(0.1)
        
        # 从上下文获取输入
        task_input = task_context.get("task_input", {})
        previous_output = task_context.get("previous_output")
        
        # 构建输出
        output = {
            **self.mock_output,
            "agent_id": self.agent_id,
            "agent_name": self.agent_name,
            "input_received": task_input,
            "processed_at": datetime.now().isoformat(),
        }
        
        # 如果有上一个智能体的输出，添加到结果中
        if previous_output:
            output["previous_agent_output"] = previous_output
        
        # 根据agent_alias生成不同的模拟内容
        alias = task_context.get("agent_alias", "")
        if alias == "A":
            output["content"] = "这是智能体A生成的模拟分镜脚本：场景1-主角进入房间，场景2-主角发现线索"
        elif alias == "AA":
            output["content"] = "这是智能体AA优化的分镜脚本：增加了细节描述和镜头运动"
        elif alias == "B":
            output["content"] = "这是智能体B生成的场景描述：详细的场景布局和氛围设定"
        elif alias == "BB":
            output["content"] = "这是智能体BB优化的场景描述：增加了光影效果和色彩方案"
        
        return output
    
    async def self_quality_check(self, output: Dict[str, Any]) -> Dict[str, Any]:
        """
        执行自质检
        
        Args:
            output: 执行输出
            
        Returns:
            质检结果
        """
        # 模拟质检延迟
        await asyncio.sleep(0.05)
        
        # 返回固定的通过结果
        return {
            "score": 0.95,
            "passed": True,
            "details": {
                "content_length": len(str(output.get("content", ""))),
                "has_timestamp": "timestamp" in output,
                "agent_id_present": "agent_id" in output,
            },
            "recommendations": [],
            "checked_at": datetime.now().isoformat(),
        }


class MockQualityCheckAgent(BaseAgent):
    """
    模拟质检智能体
    
    返回固定的成功结果和模拟数据，用于测试编排引擎
    """
    
    def __init__(self, agent_id: str, agent_name: str = "Mock Quality Check Agent"):
        """
        初始化模拟质检智能体
        
        Args:
            agent_id: 智能体ID
            agent_name: 智能体名称
        """
        super().__init__(agent_name=agent_name, agent_id=agent_id)
    
    async def execute(self, task_context: Dict[str, Any]) -> Dict[str, Any]:
        """
        执行模拟质检任务
        
        Args:
            task_context: 任务上下文
            
        Returns:
            模拟的质检结果
        """
        # 模拟异步处理延迟
        await asyncio.sleep(0.1)
        
        # 从上下文获取上一个智能体的输出
        previous_output = task_context.get("previous_output", {})
        alias = task_context.get("agent_alias", "")
        
        # 构建质检输出
        output = {
            "agent_id": self.agent_id,
            "agent_name": self.agent_name,
            "checked_content": previous_output,
            "quality_score": 0.92,
            "passed": True,
            "issues_found": [],
            "checked_at": datetime.now().isoformat(),
        }
        
        # 根据agent_alias生成不同的质检结果
        if alias == "AA":
            output["quality_score"] = 0.88
            output["issues_found"] = ["建议增加更多细节描述"]
        elif alias == "BB":
            output["quality_score"] = 0.90
            output["issues_found"] = ["场景描述可以更具体"]
        
        return output
    
    async def self_quality_check(self, output: Dict[str, Any]) -> Dict[str, Any]:
        """
        执行自质检
        
        Args:
            output: 执行输出
            
        Returns:
            质检结果
        """
        # 模拟质检延迟
        await asyncio.sleep(0.05)
        
        # 返回固定的通过结果
        return {
            "score": 0.93,
            "passed": True,
            "details": {
                "has_quality_score": "quality_score" in output,
                "has_checked_content": "checked_content" in output,
                "issues_count": len(output.get("issues_found", [])),
            },
            "recommendations": [],
            "checked_at": datetime.now().isoformat(),
        }
