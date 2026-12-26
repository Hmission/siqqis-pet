"""
Audio Synthesizer Agent.
Synthesizes voice narration, dialogue, background music, and sound effects.
"""

from typing import Dict, Any
from pathlib import Path
from core.agent import BaseAgent, AgentStatus
from core.message import ContentType
from data.asset_manager import get_asset_manager


class AudioSynthesizerAgent(BaseAgent):
    """
    Audio Synthesizer Agent.
    
    Synthesizes audio tracks: narration, dialogue, BGM, sound effects.
    In Mock mode, creates placeholder audio files.
    """
    
    def __init__(self):
        """Initialize the audio synthesizer agent."""
        super().__init__(
            agent_name="AudioSynthesizerAgent",
            version="1.0.0"
        )
        self.asset_manager = get_asset_manager()
    
    async def execute(self, task_context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute audio synthesis.
        
        Expected task_context:
        {
            "storyboard": {...},  # For dialogue and narration text
            "pipeline_id": "...",
            ...
        }
        
        Args:
            task_context: Context containing storyboard data
            
        Returns:
            Dictionary containing audio file paths
        """
        self._set_status(AgentStatus.RUNNING)
        
        try:
            storyboard = task_context.get("storyboard", {})
            scenes = storyboard.get("scenes", [])
            
            # Extract dialogue and narration
            narration_text = []
            dialogue_text = []
            
            for scene in scenes:
                dialogue = scene.get("dialogue", "")
                if dialogue:
                    if "旁白" in dialogue or "（旁白）" in dialogue:
                        narration_text.append(dialogue)
                    else:
                        dialogue_text.append(dialogue)
            
            # Generate audio tracks (Mock)
            audio_assets = {
                "narration": self._generate_audio("narration", narration_text, task_context),
                "dialogue": self._generate_audio("dialogue", dialogue_text, task_context),
                "bgm": self._generate_audio("bgm", [], task_context),
                "sound_effects": self._generate_audio("sound_effects", [], task_context)
            }
            
            result = {
                "audio_assets": audio_assets,
                "content_type": ContentType.AUDIO.value,
                "source_agent_id": self.agent_id,
                "execution_metadata": {
                    "status": "success",
                    "tracks_generated": len([a for a in audio_assets.values() if a])
                }
            }
            
            self._set_status(AgentStatus.IDLE)
            return result
            
        except Exception as e:
            self._set_status(AgentStatus.ERROR)
            return {
                "error": str(e),
                "content_type": ContentType.AUDIO.value,
                "source_agent_id": self.agent_id,
                "execution_metadata": {
                    "status": "error"
                }
            }
    
    def _generate_audio(
        self,
        audio_type: str,
        text_list: list,
        context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Generate audio track (Mock implementation).
        
        Args:
            audio_type: Type of audio (narration, dialogue, bgm, sound_effects)
            text_list: List of text to synthesize (if applicable)
            context: Execution context
            
        Returns:
            Asset information dictionary
        """
        # Calculate duration (Mock: 10 seconds default, or based on text)
        duration = 10.0
        if text_list:
            # Estimate: ~3 words per second
            total_words = sum(len(text.split()) for text in text_list)
            duration = max(5.0, total_words / 3.0)
        
        # Create placeholder audio file
        temp_path = Path(f"temp_audio_{audio_type}.wav")
        
        # Try to create a simple audio file
        try:
            import wave
            import struct
            import math
            
            sample_rate = 44100
            duration_samples = int(sample_rate * duration)
            
            # Generate a simple tone (for Mock)
            frequency = 440 if audio_type == "bgm" else 220  # A4 or A3
            with wave.open(str(temp_path), 'w') as wav_file:
                wav_file.setnchannels(1)  # Mono
                wav_file.setsampwidth(2)  # 16-bit
                wav_file.setframerate(sample_rate)
                
                # Generate sine wave (very quiet for Mock)
                for i in range(duration_samples):
                    value = int(32767 * 0.01 * math.sin(2 * math.pi * frequency * i / sample_rate))
                    wav_file.writeframes(struct.pack('<h', value))
        except ImportError:
            # wave module not available - create empty file
            temp_path.write_bytes(b'')
        
        # Save to asset manager
        asset_info = self.asset_manager.save_asset(
            asset_type="audio",
            content=str(temp_path),
            metadata={
                "agent_id": self.agent_id,
                "pipeline_id": context.get("pipeline_id"),
                "audio_type": audio_type,
                "duration": duration,
                "format": "wav",
                "sample_rate": 44100,
                "mock": True
            },
            project_id=context.get("project_id"),
            step_id=context.get("step_id")
        )
        
        # Clean up
        if temp_path.exists():
            temp_path.unlink()
        
        return asset_info
    
    async def self_quality_check(self, output: Dict[str, Any]) -> Dict[str, Any]:
        """Self-quality check for audio synthesis."""
        try:
            audio_assets = output.get("audio_assets", {})
            
            if not audio_assets:
                return {
                    "score": 0.0,
                    "passed": False,
                    "details": {"error": "No audio assets generated"},
                    "recommendations": ["Audio synthesis failed"]
                }
            
            # Check if all required tracks exist
            required_tracks = ["narration", "dialogue", "bgm"]
            valid_count = 0
            for track_type in required_tracks:
                track_asset = audio_assets.get(track_type, {})
                if track_asset and track_asset.get("absolute_path"):
                    valid_count += 1
            
            score = valid_count / len(required_tracks)
            passed = score >= 0.7
            
            return {
                "score": round(score, 3),
                "passed": passed,
                "details": {
                    "total_tracks": len(audio_assets),
                    "valid_tracks": valid_count
                },
                "recommendations": [] if passed else ["Some audio tracks may be missing"]
            }
            
        except Exception as e:
            return {
                "score": 0.0,
                "passed": False,
                "details": {"error": str(e)},
                "recommendations": ["Quality check failed"]
            }
