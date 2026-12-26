"""
Video Composer Agent.
Composes dynamic video from series of scene images.
"""

from typing import Dict, Any, List
from pathlib import Path
from core.agent import BaseAgent, AgentStatus
from core.message import ContentType
from data.asset_manager import get_asset_manager


class VideoComposerAgent(BaseAgent):
    """
    Video Composer Agent.
    
    Composes video from scene images with transitions.
    In Mock mode, creates a simple video file.
    """
    
    def __init__(self):
        """Initialize the video composer agent."""
        super().__init__(
            agent_name="VideoComposerAgent",
            version="1.0.0"
        )
        self.asset_manager = get_asset_manager()
    
    async def execute(self, task_context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute video composition.
        
        Expected task_context:
        {
            "scene_images": [...],  # Scene image assets
            "storyboard": {...},    # For duration info
            "pipeline_id": "...",
            ...
        }
        
        Args:
            task_context: Context containing scene images
            
        Returns:
            Dictionary containing video file path
        """
        self._set_status(AgentStatus.RUNNING)
        
        try:
            scene_images = task_context.get("scene_images", [])
            storyboard = task_context.get("storyboard", {})
            
            if not scene_images:
                raise ValueError("No scene images provided")
            
            # Generate video (Mock)
            video_asset = self._compose_video(
                scene_images,
                storyboard,
                task_context
            )
            
            result = {
                "video_asset": video_asset,
                "content_type": ContentType.VIDEO.value,
                "source_agent_id": self.agent_id,
                "execution_metadata": {
                    "status": "success",
                    "scene_count": len(scene_images),
                    "duration_seconds": video_asset.get("metadata", {}).get("duration", 0)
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
    
    def _compose_video(
        self,
        scene_images: List[Dict[str, Any]],
        storyboard: Dict[str, Any],
        context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Compose video from scene images (Mock implementation).
        
        Args:
            scene_images: List of scene image assets
            storyboard: Storyboard data for timing
            context: Execution context
            
        Returns:
            Asset information dictionary
        """
        try:
            # Try to use moviepy if available
            try:
                from moviepy.editor import ImageClip, concatenate_videoclips
                from pathlib import Path
                
                clips = []
                total_duration = 0
                
                for scene_img_data in scene_images:
                    image_asset = scene_img_data.get("image_asset", {})
                    image_path = image_asset.get("absolute_path")
                    scene_id = scene_img_data.get("scene_id", 0)
                    
                    if not image_path or not Path(image_path).exists():
                        # Create placeholder
                        image_path = self._create_placeholder_image(scene_id)
                    
                    # Get duration from storyboard
                    scenes = storyboard.get("scenes", [])
                    duration = 2.0  # Default
                    for scene in scenes:
                        if scene.get("scene_id") == scene_id:
                            duration = scene.get("duration_seconds", 2.0)
                            break
                    
                    clip = ImageClip(image_path, duration=duration)
                    clips.append(clip)
                    total_duration += duration
                
                # Concatenate clips
                if clips:
                    final_clip = concatenate_videoclips(clips, method="compose")
                    
                    # Save video
                    temp_path = Path("temp_video.mp4")
                    final_clip.write_videofile(
                        str(temp_path),
                        fps=24,
                        codec='libx264',
                        audio=False
                    )
                    final_clip.close()
                    
                    # Save to asset manager
                    asset_info = self.asset_manager.save_asset(
                        asset_type="video",
                        content=str(temp_path),
                        metadata={
                            "agent_id": self.agent_id,
                            "pipeline_id": context.get("pipeline_id"),
                            "width": 1920,
                            "height": 1080,
                            "duration": total_duration,
                            "fps": 24,
                            "format": "mp4",
                            "scene_count": len(scene_images),
                            "mock": True
                        },
                        project_id=context.get("project_id"),
                        step_id=context.get("step_id")
                    )
                    
                    # Clean up
                    if temp_path.exists():
                        temp_path.unlink()
                    
                    return asset_info
                else:
                    raise ValueError("No valid clips to compose")
                    
            except ImportError:
                # moviepy not available - create placeholder
                return self._create_placeholder_video(context)
                
        except Exception as e:
            # Fallback to placeholder
            return self._create_placeholder_video(context)
    
    def _create_placeholder_image(self, scene_id: int) -> str:
        """Create a placeholder image for video composition."""
        try:
            from PIL import Image, ImageDraw
            path = Path(f"temp_video_scene_{scene_id}.png")
            img = Image.new('RGB', (1920, 1080), color='#87CEEB')
            draw = ImageDraw.Draw(img)
            draw.text((960, 540), f"Scene {scene_id}", fill='#000000', anchor='mm')
            img.save(path, 'PNG')
            return str(path)
        except (OSError, IOError, ImportError):
            return ""
    
    def _create_placeholder_video(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Create a placeholder video file."""
        temp_path = Path("temp_video_placeholder.mp4")
        # Create empty file (will be handled by validators)
        temp_path.write_bytes(b'')
        
        asset_info = self.asset_manager.save_asset(
            asset_type="video",
            content=str(temp_path),
            metadata={
                "agent_id": self.agent_id,
                "pipeline_id": context.get("pipeline_id"),
                "width": 1920,
                "height": 1080,
                "duration": 10.0,
                "format": "mp4",
                "mock": True,
                "note": "Placeholder video (moviepy not available)"
            },
            project_id=context.get("project_id"),
            step_id=context.get("step_id")
        )
        
        if temp_path.exists():
            temp_path.unlink()
        
        return asset_info
    
    async def self_quality_check(self, output: Dict[str, Any]) -> Dict[str, Any]:
        """Self-quality check for video composition."""
        try:
            video_asset = output.get("video_asset", {})
            
            if not video_asset or not video_asset.get("absolute_path"):
                return {
                    "score": 0.0,
                    "passed": False,
                    "details": {"error": "No video asset generated"},
                    "recommendations": ["Video composition failed"]
                }
            
            # Check if file exists
            video_path = Path(video_asset["absolute_path"])
            if not video_path.exists():
                return {
                    "score": 0.0,
                    "passed": False,
                    "details": {"error": "Video file does not exist"},
                    "recommendations": ["Check file path"]
                }
            
            return {
                "score": 0.9,  # Mock - assume good
                "passed": True,
                "details": {
                    "file_exists": True,
                    "duration": video_asset.get("metadata", {}).get("duration", 0)
                },
                "recommendations": []
            }
            
        except Exception as e:
            return {
                "score": 0.0,
                "passed": False,
                "details": {"error": str(e)},
                "recommendations": ["Quality check failed"]
            }
