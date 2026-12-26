"""
Dummy Storyboard Agent - Prototype implementation for testing.
This agent simulates storyboard generation from a script.
"""

import json
import random
from typing import Dict, Any
from core.agent import BaseAgent, AgentStatus
from core.message import ContentType


class DummyStoryboardAgent(BaseAgent):
    """
    A prototype storyboard generation agent.
    
    This agent takes a script as input and generates a structured
    storyboard JSON output. Used for testing the agent framework.
    """
    
    def __init__(self):
        """Initialize the dummy storyboard agent."""
        super().__init__(
            agent_name="DummyStoryboardAgent",
            version="0.1.0"
        )
    
    async def execute(self, task_context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute storyboard generation (simulated).
        
        Args:
            task_context: Should contain 'script' key with the input script text
            
        Returns:
            Dictionary containing the generated storyboard structure
        """
        self._set_status(AgentStatus.RUNNING)
        
        try:
            # Extract script from context
            script = task_context.get("script", "")
            
            # Simulate storyboard generation
            # This is the structured JSON we discussed (cafe scene example)
            storyboard = {
                "scenes": [
                    {
                        "scene_id": 1,
                        "description": "咖啡馆内景，早晨阳光透过窗户",
                        "shot_type": "wide",
                        "duration_seconds": 5,
                        "camera_angle": "eye_level",
                        "lighting": "warm_morning",
                        "characters": ["主角"],
                        "dialogue": "（旁白）这是一个普通的早晨...",
                        "visual_elements": {
                            "setting": "现代咖啡馆",
                            "props": ["咖啡杯", "笔记本电脑", "窗户"],
                            "mood": "宁静、温暖"
                        }
                    },
                    {
                        "scene_id": 2,
                        "description": "主角坐在窗边，看着窗外",
                        "shot_type": "medium",
                        "duration_seconds": 3,
                        "camera_angle": "eye_level",
                        "lighting": "warm_morning",
                        "characters": ["主角"],
                        "dialogue": "",
                        "visual_elements": {
                            "setting": "咖啡馆窗边座位",
                            "props": ["咖啡杯"],
                            "mood": "沉思、期待"
                        }
                    },
                    {
                        "scene_id": 3,
                        "description": "主角拿起手机，查看消息",
                        "shot_type": "close_up",
                        "duration_seconds": 2,
                        "camera_angle": "over_shoulder",
                        "lighting": "warm_morning",
                        "characters": ["主角"],
                        "dialogue": "",
                        "visual_elements": {
                            "setting": "咖啡馆",
                            "props": ["手机", "咖啡杯"],
                            "mood": "紧张、期待"
                        }
                    }
                ],
                "metadata": {
                    "total_scenes": 3,
                    "total_duration_seconds": 10,
                    "generated_by": self.agent_name,
                    "version": self.version
                }
            }
            
            result = {
                "storyboard": storyboard,
                "content_type": ContentType.STORYBOARD.value,
                "source_agent_id": self.agent_id,
                "execution_metadata": {
                    "status": "success",
                    "processing_time_ms": random.randint(100, 500)
                }
            }
            
            self._set_status(AgentStatus.IDLE)
            return result
            
        except Exception as e:
            self._set_status(AgentStatus.ERROR)
            return {
                "error": str(e),
                "content_type": ContentType.STORYBOARD.value,
                "source_agent_id": self.agent_id,
                "execution_metadata": {
                    "status": "error"
                }
            }
    
    async def self_quality_check(self, output: Dict[str, Any]) -> Dict[str, Any]:
        """
        Perform self-quality check on the generated storyboard.
        
        Args:
            output: The output dictionary from execute() method
            
        Returns:
            Quality check results with score and passed flag
        """
        try:
            # Check if output contains storyboard data
            storyboard = output.get("storyboard", {})
            scenes = storyboard.get("scenes", [])
            
            # Basic validation: check if scenes exist
            has_scenes = len(scenes) > 0
            
            # Check if each scene has required fields
            scenes_valid = True
            required_fields = ["scene_id", "description", "shot_type", "duration_seconds"]
            
            for scene in scenes:
                for field in required_fields:
                    if field not in scene:
                        scenes_valid = False
                        break
                if not scenes_valid:
                    break
            
            # Calculate quality score (random between 0.8-1.0 as requested)
            base_score = 0.8
            random_boost = random.uniform(0.0, 0.2)
            score = base_score + random_boost
            
            # Adjust score based on validation
            if not has_scenes:
                score = 0.0
            elif not scenes_valid:
                score *= 0.7
            
            # Quality threshold
            quality_threshold = 0.7
            passed = score >= quality_threshold
            
            # Generate detailed metrics
            details = {
                "has_scenes": has_scenes,
                "scene_count": len(scenes),
                "scenes_valid": scenes_valid,
                "validation_checks": {
                    "structure_check": has_scenes,
                    "field_completeness": scenes_valid
                }
            }
            
            recommendations = []
            if not passed:
                recommendations.append("Storyboard structure needs improvement")
            if not scenes_valid:
                recommendations.append("Some scenes are missing required fields")
            
            return {
                "score": round(score, 3),
                "passed": passed,
                "details": details,
                "recommendations": recommendations,
                "threshold": quality_threshold
            }
            
        except Exception as e:
            return {
                "score": 0.0,
                "passed": False,
                "details": {"error": str(e)},
                "recommendations": ["Quality check failed due to error"],
                "threshold": 0.7
            }
