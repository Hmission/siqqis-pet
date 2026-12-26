"""
智能体编排引擎数据模型
定义Agent和AgentCluster的Pydantic模型
"""

from pydantic import BaseModel, Field
from typing import Dict, Any, List, Optional
from enum import Enum


class AgentType(str, Enum):
    """智能体类型枚举"""
    LLM = "llm"  # 大语言模型智能体
    QUALITY_CHECK = "quality_check"  # 质检智能体
    IMAGE_GENERATOR = "image_generator"  # 图像生成智能体
    VIDEO_COMPOSER = "video_composer"  # 视频合成智能体
    AUDIO_SYNTHESIZER = "audio_synthesizer"  # 音频合成智能体
    CUSTOM = "custom"  # 自定义智能体


class Agent(BaseModel):
    """
    智能体数据模型
    
    用于定义单个智能体的配置信息
    """
    agent_id: str = Field(..., description="智能体唯一标识符")
    agent_name: str = Field(..., description="智能体名称")
    agent_type: AgentType = Field(..., description="智能体类型")
    config: Dict[str, Any] = Field(default_factory=dict, description="智能体配置参数字典")
    version: str = Field(default="1.0.0", description="智能体版本")
    
    class Config:
        use_enum_values = True


class AgentReference(BaseModel):
    """
    智能体引用模型
    
    用于在集群中引用智能体，支持别名（A, AA, B, BB等）
    """
    alias: str = Field(..., description="智能体别名（如A, AA, B, BB）")
    agent_id: str = Field(..., description="引用的智能体ID")
    order: int = Field(..., description="执行顺序（从0开始）")


class AgentCluster(BaseModel):
    """
    智能体集群数据模型
    
    定义一组按顺序执行的智能体，支持A、AA、B、BB四个智能体的引用
    """
    cluster_id: str = Field(..., description="集群唯一标识符")
    cluster_name: str = Field(..., description="集群名称")
    description: Optional[str] = Field(None, description="集群描述")
    
    # 智能体引用列表，按执行顺序排列
    agents: List[AgentReference] = Field(..., description="智能体引用列表，按执行顺序")
    
    # 智能体定义字典，key为agent_id，value为Agent配置
    agent_definitions: Dict[str, Agent] = Field(
        default_factory=dict,
        description="集群中所有智能体的定义"
    )
    
    def get_agent_by_alias(self, alias: str) -> Optional[Agent]:
        """
        根据别名获取智能体定义
        
        Args:
            alias: 智能体别名（如A, AA, B, BB）
            
        Returns:
            Agent对象，如果不存在则返回None
        """
        for agent_ref in self.agents:
            if agent_ref.alias == alias:
                return self.agent_definitions.get(agent_ref.agent_id)
        return None
    
    def get_execution_order(self) -> List[AgentReference]:
        """
        获取按执行顺序排列的智能体引用列表
        
        Returns:
            按order字段排序的AgentReference列表
        """
        return sorted(self.agents, key=lambda x: x.order)
    
    class Config:
        use_enum_values = True
