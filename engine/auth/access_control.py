"""
访问控制与监控
支持 IP 白名单、访问日志、速率限制（滑动窗口）
"""

from pathlib import Path
from typing import List, Optional, Dict, Tuple
from datetime import datetime
import json
import ipaddress
import logging
import time
from fastapi import Request

logger = logging.getLogger(__name__)


class AccessController:
    """访问控制器：IP 白名单、访问日志、速率限制"""
    
    def __init__(self):
        self.config_file = Path("config/access_control.json")
        self.config = self._load_config()
        self.access_log_file = Path("data/logs/access.log")
        self.access_log_file.parent.mkdir(parents=True, exist_ok=True)
        # SEC-RL-1: 滑动窗口速率限制 — 每个标识符对应一组请求时间戳
        self._request_counts: Dict[str, List[float]] = {}
    
    def _load_config(self) -> Dict:
        """加载访问控制配置"""
        if self.config_file.exists():
            with open(self.config_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        else:
            # 默认配置
            default_config = {
                "ip_whitelist": {
                    "enabled": False,
                    "ips": []
                },
                "rate_limiting": {
                    "enabled": False,
                    "requests_per_minute": 60
                }
            }
            self._save_config(default_config)
            return default_config
    
    def _save_config(self, config: Dict):
        """保存访问控制配置"""
        with open(self.config_file, 'w', encoding='utf-8') as f:
            json.dump(config, f, indent=2, ensure_ascii=False)
        self.config_file.chmod(0o600)
    
    def is_ip_allowed(self, ip_address: str) -> bool:
        """
        检查 IP 是否在白名单中
        
        Args:
            ip_address: IP 地址
            
        Returns:
            True if allowed, False otherwise
        """
        ip_config = self.config.get("ip_whitelist", {})
        
        # 如果未启用 IP 白名单，允许所有 IP
        if not ip_config.get("enabled", False):
            return True
        
        allowed_ips = ip_config.get("ips", [])
        
        # 检查 IP 是否在白名单中
        try:
            client_ip = ipaddress.ip_address(ip_address)
            for allowed in allowed_ips:
                try:
                    # 支持 CIDR  notation
                    if '/' in allowed:
                        network = ipaddress.ip_network(allowed, strict=False)
                        if client_ip in network:
                            return True
                    else:
                        allowed_ip = ipaddress.ip_address(allowed)
                        if client_ip == allowed_ip:
                            return True
                except ValueError:
                    continue
        except ValueError:
            # 无效的 IP 地址
            return False
        
        return False
    
    def log_access(
        self,
        request: Request,
        user_id: Optional[str] = None,
        status_code: int = 200
    ):
        """
        记录访问日志
        
        Args:
            request: FastAPI request
            user_id: 用户ID（可选）
            status_code: HTTP 状态码
        """
        log_entry = {
            "timestamp": datetime.now().isoformat(),
            "method": request.method,
            "path": str(request.url.path),
            "ip_address": request.client.host if request.client else "unknown",
            "user_agent": request.headers.get("user-agent", ""),
            "user_id": user_id,
            "status_code": status_code
        }
        
        with open(self.access_log_file, 'a', encoding='utf-8') as f:
            f.write(json.dumps(log_entry, ensure_ascii=False) + '\n')
    
    def check_rate_limit(self, identifier: str) -> Tuple[bool, Optional[str]]:
        """
        SEC-RL-1: 滑动窗口速率限制。

        在 60 秒窗口内跟踪每个 identifier 的请求时间戳，
        超过 requests_per_minute 配置值时拒绝请求。
        每次检查同时清理过期记录以防内存泄漏。

        Args:
            identifier: 标识符（IP 地址或用户 ID）

        Returns:
            (is_allowed, error_message)
        """
        rate_config = self.config.get("rate_limiting", {})

        # 如果未启用速率限制，允许所有请求
        if not rate_config.get("enabled", False):
            return True, None

        now = time.time()
        window_seconds = 60.0
        max_requests = int(rate_config.get("requests_per_minute", 60))

        # 获取该标识符的请求时间戳列表
        timestamps = self._request_counts.get(identifier, [])

        # 清理过期记录（>60s）
        cutoff = now - window_seconds
        timestamps = [ts for ts in timestamps if ts > cutoff]

        # 检查是否超限
        if len(timestamps) >= max_requests:
            logger.warning(
                "SEC-RL-1: 速率限制触发 identifier=%s, count=%d, limit=%d/min",
                identifier, len(timestamps), max_requests,
            )
            self._request_counts[identifier] = timestamps
            return False, "超出速率限制，请稍后重试"

        # 记录本次请求
        timestamps.append(now)
        self._request_counts[identifier] = timestamps
        return True, None


# 全局实例
_access_controller_instance = None


def get_access_controller() -> AccessController:
    """获取全局访问控制器实例"""
    global _access_controller_instance
    if _access_controller_instance is None:
        _access_controller_instance = AccessController()
    return _access_controller_instance
