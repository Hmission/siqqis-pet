"""
License Key Storage Manager.
Stores plain text license keys for system management display.
"""

import json
from pathlib import Path
from typing import Optional, Dict
import os

from utils.storage_roots import get_auth_data_root


def _atomic_write_json(path: Path, payload: Dict[str, str]) -> None:
    temp_path = path.with_suffix(f"{path.suffix}.tmp")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(temp_path, 'w', encoding='utf-8') as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass


class LicenseKeyStorage:
    """Manages storage of plain text license keys."""
    
    def __init__(self, storage_path: str = "data/auth"):
        """
        Initialize license key storage.
        
        Args:
            storage_path: Path to store license keys
        """
        self.storage_path = Path(storage_path)
        self.storage_path.mkdir(parents=True, exist_ok=True)
        
        self.keys_file = self.storage_path / "license_keys.json"
        self._keys: Dict[str, str] = {}
        
        # Load existing keys
        self._load_keys()
    
    def _load_keys(self):
        """Load license keys from disk."""
        if self.keys_file.exists():
            try:
                with open(self.keys_file, 'r', encoding='utf-8') as f:
                    self._keys = json.load(f)
            except Exception:
                self._keys = {}
    
    def _save_keys(self):
        """Save license keys to disk."""
        _atomic_write_json(self.keys_file, self._keys)
    
    def set_key(self, user_id: str, license_key: str):
        """
        Store license key for a user.
        
        Args:
            user_id: User ID
            license_key: Plain text license key
        """
        self._keys[user_id] = license_key
        self._save_keys()
    
    def get_key(self, user_id: str) -> Optional[str]:
        """
        Get license key for a user.
        
        Args:
            user_id: User ID
            
        Returns:
            License key or None if not found
        """
        return self._keys.get(user_id)
    
    def delete_key(self, user_id: str):
        """
        Delete license key for a user.
        
        Args:
            user_id: User ID
        """
        if user_id in self._keys:
            del self._keys[user_id]
            self._save_keys()


# Global instance
_license_key_storage_instance = None


def get_license_key_storage() -> LicenseKeyStorage:
    """Get global license key storage instance."""
    global _license_key_storage_instance
    if _license_key_storage_instance is None:
        _license_key_storage_instance = LicenseKeyStorage(storage_path=str(get_auth_data_root()))
    return _license_key_storage_instance
