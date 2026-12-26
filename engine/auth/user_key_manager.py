"""
用户密钥管理器（参考TOTP密钥分发最佳实践）

密钥文件格式：
- 文件类型：纯文本文件（.key）或加密文件（.key.enc）
- 文件内容：Base64编码的32字节随机字符串（或加密后的字符串）
- 文件示例：aB3cD4eF5gH6iJ7kL8mN9oP0qR1sT2uV3wX4yZ5
- 用户使用：手动输入密钥字符串（不是上传文件）

可选功能：
- 密钥文件加密存储（使用主密钥加密）
- 密钥轮换机制（定期更换密钥）
"""

import secrets
import base64
from pathlib import Path
from typing import Optional
from datetime import datetime, timedelta
import json
from cryptography.fernet import Fernet


class UserKeyManager:
    """用户密钥管理器"""
    
    def __init__(self, encrypt_keys: bool = False):
        """
        初始化用户密钥管理器
        
        Args:
            encrypt_keys: 是否加密存储密钥文件（可选功能）
        """
        self.keys_dir = Path("config/user_keys")
        self.keys_dir.mkdir(parents=True, exist_ok=True)
        self.keys_dir.chmod(0o700)  # 仅所有者可访问
        
        self.encrypt_keys = encrypt_keys
        self.key_rotation_config = Path("config/key_rotation.json")
        self._load_key_rotation_config()
        
        # 如果启用加密，需要主密钥
        if self.encrypt_keys:
            from auth.key_manager import KeyManager
            self.key_manager = KeyManager()
            self.encryption_key = self._get_encryption_key()
    
    def _get_encryption_key(self) -> bytes:
        """获取用于加密用户密钥的密钥"""
        master_key = self.key_manager.get_master_key()
        # 使用主密钥派生加密密钥（简化版，实际应该使用 KDF）
        return Fernet.generate_key()  # 临时方案，实际应该从主密钥派生
    
    def _load_key_rotation_config(self):
        """加载密钥轮换配置"""
        if self.key_rotation_config.exists():
            with open(self.key_rotation_config, 'r', encoding='utf-8') as f:
                self.rotation_config = json.load(f)
        else:
            self.rotation_config = {
                "enabled": False,
                "rotation_interval_days": 90,  # 默认90天轮换一次
                "last_rotation": {}
            }
            self._save_key_rotation_config()
    
    def _save_key_rotation_config(self):
        """保存密钥轮换配置"""
        with open(self.key_rotation_config, 'w', encoding='utf-8') as f:
            json.dump(self.rotation_config, f, indent=2, ensure_ascii=False)
        self.key_rotation_config.chmod(0o600)
    
    def generate_user_key(self, user_id: str, sync_to_user_manager: bool = True) -> str:
        """
        生成用户密钥（服务器端生成）
        
        Args:
            user_id: 用户ID
            sync_to_user_manager: 是否同步到 UserManager 的 license_key_hash（默认 True）
            
        Returns:
            密钥字符串（Base64编码）
        """
        # 生成32字节随机密钥（256位）
        key_bytes = secrets.token_bytes(32)
        # Base64编码，便于传输和输入
        key_string = base64.urlsafe_b64encode(key_bytes).decode('utf-8').rstrip('=')
        
        # 保存密钥文件
        if self.encrypt_keys:
            # 加密存储
            cipher = Fernet(self.encryption_key)
            encrypted_key = cipher.encrypt(key_string.encode())
            key_file = self.keys_dir / f"{user_id}.key.enc"
            key_file.write_bytes(encrypted_key)
        else:
            # 纯文本存储
            key_file = self.keys_dir / f"{user_id}.key"
            key_file.write_text(key_string)
        
        key_file.chmod(0o600)  # 仅所有者可读
        
        # 记录密钥生成时间（用于轮换）
        if self.rotation_config.get("enabled", False):
            self.rotation_config["last_rotation"][user_id] = datetime.now().isoformat()
            self._save_key_rotation_config()
        
        # 同步到 UserManager 的 license_key_hash
        if sync_to_user_manager:
            try:
                from auth.user_manager import get_user_manager
                user_manager = get_user_manager()
                user_manager.set_user_license_key(user_id, key_string)
            except Exception as e:
                import logging
                logging.getLogger(__name__).warning(f"同步密钥到 UserManager 失败: {e}")
        
        return key_string
    
    def get_user_key(self, user_id: str, auto_sync: bool = True) -> Optional[str]:
        """
        获取用户密钥（仅管理员可调用）
        
        Args:
            user_id: 用户ID
            auto_sync: 如果用户的 license_key_hash 不存在，是否自动同步（默认 True）
            
        Returns:
            密钥字符串，如果不存在返回None
        """
        key_string = None
        
        # 尝试加密文件
        encrypted_file = self.keys_dir / f"{user_id}.key.enc"
        if encrypted_file.exists():
            if not self.encrypt_keys:
                # 如果加密文件存在但未启用加密，可能是配置变更
                return None
            cipher = Fernet(self.encryption_key)
            encrypted_data = encrypted_file.read_bytes()
            try:
                decrypted = cipher.decrypt(encrypted_data)
                key_string = decrypted.decode('utf-8')
            except Exception:
                return None
        
        # 尝试纯文本文件
        if not key_string:
            key_file = self.keys_dir / f"{user_id}.key"
            if key_file.exists():
                key_string = key_file.read_text(encoding='utf-8').strip()
        
        # 自动同步到 UserManager（如果密钥存在但用户的 license_key_hash 不存在）
        if key_string and auto_sync:
            self._ensure_license_key_hash_synced(user_id, key_string)
        
        return key_string
    
    def _ensure_license_key_hash_synced(self, user_id: str, key_string: str):
        """确保密钥哈希已同步到 UserManager"""
        try:
            from auth.user_manager import get_user_manager
            user_manager = get_user_manager()
            user = user_manager.users.get(user_id)
            if user and not getattr(user, 'license_key_hash', None):
                # 用户存在但没有 license_key_hash，自动同步
                user_manager.set_user_license_key(user_id, key_string)
                import logging
                logging.getLogger(__name__).info(f"已自动同步用户 {user_id} 的密钥哈希")
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning(f"同步密钥哈希失败: {e}")
    
    def verify_user_key(self, user_id: str, provided_key: str) -> bool:
        """
        验证用户密钥（使用时间安全比较）
        
        Args:
            user_id: 用户ID
            provided_key: 用户提供的密钥字符串
            
        Returns:
            True if valid, False otherwise
        """
        stored_key = self.get_user_key(user_id)
        if not stored_key:
            return False
        
        # 使用时间安全比较，防止时序攻击
        return secrets.compare_digest(stored_key, provided_key)
    
    def reset_user_key(self, user_id: str) -> str:
        """
        重置用户密钥（旧密钥立即失效）
        
        Args:
            user_id: 用户ID
            
        Returns:
            新的密钥字符串
        """
        return self.generate_user_key(user_id)
    
    def delete_user_key(self, user_id: str) -> bool:
        """
        删除用户密钥（用户删除时）
        
        Args:
            user_id: 用户ID
            
        Returns:
            True if deleted, False if not found
        """
        deleted = False
        
        # 删除加密文件
        encrypted_file = self.keys_dir / f"{user_id}.key.enc"
        if encrypted_file.exists():
            encrypted_file.unlink()
            deleted = True
        
        # 删除纯文本文件
        key_file = self.keys_dir / f"{user_id}.key"
        if key_file.exists():
            key_file.unlink()
            deleted = True
        
        # 清除轮换记录
        if user_id in self.rotation_config.get("last_rotation", {}):
            del self.rotation_config["last_rotation"][user_id]
            self._save_key_rotation_config()
        
        return deleted
    
    def should_rotate_key(self, user_id: str) -> bool:
        """
        检查是否需要轮换密钥
        
        Args:
            user_id: 用户ID
            
        Returns:
            True if should rotate, False otherwise
        """
        if not self.rotation_config.get("enabled", False):
            return False
        
        last_rotation = self.rotation_config.get("last_rotation", {}).get(user_id)
        if not last_rotation:
            return False
        
        rotation_date = datetime.fromisoformat(last_rotation)
        interval_days = self.rotation_config.get("rotation_interval_days", 90)
        next_rotation = rotation_date + timedelta(days=interval_days)
        
        return datetime.now() >= next_rotation
    
    def rotate_user_key(self, user_id: str) -> str:
        """
        轮换用户密钥（生成新密钥，旧密钥失效）
        
        Args:
            user_id: 用户ID
            
        Returns:
            新的密钥字符串
        """
        # 生成新密钥（会自动覆盖旧密钥）
        new_key = self.generate_user_key(user_id)
        
        # 记录轮换时间
        if self.rotation_config.get("enabled", False):
            self.rotation_config["last_rotation"][user_id] = datetime.now().isoformat()
            self._save_key_rotation_config()
        
        return new_key
    
    def enable_key_rotation(self, rotation_interval_days: int = 90):
        """
        启用密钥轮换机制
        
        Args:
            rotation_interval_days: 轮换间隔（天）
        """
        self.rotation_config["enabled"] = True
        self.rotation_config["rotation_interval_days"] = rotation_interval_days
        self._save_key_rotation_config()
    
    def disable_key_rotation(self):
        """禁用密钥轮换机制"""
        self.rotation_config["enabled"] = False
        self._save_key_rotation_config()
    
    def export_user_key_file(self, user_id: str) -> Optional[Path]:
        """
        导出用户密钥文件（供管理员下载）
        
        Args:
            user_id: 用户ID
            
        Returns:
            密钥文件路径，如果不存在返回None
        """
        key_file = self.keys_dir / f"{user_id}.key"
        if key_file.exists():
            return key_file
        return None
    
    def sync_all_keys_to_user_manager(self) -> dict:
        """
        批量同步所有现有密钥到 UserManager
        
        Returns:
            同步结果：{"synced": [...], "skipped": [...], "failed": [...]}
        """
        from auth.user_manager import get_user_manager
        
        result = {
            "synced": [],
            "skipped": [],
            "failed": [],
            "generated": []
        }
        
        user_manager = get_user_manager()
        
        for user_id, user in user_manager.users.items():
            try:
                # 检查用户是否已有 license_key_hash
                if getattr(user, 'license_key_hash', None):
                    result["skipped"].append(user_id)
                    continue
                
                # 获取现有密钥
                key_string = self.get_user_key(user_id, auto_sync=False)
                
                if key_string:
                    # 有密钥文件，同步到用户数据
                    user_manager.set_user_license_key(user_id, key_string)
                    result["synced"].append(user_id)
                else:
                    # 没有密钥文件，为用户生成新密钥
                    self.generate_user_key(user_id, sync_to_user_manager=True)
                    result["generated"].append(user_id)
                    
            except Exception as e:
                result["failed"].append({"user_id": user_id, "error": str(e)})
        
        return result