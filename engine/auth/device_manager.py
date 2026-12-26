"""
设备绑定与审核机制
"""

import hmac
import hashlib
import json
from pathlib import Path
from typing import Optional, Dict, List
from datetime import datetime
from auth.key_manager import KeyManager


class DeviceManager:
    """设备管理器：设备指纹、白名单、审核请求"""
    
    def __init__(self):
        self.key_manager = KeyManager()
        self.device_whitelist_path = Path("config/device_whitelist.json")
        self.device_whitelist = self._load_device_whitelist()
    
    def _load_device_whitelist(self) -> Dict:
        """加载设备白名单"""
        if self.device_whitelist_path.exists():
            with open(self.device_whitelist_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        else:
            return {"devices": [], "pending_requests": []}
    
    def _save_device_whitelist(self):
        """保存设备白名单"""
        with open(self.device_whitelist_path, 'w', encoding='utf-8') as f:
            json.dump(self.device_whitelist, f, indent=2, ensure_ascii=False)
        self.device_whitelist_path.chmod(0o600)
    
    def generate_device_fingerprint(
        self,
        user_agent: str,
        screen_resolution: str,
        timezone: str,
        language: str
    ) -> str:
        """
        生成设备指纹
        
        Args:
            user_agent: 浏览器 User-Agent
            screen_resolution: 屏幕分辨率（如 "1920x1080"）
            timezone: 时区（如 "Asia/Shanghai"）
            language: 语言（如 "zh-CN"）
            
        Returns:
            设备指纹哈希（SHA256）
        """
        device_info = {
            "user_agent": user_agent,
            "screen": screen_resolution,
            "timezone": timezone,
            "language": language
        }
        device_str = json.dumps(device_info, sort_keys=True)
        return hashlib.sha256(device_str.encode()).hexdigest()
    
    def create_device_request(
        self,
        user_id: str,
        username: str,
        device_fingerprint: str,
        ip_address: str,
        user_agent: str
    ) -> str:
        """
        创建设备审核请求
        
        Args:
            user_id: 用户ID
            username: 用户名
            device_fingerprint: 设备指纹
            ip_address: IP地址
            user_agent: User-Agent
            
        Returns:
            请求ID
        """
        request_id = f"req-{hashlib.md5(f'{user_id}:{device_fingerprint}'.encode()).hexdigest()[:8]}"
        
        # 检查是否已存在相同请求
        existing = [
            r for r in self.device_whitelist.get("pending_requests", [])
            if r.get("user_id") == user_id and r.get("device_fingerprint") == device_fingerprint
        ]
        if existing:
            return existing[0]["request_id"]
        
        request = {
            "request_id": request_id,
            "user_id": user_id,
            "username": username,
            "device_fingerprint": device_fingerprint,
            "ip_address": ip_address,
            "user_agent": user_agent,
            "requested_at": datetime.now().isoformat(),
            "status": "pending"
        }
        
        self.device_whitelist.setdefault("pending_requests", []).append(request)
        self._save_device_whitelist()
        return request_id
    
    def approve_device_request(
        self,
        request_id: str,
        approved_by: str,
        device_name: str = None
    ) -> bool:
        """
        批准设备请求
        
        Args:
            request_id: 请求ID
            approved_by: 批准人（管理员ID）
            device_name: 设备名称（可选）
            
        Returns:
            True if approved, False otherwise
        """
        requests = self.device_whitelist.get("pending_requests", [])
        request = next((r for r in requests if r.get("request_id") == request_id), None)
        
        if not request or request.get("status") != "pending":
            return False
        
        # 添加到白名单
        device_entry = {
            "user_id": request["user_id"],
            "username": request["username"],
            "device_fingerprint": request["device_fingerprint"],
            "device_name": device_name or f"{request['username']}的设备",
            "ip_address": request["ip_address"],
            "bound_at": datetime.now().isoformat(),
            "approved_by": approved_by,
            "status": "active"
        }
        
        self.device_whitelist.setdefault("devices", []).append(device_entry)
        
        # 从待审核列表中移除
        self.device_whitelist["pending_requests"] = [
            r for r in requests if r.get("request_id") != request_id
        ]
        
        self._save_device_whitelist()
        return True
    
    def reject_device_request(self, request_id: str, reason: str = None) -> bool:
        """
        拒绝设备请求
        
        Args:
            request_id: 请求ID
            reason: 拒绝原因（可选）
            
        Returns:
            True if rejected, False otherwise
        """
        requests = self.device_whitelist.get("pending_requests", [])
        request = next((r for r in requests if r.get("request_id") == request_id), None)
        
        if not request or request.get("status") != "pending":
            return False
        
        # 更新状态为拒绝
        request["status"] = "rejected"
        request["rejected_at"] = datetime.now().isoformat()
        request["rejection_reason"] = reason
        
        self._save_device_whitelist()
        return True
    
    def is_device_whitelisted(self, user_id: str, device_fingerprint: str) -> bool:
        """
        检查设备是否在白名单中
        
        Args:
            user_id: 用户ID
            device_fingerprint: 设备指纹
            
        Returns:
            True if whitelisted, False otherwise
        """
        for device in self.device_whitelist.get("devices", []):
            if (device.get("user_id") == user_id and 
                device.get("device_fingerprint") == device_fingerprint and
                device.get("status") == "active"):
                return True
        return False
    
    def get_pending_requests(self) -> List[Dict]:
        """
        获取待审核的设备请求
        
        Returns:
            待审核请求列表
        """
        return [
            r for r in self.device_whitelist.get("pending_requests", [])
            if r.get("status") == "pending"
        ]
    
    def get_user_devices(self, user_id: str) -> List[Dict]:
        """
        获取用户的所有已授权设备
        
        Args:
            user_id: 用户ID
            
        Returns:
            设备列表
        """
        return [
            d for d in self.device_whitelist.get("devices", [])
            if d.get("user_id") == user_id and d.get("status") == "active"
        ]
    
    def remove_device(self, user_id: str, device_fingerprint: str) -> bool:
        """
        移除设备（从白名单中删除）
        
        Args:
            user_id: 用户ID
            device_fingerprint: 设备指纹
            
        Returns:
            True if removed, False otherwise
        """
        devices = self.device_whitelist.get("devices", [])
        original_count = len(devices)
        
        self.device_whitelist["devices"] = [
            d for d in devices
            if not (d.get("user_id") == user_id and d.get("device_fingerprint") == device_fingerprint)
        ]
        
        if len(self.device_whitelist["devices"]) < original_count:
            self._save_device_whitelist()
            return True
        return False
