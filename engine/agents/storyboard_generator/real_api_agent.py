"""
Real API Storyboard Agent.
Uses real LLM API to generate storyboards with fallback to Mock.
"""

import time
from typing import Dict, Any
from core.agent import BaseAgent, AgentStatus
from core.message import ContentType
from config.settings import get_config
from agents.storyboard_generator.api_client import StoryboardAPIClient
from agents.prototype.dummy_storyboard_agent import DummyStoryboardAgent

import logging
logger = logging.getLogger(__name__)


class RealAPIStoryboardAgent(BaseAgent):
    """
    Real API Storyboard Agent.
    
    Uses real LLM API (OpenAI/Anthropic) to generate storyboards.
    Falls back to Mock agent if API fails.
    """
    
    def __init__(self):
        """Initialize the real API storyboard agent."""
        super().__init__(
            agent_name="RealAPIStoryboardAgent",
            version="1.0.0"
        )
        
        self.config = get_config()
        self.use_real_api = self.config.get_bool("agents.storyboard.use_real_api", False)
        self.fallback_to_mock = self.config.get_bool("agents.storyboard.fallback_to_mock", True)
        self.provider = self.config.get("agents.storyboard.provider", "openai")
        
        # Initialize API client if using real API
        self.api_client: StoryboardAPIClient = None
        if self.use_real_api:
            try:
                self.api_client = StoryboardAPIClient(provider=self.provider)
            except Exception as e:
                logger.error(f"Failed to initialize API client: {e}")
                if not self.fallback_to_mock:
                    raise
        
        # Initialize Mock agent for fallback
        self.mock_agent = DummyStoryboardAgent() if self.fallback_to_mock else None
        
        # Statistics
        self.stats = {
            "api_calls": 0,
            "api_successes": 0,
            "api_failures": 0,
            "fallback_to_mock": 0
        }
    
    async def execute(self, task_context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute storyboard generation.
        
        Args:
            task_context: Should contain 'script' key with input script
            
        Returns:
            Dictionary containing generated storyboard
        """
        self._set_status(AgentStatus.RUNNING)
        
        script = task_context.get("script", "")
        if not script:
            self._set_status(AgentStatus.ERROR)
            return {
                "error": "No script provided",
                "content_type": ContentType.STORYBOARD.value,
                "source_agent_id": self.agent_id,
                "execution_metadata": {"status": "error"}
            }
        
        # Try real API if enabled
        if self.use_real_api and self.api_client:
            try:
                start_time = time.time()
                storyboard = await self.api_client.generate_storyboard(script)
                execution_time = (time.time() - start_time) * 1000  # ms
                
                self.stats["api_calls"] += 1
                self.stats["api_successes"] += 1
                
                # Add metadata
                storyboard["metadata"] = {
                    "total_scenes": len(storyboard.get("scenes", [])),
                    "total_duration_seconds": sum(
                        scene.get("duration_seconds", 0)
                        for scene in storyboard.get("scenes", [])
                    ),
                    "generated_by": self.agent_name,
                    "version": self.version,
                    "api_provider": self.provider,
                    "execution_time_ms": execution_time,
                    "api_used": True
                }
                
                result = {
                    "storyboard": storyboard,
                    "content_type": ContentType.STORYBOARD.value,
                    "source_agent_id": self.agent_id,
                    "execution_metadata": {
                        "status": "success",
                        "api_used": True,
                        "provider": self.provider,
                        "processing_time_ms": execution_time
                    }
                }
                
                self._set_status(AgentStatus.IDLE)
                return result
                
            except Exception as e:
                self.stats["api_failures"] += 1
                error_msg = str(e)
                
                # Fallback to Mock if enabled
                if self.fallback_to_mock and self.mock_agent:
                    logger.error(f"API call failed, falling back to Mock: {error_msg}")
                    self.stats["fallback_to_mock"] += 1
                    
                    # Use Mock agent
                    mock_result = await self.mock_agent.execute(task_context)
                    
                    # Add fallback metadata
                    mock_result["execution_metadata"]["api_used"] = False
                    mock_result["execution_metadata"]["fallback_reason"] = error_msg
                    mock_result["execution_metadata"]["fallback_to_mock"] = True
                    
                    self._set_status(AgentStatus.IDLE)
                    return mock_result
                else:
                    # No fallback, return error
                    self._set_status(AgentStatus.ERROR)
                    return {
                        "error": error_msg,
                        "content_type": ContentType.STORYBOARD.value,
                        "source_agent_id": self.agent_id,
                        "execution_metadata": {
                            "status": "error",
                            "api_used": True,
                            "api_failed": True
                        }
                    }
        
        # Use Mock agent if real API not enabled
        if self.mock_agent:
            result = await self.mock_agent.execute(task_context)
            result["execution_metadata"]["api_used"] = False
            result["execution_metadata"]["mock_used"] = True
            self._set_status(AgentStatus.IDLE)
            return result
        
        # No agent available
        self._set_status(AgentStatus.ERROR)
        return {
            "error": "No storyboard agent available",
            "content_type": ContentType.STORYBOARD.value,
            "source_agent_id": self.agent_id,
            "execution_metadata": {"status": "error"}
        }
    
    async def self_quality_check(self, output: Dict[str, Any]) -> Dict[str, Any]:
        """
        Self-quality check for storyboard generation.
        
        Args:
            output: Output from execute() method
            
        Returns:
            Quality check results
        """
        try:
            storyboard = output.get("storyboard", {})
            scenes = storyboard.get("scenes", [])
            
            if not scenes:
                return {
                    "score": 0.0,
                    "passed": False,
                    "details": {"error": "No scenes generated"},
                    "recommendations": ["Ensure storyboard contains scenes"]
                }
            
            # Check scene quality
            valid_scenes = 0
            total_duration = 0
            
            for scene in scenes:
                required_fields = ["scene_id", "description", "shot_type", "duration_seconds"]
                if all(field in scene for field in required_fields):
                    valid_scenes += 1
                    total_duration += scene.get("duration_seconds", 0)
            
            score = valid_scenes / len(scenes) if scenes else 0.0
            
            # Bonus for API usage
            if output.get("execution_metadata", {}).get("api_used"):
                score = min(1.0, score * 1.1)  # 10% bonus
            
            passed = score >= 0.7
            
            return {
                "score": round(score, 3),
                "passed": passed,
                "details": {
                    "total_scenes": len(scenes),
                    "valid_scenes": valid_scenes,
                    "total_duration": total_duration,
                    "api_used": output.get("execution_metadata", {}).get("api_used", False)
                },
                "recommendations": [] if passed else ["Some scenes may be missing required fields"]
            }
            
        except Exception as e:
            return {
                "score": 0.0,
                "passed": False,
                "details": {"error": str(e)},
                "recommendations": ["Quality check failed"]
            }
    
    def get_stats(self) -> Dict[str, Any]:
        """Get agent statistics."""
        return {
            **self.stats,
            "use_real_api": self.use_real_api,
            "provider": self.provider if self.use_real_api else None
        }
