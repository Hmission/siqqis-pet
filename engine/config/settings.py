"""
Configuration settings management.
Loads configuration from environment variables and config files.
"""

import os
from pathlib import Path
from typing import Dict, Any, Optional
import json


class Config:
    """Configuration manager."""
    
    def __init__(self, config_file: Optional[str] = None):
        """
        Initialize configuration.
        
        Args:
            config_file: Optional path to config file
        """
        # 优先级：.env.development > .env.production > .env
        from utils.env_bootstrap import bootstrap
        bootstrap(verbose=False)
        
        # Load config file if provided
        self.config_data: Dict[str, Any] = {}
        if config_file and Path(config_file).exists():
            with open(config_file, 'r', encoding='utf-8') as f:
                self.config_data = json.load(f)
    
    def get(self, key: str, default: Any = None) -> Any:
        """
        Get configuration value.
        Priority: environment variable > config file > default
        
        Args:
            key: Configuration key (supports dot notation, e.g., "api.openai.key")
            default: Default value if not found
            
        Returns:
            Configuration value
        """
        # Try environment variable first
        env_value = os.getenv(key.upper().replace('.', '_'))
        if env_value is not None:
            return env_value
        
        # Try config file
        if '.' in key:
            keys = key.split('.')
            value = self.config_data
            for k in keys:
                if isinstance(value, dict):
                    value = value.get(k)
                    if value is None:
                        break
                else:
                    value = None
                    break
            if value is not None:
                return value
        else:
            if key in self.config_data:
                return self.config_data[key]
        
        # Return default
        return default
    
    def get_api_key(self, service: str) -> Optional[str]:
        """
        Get API key for a service.
        
        Args:
            service: Service name (e.g., "openai", "anthropic")
            
        Returns:
            API key or None
        """
        # Try multiple possible keys
        possible_keys = [
            f"{service.upper()}_API_KEY",
            f"{service}_api_key",
            f"api.{service}.key",
            f"api.{service}.api_key"
        ]
        
        for key in possible_keys:
            value = self.get(key)
            if value:
                return value
        
        return None
    
    def get_api_endpoint(self, service: str, default: Optional[str] = None) -> Optional[str]:
        """
        Get API endpoint for a service.
        
        Args:
            service: Service name
            default: Default endpoint
            
        Returns:
            API endpoint or default
        """
        return self.get(
            f"api.{service}.endpoint",
            default
        )
    
    def get_bool(self, key: str, default: bool = False) -> bool:
        """Get boolean configuration value."""
        value = self.get(key, default)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.lower() in ('true', '1', 'yes', 'on')
        return bool(value)
    
    def get_int(self, key: str, default: int = 0) -> int:
        """Get integer configuration value."""
        value = self.get(key, default)
        try:
            return int(value)
        except (ValueError, TypeError):
            return default
    
    def get_float(self, key: str, default: float = 0.0) -> float:
        """Get float configuration value."""
        value = self.get(key, default)
        try:
            return float(value)
        except (ValueError, TypeError):
            return default


# Global config instance
_config_instance: Optional[Config] = None


def get_config(config_file: Optional[str] = None) -> Config:
    """Get global config instance."""
    global _config_instance
    if _config_instance is None:
        _config_instance = Config(config_file)
    return _config_instance
