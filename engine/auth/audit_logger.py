"""
审计日志记录器
记录所有系统管理员操作和敏感操作
"""

from pathlib import Path
from datetime import datetime
from typing import Dict, Any, Optional
import json
from uuid import uuid4


class AuditLogger:
    """审计日志记录器"""
    
    def __init__(self):
        self.log_dir = Path("data/logs")
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.log_file = self.log_dir / "audit.log"
    
    def log(
        self,
        action: str,
        actor_id: str,
        actor_type: str = "user",  # "user" or "system"
        target_type: Optional[str] = None,  # "user", "device", "workflow", etc.
        target_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        ip_address: Optional[str] = None
    ):
        """
        记录审计日志
        
        Args:
            action: 操作类型（如 "create_user", "approve_device", "delete_workflow"）
            actor_id: 操作者ID
            actor_type: 操作者类型（"user" 或 "system"）
            target_type: 目标类型（可选）
            target_id: 目标ID（可选）
            details: 详细信息（可选）
            ip_address: IP地址（可选）
        """
        log_entry = {
            "timestamp": datetime.now().isoformat(),
            "action": action,
            "actor": {
                "id": actor_id,
                "type": actor_type
            },
            "target": {
                "type": target_type,
                "id": target_id
            } if target_type or target_id else None,
            "details": details,
            "ip_address": ip_address
        }
        
        # 移除 None 值
        log_entry = {k: v for k, v in log_entry.items() if v is not None}
        
        with open(self.log_file, 'a', encoding='utf-8') as f:
            f.write(json.dumps(log_entry, ensure_ascii=False) + '\n')

        try:
            from database.storage_bridge import storage

            if storage.is_db:
                tid = None
                if isinstance(details, dict):
                    tid = details.get("tenant_id")
                storage.auth_domain.insert_audit_event(
                    {
                        "event_id": str(uuid4()),
                        "tenant_id": tid,
                        "user_id": actor_id if actor_type == "user" else None,
                        "action": action,
                        "target": f"{target_type}:{target_id}" if target_type or target_id else None,
                        "ip": ip_address,
                        "user_agent": None,
                        "payload_json": json.dumps(log_entry, ensure_ascii=False),
                    }
                )
        except Exception:
            pass
    
    def log_user_creation(self, admin_id: str, user_id: str, username: str, ip_address: Optional[str] = None):
        """记录用户创建操作"""
        self.log(
            action="create_user",
            actor_id=admin_id,
            target_type="user",
            target_id=user_id,
            details={"username": username},
            ip_address=ip_address
        )
    
    def log_key_access(self, admin_id: str, user_id: str, action: str, ip_address: Optional[str] = None):
        """记录密钥访问操作"""
        self.log(
            action=f"key_{action}",
            actor_id=admin_id,
            target_type="user",
            target_id=user_id,
            details={"action": action},
            ip_address=ip_address
        )
    
    def log_device_approval(self, admin_id: str, request_id: str, user_id: str, ip_address: Optional[str] = None):
        """记录设备批准操作"""
        self.log(
            action="approve_device",
            actor_id=admin_id,
            target_type="device",
            target_id=request_id,
            details={"user_id": user_id},
            ip_address=ip_address
        )
    
    def log_role_change(
        self,
        admin_id: str,
        user_id: str,
        old_role: str,
        new_role: str,
        ip_address: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ):
        """记录角色变更操作。

        Args:
            tenant_id: 角色变更所在租户 · V14-WaveA-R1 新增形参。
                多租户下同一 user 在不同 tenant 可有不同 role；审计日志不记 tenant
                则事故后**不可追溯"admin 在哪个租户把谁改成什么"**。
                调用方应传入当次写面的 tenant_id（即 update_user(user, tenant_id=) 的实参）。
        """
        details: Dict[str, Any] = {"old_role": old_role, "new_role": new_role}
        # tenant_id 下钻进 details · 同时让 log() 内部的 insert_audit_event
        # 把它提升到 auth_events.tenant_id 列（见 log() 里的 details.get("tenant_id")）
        if tenant_id:
            details["tenant_id"] = tenant_id
        self.log(
            action="change_role",
            actor_id=admin_id,
            target_type="user",
            target_id=user_id,
            details=details,
            ip_address=ip_address,
        )

    def log_logout(self, user_id: str, ip_address: Optional[str] = None):
        """记录登出操作"""
        self.log(
            action="logout",
            actor_id=user_id,
            actor_type="user",
            target_type="session",
            details={},
            ip_address=ip_address
        )

    def log_session_revoke(self, admin_id: str, user_id: str, count: int, ip_address: Optional[str] = None):
        """记录管理员撤销某用户全部会话（强制下线）"""
        self.log(
            action="revoke_sessions",
            actor_id=admin_id,
            target_type="user",
            target_id=user_id,
            details={"sessions_revoked": count},
            ip_address=ip_address
        )

    def log_password_change(self, user_id: str, ip_address: Optional[str] = None):
        """记录用户自助修改密码"""
        self.log(
            action="password_change",
            actor_id=user_id,
            actor_type="user",
            target_type="user",
            target_id=user_id,
            details={},
            ip_address=ip_address
        )

    def log_password_reset(self, admin_id: str, user_id: str, ip_address: Optional[str] = None):
        """记录管理员重置用户密码"""
        self.log(
            action="password_reset",
            actor_id=admin_id,
            target_type="user",
            target_id=user_id,
            details={},
            ip_address=ip_address
        )

    def log_device_unbind(self, admin_id: str, user_id: str, ip_address: Optional[str] = None):
        """记录管理员解绑用户设备"""
        self.log(
            action="device_unbind",
            actor_id=admin_id,
            target_type="user",
            target_id=user_id,
            details={},
            ip_address=ip_address
        )


# 全局实例
_audit_logger_instance = None


def get_audit_logger() -> AuditLogger:
    """获取全局审计日志记录器实例"""
    global _audit_logger_instance
    if _audit_logger_instance is None:
        _audit_logger_instance = AuditLogger()
    return _audit_logger_instance
