"""
Base Agent class - The 'Constitution' of the OneTake VACE system.
All agents must inherit from this abstract base class.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional
from enum import Enum
import uuid


class AgentStatus(Enum):
    """Agent running status enumeration."""
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"
    ERROR = "error"
    EVOLVING = "evolving"


class BaseAgent(ABC):
    """
    Abstract base class for all agents in the OneTake VACE system.
    
    This is the 'constitution' - every agent must follow this interface.
    Each agent is an independent, self-evolving module that can:
    - Execute tasks asynchronously
    - Perform self-quality checks
    - Report its own metadata
    """
    
    def __init__(
        self,
        agent_name: str,
        version: str = "1.0.0",
        agent_id: Optional[str] = None
    ):
        """
        Initialize the base agent.
        
        Args:
            agent_name: Human-readable name of the agent
            version: Version string of the agent
            agent_id: Unique identifier (auto-generated if not provided)
        """
        self.agent_id = agent_id or str(uuid.uuid4())
        self.agent_name = agent_name
        self.version = version
        self.status = AgentStatus.IDLE
    
    @abstractmethod
    async def execute(self, task_context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Core execution logic of the agent.
        
        This is where the agent performs its primary function.
        Must be implemented by all subclasses.
        
        Args:
            task_context: Dictionary containing task information, input data,
                         and context from previous agents in the pipeline.
                         
        Returns:
            Dictionary containing the agent's output. Should include:
            - The main result/payload
            - Metadata about the execution
            - Any intermediate data for downstream agents
        """
        pass
    
    @abstractmethod
    async def self_quality_check(self, output: Dict[str, Any]) -> Dict[str, Any]:
        """
        Self-quality check performed by the agent on its own output.
        
        This is the agent's internal quality assurance mechanism.
        Must be implemented by all subclasses.
        
        Args:
            output: The output dictionary from execute() method
            
        Returns:
            Dictionary containing quality check results:
            - score: float (0.0 to 1.0) - Quality score
            - passed: bool - Whether the quality threshold is met
            - details: dict - Detailed quality metrics and feedback
            - recommendations: list - Suggestions for improvement if needed
        """
        pass
    
    def get_agent_info(self) -> Dict[str, Any]:
        """
        Get agent metadata information.
        
        Returns:
            Dictionary containing agent metadata:
            - agent_id: Unique identifier
            - agent_name: Human-readable name
            - version: Version string
            - status: Current running status
            - capabilities: List of agent capabilities (optional)
        """
        return {
            "agent_id": self.agent_id,
            "agent_name": self.agent_name,
            "version": self.version,
            "status": self.status.value,
        }
    
    def _set_status(self, status: AgentStatus):
        """Internal method to update agent status."""
        self.status = status
    
    def __repr__(self) -> str:
        """String representation of the agent."""
        return f"<{self.__class__.__name__}(id={self.agent_id[:8]}..., name={self.agent_name}, status={self.status.value})>"
