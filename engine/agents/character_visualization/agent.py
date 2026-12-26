"""
Character Visualization Agent.
Generates or matches character visual designs based on storyboard descriptions.
"""

from typing import Dict, Any
from pathlib import Path
from core.agent import BaseAgent, AgentStatus
from core.message import ContentType
from data.asset_manager import get_asset_manager


class CharacterVisualizationAgent(BaseAgent):
    """
    Character Visualization Agent.
    
    Generates character visual designs from storyboard character descriptions.
    In Mock mode, creates placeholder images.
    """
    
    def __init__(self):
        """Initialize the character visualization agent."""
        super().__init__(
            agent_name="CharacterVisualizationAgent",
            version="1.0.0"
        )
        self.asset_manager = get_asset_manager()
    
    async def execute(self, task_context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute character visualization.
        
        Expected task_context:
        {
            "storyboard": {...},  # Storyboard data
            "pipeline_id": "...",
            ...
        }
        
        Args:
            task_context: Context containing storyboard data
            
        Returns:
            Dictionary containing character image paths
        """
        self._set_status(AgentStatus.RUNNING)
        
        try:
            storyboard = task_context.get("storyboard", {})
            scenes = storyboard.get("scenes", [])
            
            # Extract unique characters from scenes
            characters = set()
            for scene in scenes:
                scene_characters = scene.get("characters", [])
                if isinstance(scene_characters, list):
                    characters.update(scene_characters)
                elif isinstance(scene_characters, str):
                    characters.add(scene_characters)
            
            # Generate character images (Mock)
            character_assets = {}
            for char_name in characters:
                if not char_name or char_name.strip() == "":
                    continue
                
                # Create placeholder image
                asset_info = self._generate_character_image(
                    char_name,
                    task_context
                )
                character_assets[char_name] = asset_info
            
            result = {
                "characters": character_assets,
                "content_type": ContentType.CHARACTER.value,
                "source_agent_id": self.agent_id,
                "execution_metadata": {
                    "status": "success",
                    "character_count": len(character_assets)
                }
            }
            
            self._set_status(AgentStatus.IDLE)
            return result
            
        except Exception as e:
            self._set_status(AgentStatus.ERROR)
            return {
                "error": str(e),
                "content_type": ContentType.CHARACTER.value,
                "source_agent_id": self.agent_id,
                "execution_metadata": {
                    "status": "error"
                }
            }
    
    def _generate_character_image(
        self,
        char_name: str,
        context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Generate a character image (Mock implementation).
        
        Args:
            char_name: Character name
            context: Execution context
            
        Returns:
            Asset information dictionary
        """
        # Create placeholder image
        try:
            from PIL import Image, ImageDraw, ImageFont
            import io
            
            # Create image
            width, height = 512, 512
            img = Image.new('RGB', (width, height), color='#f0f0f0')
            draw = ImageDraw.Draw(img)
            
            # Draw character placeholder
            # Simple rectangle with text
            margin = 20
            draw.rectangle(
                [margin, margin, width - margin, height - margin],
                fill='#e0e0e0',
                outline='#333333',
                width=2
            )
            
            # Add character name
            try:
                # Try to use default font
                font_size = 40
                draw.text(
                    (width // 2, height // 2),
                    char_name,
                    fill='#000000',
                    anchor='mm',
                    font=None  # Use default font
                )
            except (OSError, IOError):
                draw.text((width // 2, height // 2), char_name, fill='#000000', anchor='mm')
            
            # Save to temporary location
            temp_path = Path(f"temp_character_{char_name}.png")
            img.save(temp_path, 'PNG')
            
            # Save to asset manager
            asset_info = self.asset_manager.save_asset(
                asset_type="image",
                content=str(temp_path),
                metadata={
                    "agent_id": self.agent_id,
                    "pipeline_id": context.get("pipeline_id"),
                    "character_name": char_name,
                    "width": width,
                    "height": height,
                    "format": "png",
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
            # PIL not available - create empty placeholder
            temp_path = Path(f"temp_character_{char_name}.dat")
            temp_path.write_bytes(b'')
            
            asset_info = self.asset_manager.save_asset(
                asset_type="image",
                content=str(temp_path),
                metadata={
                    "agent_id": self.agent_id,
                    "pipeline_id": context.get("pipeline_id"),
                    "character_name": char_name,
                    "width": 512,
                    "height": 512,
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
        """
        Self-quality check for character visualization.
        
        Args:
            output: Output from execute() method
            
        Returns:
            Quality check results
        """
        try:
            characters = output.get("characters", {})
            
            if not characters:
                return {
                    "score": 0.0,
                    "passed": False,
                    "details": {"error": "No characters generated"},
                    "recommendations": ["Ensure storyboard contains character information"]
                }
            
            # Check if all characters have valid asset paths
            valid_count = 0
            for char_name, asset_info in characters.items():
                if asset_info and asset_info.get("absolute_path"):
                    valid_count += 1
            
            score = valid_count / len(characters) if characters else 0.0
            passed = score >= 0.8
            
            return {
                "score": round(score, 3),
                "passed": passed,
                "details": {
                    "total_characters": len(characters),
                    "valid_assets": valid_count
                },
                "recommendations": [] if passed else ["Some character assets may be invalid"]
            }
            
        except Exception as e:
            return {
                "score": 0.0,
                "passed": False,
                "details": {"error": str(e)},
                "recommendations": ["Quality check failed"]
            }
