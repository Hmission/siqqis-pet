"""
Agent Message data model - Communication protocol between agents.
Uses Pydantic for data validation and serialization.
"""

from pydantic import BaseModel, Field
from typing import Dict, Any, Optional
from datetime import datetime
from enum import Enum
import uuid


class ContentType(str, Enum):
    """Types of content that can be passed between agents."""
    SCRIPT = "Script"
    STORYBOARD = "Storyboard"
    CHARACTER = "Character"
    IMAGE = "Image"
    VIDEO = "Video"
    AUDIO = "Audio"
    METADATA = "Metadata"
    CONTROL = "Control"


class AgentMessage(BaseModel):
    """
    Message structure for communication between agents.
    
    This is the standard protocol for data exchange in the pipeline.
    All agents communicate using this message format.
    """
    
    message_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Unique identifier for this message"
    )
    
    source_agent_id: str = Field(
        ...,
        description="ID of the agent that created this message"
    )
    
    target_agent_id: Optional[str] = Field(
        None,
        description="ID of the target agent (None for broadcast)"
    )
    
    content_type: ContentType = Field(
        ...,
        description="Type of content in the payload"
    )
    
    payload: Dict[str, Any] = Field(
        ...,
        description="Actual data payload of the message"
    )
    
    timestamp: datetime = Field(
        default_factory=datetime.now,
        description="Timestamp when the message was created"
    )
    
    quality_metrics: Dict[str, Any] = Field(
        default_factory=dict,
        description="Quality metrics and scores for this message"
    )
    
    metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Additional metadata about the message"
    )
    
    class Config:
        """Pydantic configuration."""
        use_enum_values = True
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert message to dictionary."""
        return self.dict()
    
    def to_json(self) -> str:
        """Convert message to JSON string."""
        return self.json()
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AgentMessage":
        """Create message from dictionary."""
        return cls(**data)
    
    def __repr__(self) -> str:
        """String representation of the message."""
        return (
            f"<AgentMessage(id={self.message_id[:8]}..., "
            f"type={self.content_type}, "
            f"from={self.source_agent_id[:8]}..., "
            f"to={self.target_agent_id[:8] + '...' if self.target_agent_id else 'None'})>"
        )
