"""
Scene Image Generator Agent.
Generates scene images based on storyboard descriptions and character visuals.
"""

from typing import Dict, Any, List
from pathlib import Path
from core.agent import BaseAgent, AgentStatus
from core.message import ContentType
from data.asset_manager import get_asset_manager


class SceneImageGeneratorAgent(BaseAgent):
    """
    Scene Image Generator Agent.
    
    Generates scene images from storyboard descriptions and character visuals.
    In Mock mode, creates placeholder images.
    """
    
    def __init__(self):
        """Initialize the scene image generator agent."""
        super().__init__(
            agent_name="SceneImageGeneratorAgent",
            version="1.0.0"
        )
        self.asset_manager = get_asset_manager()
    
    async def execute(self, task_context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute scene image generation.
        
        Expected task_context:
        {
            "storyboard": {...},
            "characters": {...},  # Character assets from previous step
            "pipeline_id": "...",
            ...
        }
        
        Args:
            task_context: Context containing storyboard and character data
            
        Returns:
            Dictionary containing scene image paths
        """
        self._set_status(AgentStatus.RUNNING)
        
        try:
            storyboard = task_context.get("storyboard", {})
            scenes = storyboard.get("scenes", [])
            characters = task_context.get("characters", {})
            
            # Generate images for each scene
            scene_images = []
            for scene in scenes:
                scene_id = scene.get("scene_id", len(scene_images) + 1)
                scene_image = self._generate_scene_image(
                    scene,
                    characters,
                    task_context
                )
                scene_images.append({
                    "scene_id": scene_id,
                    "image_asset": scene_image
                })
            
            result = {
                "scene_images": scene_images,
                "content_type": ContentType.VIDEO.value,  # Scene images are for video
                "source_agent_id": self.agent_id,
                "execution_metadata": {
                    "status": "success",
                    "scene_count": len(scene_images)
                }
            }
            
            self._set_status(AgentStatus.IDLE)
            return result
            
        except Exception as e:
            self._set_status(AgentStatus.ERROR)
            return {
                "error": str(e),
                "content_type": ContentType.VIDEO.value,
                "source_agent_id": self.agent_id,
                "execution_metadata": {
                    "status": "error"
                }
            }
    
    def _generate_scene_image(
        self,
        scene: Dict[str, Any],
        characters: Dict[str, Any],
        context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Generate a scene image (Mock implementation).
        
        Args:
            scene: Scene data from storyboard
            characters: Character assets dictionary
            context: Execution context
            
        Returns:
            Asset information dictionary
        """
        try:
            from PIL import Image, ImageDraw
            import io
            
            # Create scene image
            width, height = 1920, 1080  # Full HD
            img = Image.new('RGB', (width, height), color='#87CEEB')  # Sky blue
            draw = ImageDraw.Draw(img)
            
            # Draw scene elements
            description = scene.get("description", "")
            shot_type = scene.get("shot_type", "medium")
            
            # Draw ground
            ground_y = int(height * 0.8)
            draw.rectangle(
                [0, ground_y, width, height],
                fill='#90EE90'  # Light green
            )
            
            # Draw scene description text
            try:
                text_y = 50
                draw.text(
                    (width // 2, text_y),
                    description[:50] if description else f"Scene {scene.get('scene_id', '?')}",
                    fill='#000000',
                    anchor='mt'
                )
            except (OSError, IOError):
                pass
            
            # Add shot type indicator
            shot_type_colors = {
                "wide": "#FFD700",
                "medium": "#FFA500",
                "close_up": "#FF6347"
            }
            indicator_color = shot_type_colors.get(shot_type, "#808080")
            draw.ellipse(
                [width - 100, 50, width - 50, 100],
                fill=indicator_color,
                outline='#000000',
                width=2
            )
            
            # Save to temporary location
            scene_id = scene.get("scene_id", "unknown")
            temp_path = Path(f"temp_scene_{scene_id}.png")
            img.save(temp_path, 'PNG')
            
            # Save to asset manager
            asset_info = self.asset_manager.save_asset(
                asset_type="image",
                content=str(temp_path),
                metadata={
                    "agent_id": self.agent_id,
                    "pipeline_id": context.get("pipeline_id"),
                    "scene_id": scene_id,
                    "width": width,
                    "height": height,
                    "format": "png",
                    "shot_type": shot_type,
                    "description": description,
                    "mock": True
                },
                project_id=context.get("project_id"),
                step_id=context.get("step_id")
            )
            
            # Clean up temp file
            if temp_path.exists():
                temp_path.unlink()
            
            return asset_info
            
        except ImportError:
            # PIL not available
            scene_id = scene.get("scene_id", "unknown")
            temp_path = Path(f"temp_scene_{scene_id}.dat")
            temp_path.write_bytes(b'')
            
            asset_info = self.asset_manager.save_asset(
                asset_type="image",
                content=str(temp_path),
                metadata={
                    "agent_id": self.agent_id,
                    "pipeline_id": context.get("pipeline_id"),
                    "scene_id": scene_id,
                    "width": 1920,
                    "height": 1080,
                    "format": "png",
                    "mock": True,
                    "note": "PIL not available, placeholder created"
                },
                project_id=context.get("project_id"),
                step_id=context.get("step_id")
            )
            
            if temp_path.exists():
                temp_path.unlink()
            
            return asset_info
    
    async def self_quality_check(self, output: Dict[str, Any]) -> Dict[str, Any]:
        """Self-quality check for scene image generation."""
        try:
            scene_images = output.get("scene_images", [])
            
            if not scene_images:
                return {
                    "score": 0.0,
                    "passed": False,
                    "details": {"error": "No scene images generated"},
                    "recommendations": ["Ensure storyboard contains scene data"]
                }
            
            # Check if all scenes have valid images
            valid_count = 0
            for scene_img in scene_images:
                asset_info = scene_img.get("image_asset", {})
                if asset_info and asset_info.get("absolute_path"):
                    valid_count += 1
            
            score = valid_count / len(scene_images) if scene_images else 0.0
            passed = score >= 0.8
            
            return {
                "score": round(score, 3),
                "passed": passed,
                "details": {
                    "total_scenes": len(scene_images),
                    "valid_images": valid_count
                },
                "recommendations": [] if passed else ["Some scene images may be invalid"]
            }
            
        except Exception as e:
            return {
                "score": 0.0,
                "passed": False,
                "details": {"error": str(e)},
                "recommendations": ["Quality check failed"]
            }
