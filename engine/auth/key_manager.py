"""
密钥管理器（使用环境变量+加密存储）
"""

import os
import secrets
import base64
from pathlib import Path
from typing import Optional
from cryptography.fernet import Fernet


class KeyManager:
    """密钥管理器（使用环境变量+加密存储）"""
    
    def __init__(self):
        self.key_file = Path("config/master_key.enc")
        self.env_key_name = "SIQQIS_MASTER_KEY"
        self.master_key = self._load_or_generate_key()
    
    def _load_or_generate_key(self) -> bytes:
        """加载或生成主密钥"""
        # 1. 优先从环境变量读取
        env_key = os.getenv(self.env_key_name)
        if env_key:
            try:
                return base64.b64decode(env_key)
            except Exception:
                pass
        
        # 2. 如果环境变量不存在，从加密文件读取
        if self.key_file.exists():
            encryption_key = self._get_encryption_key()
            cipher = Fernet(encryption_key)
            encrypted_data = self.key_file.read_bytes()
            try:
                return cipher.decrypt(encrypted_data)
            except Exception:
                # 解密失败，生成新密钥
                pass
        
        # 3. 如果都不存在，生成新密钥
        new_key = secrets.token_bytes(32)
        self._save_key(new_key)
        print(f"[安全] 已生成主密钥")
        print(f"[安全] 请设置环境变量: {self.env_key_name}={base64.b64encode(new_key).decode()}")
        return new_key
    
    def _get_encryption_key(self) -> bytes:
        """获取用于加密主密钥的密钥（Fernet 格式）"""
        # 1. 优先从环境变量读取
        encryption_key_env = os.getenv("SIQQIS_ENCRYPTION_KEY")
        if encryption_key_env:
            try:
                # 尝试直接使用（已经是 Fernet 格式）
                Fernet(encryption_key_env.encode())
                return encryption_key_env.encode()
            except Exception:
                pass
        
        # 2. 从文件读取
        key_file = Path("config/encryption_key.txt")
        if key_file.exists():
            try:
                key = key_file.read_bytes()
                Fernet(key)  # 验证格式
                return key
            except Exception:
                pass
        
        # 3. 生成新密钥并保存
        new_key = Fernet.generate_key()
        key_file.parent.mkdir(parents=True, exist_ok=True)
        key_file.write_bytes(new_key)
        try:
            key_file.chmod(0o600)
        except Exception:
            pass
        return new_key
    
    def _save_key(self, key: bytes):
        """保存加密后的密钥"""
        encryption_key = self._get_encryption_key()
        cipher = Fernet(encryption_key)
        encrypted_key = cipher.encrypt(key)
        self.key_file.write_bytes(encrypted_key)
        self.key_file.chmod(0o600)
    
    def get_master_key(self) -> bytes:
        """获取主密钥"""
        return self.master_key
