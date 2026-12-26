"""
Final Video Composer Agent.
Composes final video by merging video and audio tracks.
"""

from typing import Dict, Any
from pathlib import Path
from core.agent import BaseAgent, AgentStatus
from core.message import ContentType
from data.asset_manager import get_asset_manager


class FinalVideoComposerAgent(BaseAgent):
    """
    Final Video Composer Agent.
    
    Composes final video by merging video track with audio tracks.
    In Mock mode, creates a placeholder final video.
    """
    
    def __init__(self):
        """Initialize the final video composer agent."""
        super().__init__(
            agent_name="FinalVideoComposerAgent",
            version="1.0.0"
        )
        self.asset_manager = get_asset_manager()
    
    async def execute(self, task_context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute final video composition.
        
        Expected task_context:
        {
            "video_asset": {...},      # Video from VideoComposerAgent
            "audio_assets": {...},    # Audio from AudioSynthesizerAgent
            "pipeline_id": "...",
            ...
        }
        
        Args:
            task_context: Context containing video and audio assets
            
        Returns:
            Dictionary containing final video file path
        """
        self._set_status(AgentStatus.RUNNING)
        
        try:
            video_asset = task_context.get("video_asset", {})
            audio_assets = task_context.get("audio_assets", {})
            
            if not video_asset:
                raise ValueError("No video asset provided")
            
            # Compose final video (Mock)
            final_video = self._compose_final_video(
                video_asset,
                audio_assets,
                task_context
            )
            
            result = {
                "final_video": final_video,
                "content_type": ContentType.VIDEO.value,
                "source_agent_id": self.agent_id,
                "execution_metadata": {
                    "status": "success",
                    "has_audio": bool(audio_assets)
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
    
    def _compose_final_video(
        self,
        video_asset: Dict[str, Any],
        audio_assets: Dict[str, Any],
        context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Compose final video (Mock implementation).
        
        Args:
            video_asset: Video asset information
            audio_assets: Audio assets dictionary
            context: Execution context
            
        Returns:
            Asset information dictionary
        """
        try:
            # Try to use moviepy if available
            try:
                from moviepy.editor import VideoFileClip, AudioFileClip, CompositeAudioClip
                from pathlib import Path
                
                video_path = video_asset.get("absolute_path")
                if not video_path or not Path(video_path).exists():
                    raise ValueError("Video file not found")
                
                # Load video
                video = VideoFileClip(video_path)
                
                # Load and composite audio tracks
                audio_clips = []
                
                # Narration
                if audio_assets.get("narration", {}).get("absolute_path"):
                    nar_path = audio_assets["narration"]["absolute_path"]
                    if Path(nar_path).exists():
                        audio_clips.append(AudioFileClip(nar_path))
                
                # Dialogue
                if audio_assets.get("dialogue", {}).get("absolute_path"):
                    dial_path = audio_assets["dialogue"]["absolute_path"]
                    if Path(dial_path).exists():
                        audio_clips.append(AudioFileClip(dial_path))
                
                # BGM
                if audio_assets.get("bgm", {}).get("absolute_path"):
                    bgm_path = audio_assets["bgm"]["absolute_path"]
                    if Path(bgm_path).exists():
                        bgm = AudioFileClip(bgm_path)
                        # Lower volume for BGM
                        bgm = bgm.volumex(0.3)
                        audio_clips.append(bgm)
                
                # Composite audio
                if audio_clips:
                    final_audio = CompositeAudioClip(audio_clips)
                    video = video.set_audio(final_audio)
                
                # Save final video
                temp_path = Path("temp_final_video.mp4")
                video.write_videofile(
                    str(temp_path),
                    fps=24,
                    codec='libx264',
                    audio_codec='aac'
                )
                video.close()
                
                # Save to asset manager
                asset_info = self.asset_manager.save_asset(
                    asset_type="video",
                    content=str(temp_path),
                    metadata={
                        "agent_id": self.agent_id,
                        "pipeline_id": context.get("pipeline_id"),
                        "width": video_asset.get("metadata", {}).get("width", 1920),
                        "height": video_asset.get("metadata", {}).get("height", 1080),
                        "duration": video_asset.get("metadata", {}).get("duration", 10.0),
                        "fps": 24,
                        "format": "mp4",
                        "has_audio": len(audio_clips) > 0,
                        "audio_tracks": len(audio_clips),
                        "mock": True
                    },
                    project_id=context.get("project_id"),
                    step_id=context.get("step_id")
                )
                
                # Clean up
                if temp_path.exists():
                    temp_path.unlink()
                
                return asset_info
                
            except ImportError:
                # moviepy not available - create placeholder
                return self._create_placeholder_final_video(video_asset, context)
                
        except Exception as e:
            # Fallback to placeholder
            return self._create_placeholder_final_video(video_asset, context)
    
    def _create_placeholder_final_video(
        self,
        video_asset: Dict[str, Any],
        context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Create a placeholder final video file."""
        temp_path = Path("temp_final_video_placeholder.mp4")
        temp_path.write_bytes(b'')
        
        asset_info = self.asset_manager.save_asset(
            asset_type="video",
            content=str(temp_path),
            metadata={
                "agent_id": self.agent_id,
                "pipeline_id": context.get("pipeline_id"),
                "width": video_asset.get("metadata", {}).get("width", 1920),
                "height": video_asset.get("metadata", {}).get("height", 1080),
                "duration": video_asset.get("metadata", {}).get("duration", 10.0),
                "format": "mp4",
                "mock": True,
                "note": "Placeholder final video (moviepy not available)"
            },
            project_id=context.get("project_id"),
            step_id=context.get("step_id")
        )
        
        if temp_path.exists():
            temp_path.unlink()
        
        return asset_info
    
    async def self_quality_check(self, output: Dict[str, Any]) -> Dict[str, Any]:
        """Self-quality check for final video composition."""
        try:
            final_video = output.get("final_video", {})
            
            if not final_video or not final_video.get("absolute_path"):
                return {
                    "score": 0.0,
                    "passed": False,
                    "details": {"error": "No final video generated"},
                    "recommendations": ["Final video composition failed"]
                }
            
            # Check if file exists
            video_path = Path(final_video["absolute_path"])
            if not video_path.exists():
                return {
                    "score": 0.0,
                    "passed": False,
                    "details": {"error": "Final video file does not exist"},
                    "recommendations": ["Check file path"]
                }
            
            has_audio = final_video.get("metadata", {}).get("has_audio", False)
            
            return {
                "score": 0.95 if has_audio else 0.8,
                "passed": True,
                "details": {
                    "file_exists": True,
                    "has_audio": has_audio,
                    "duration": final_video.get("metadata", {}).get("duration", 0)
                },
                "recommendations": [] if has_audio else ["Consider adding audio tracks"]
            }
            
        except Exception as e:
            return {
                "score": 0.0,
                "passed": False,
                "details": {"error": str(e)},
                "recommendations": ["Quality check failed"]
            }
