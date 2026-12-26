"""
Project Context Management.
Provides project isolation and multi-tenant support.
"""

from typing import Optional, Dict, Any
from contextvars import ContextVar
import uuid


# Context variable for current project ID
_current_project_id: ContextVar[Optional[str]] = ContextVar('current_project_id', default=None)


class ProjectContext:
    """
    Project Context Manager.
    
    Manages project isolation and context.
    """
    
    @staticmethod
    def set_project_id(project_id: str):
        """
        Set current project ID in context.
        
        Args:
            project_id: Project ID
        """
        _current_project_id.set(project_id)
    
    @staticmethod
    def get_project_id() -> Optional[str]:
        """
        Get current project ID from context.
        
        Returns:
            Project ID or None
        """
        return _current_project_id.get()
    
    @staticmethod
    def ensure_project_id(project_id: Optional[str] = None) -> str:
        """
        Ensure a project ID exists, creating one if needed.
        
        Args:
            project_id: Optional project ID
            
        Returns:
            Project ID
        """
        if project_id:
            return project_id
        
        # Try to get from context
        context_id = _current_project_id.get()
        if context_id:
            return context_id
        
        # Generate new project ID
        new_id = f"project_{uuid.uuid4().hex[:8]}"
        _current_project_id.set(new_id)
        return new_id
    
    @staticmethod
    def clear_project_id():
        """Clear current project ID from context."""
        _current_project_id.set(None)


def get_project_id() -> Optional[str]:
    """Get current project ID."""
    return ProjectContext.get_project_id()


def set_project_id(project_id: str):
    """Set current project ID."""
    ProjectContext.set_project_id(project_id)


def ensure_project_id(project_id: Optional[str] = None) -> str:
    """Ensure a project ID exists."""
    return ProjectContext.ensure_project_id(project_id)
