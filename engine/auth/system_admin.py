"""
系统管理员识别和管理（简化方案，无硬件绑定）

本地管理员机制：
- 仅显式开发开关允许本地请求提升为系统管理员
- 推荐方式：`SIQQIS_SYSTEM_ADMIN=true`（仅本地生效）或 `X-System-Token`
- `ALLOW_LOCAL_SYSTEM_ADMIN=true` 仅用于兼容旧的本地直通调试

其他方式：
- 环境变量 SIQQIS_SYSTEM_ADMIN=true
- 系统令牌 X-System-Token 请求头
"""

import os
import secrets
from pathlib import Path
from fastapi import Request
from typing import Optional, Dict


def _truthy_env(name: str, default: str = "false") -> bool:
    """统一 env flag 判真语义 · 全仓唯一入口。

    历史：2026-04-20 夜间 V13-J-? 事故后抽此 helper 对齐 runtime-info `_truthy`；
    2026-04-20 日间路由专工扫出全仓 5 份重复实现 → 收敛至 utils/env_flags.py。
    本处保留为 thin delegate · 不破坏 tests/auth/test_env_flag_truthy_consistency.py 现有断言。

    参见 .cursor/rules/env-flag-truthy-consistency.mdc。
    """
    from utils.env_flags import truthy  # 延迟导入避免启动期循环

    raw = os.environ.get(name, default)
    return truthy(raw)


DEBUG_SYSTEM_ADMIN = _truthy_env("DEBUG_SYSTEM_ADMIN", "false")


def _log_debug(message: str):
    """打印调试日志"""
    if DEBUG_SYSTEM_ADMIN:
        print(f"[SystemAdmin Debug] {message}")


class SystemAdmin:
    """系统管理员识别和管理（简化方案，无硬件绑定）"""
    
    SYSTEM_USER_ID = "system"
    SYSTEM_USERNAME = "system"
    
    # 本地 IP 地址列表
    LOCAL_HOSTS = ["127.0.0.1", "localhost", "::1", "0.0.0.0"]
    
    def __init__(self):
        self.token_file = Path("config/system_token.txt")
        self.system_token = self._load_or_generate_token()
    
    def _load_or_generate_token(self) -> Optional[str]:
        """加载或生成系统令牌"""
        # 优先从环境变量读取
        env_token = os.getenv("SIQQIS_SYSTEM_TOKEN")
        if env_token:
            return env_token
        
        # 从文件读取（测试环境，向后兼容）
        if self.token_file.exists():
            return self.token_file.read_text(encoding='utf-8').strip()
        
        # 生成新令牌（可选，仅用于远程访问）
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        token = secrets.token_urlsafe(32)
        self.token_file.write_text(token)
        try:
            self.token_file.chmod(0o600)
        except Exception:
            pass  # Windows 可能不支持 chmod
        print(f"[系统] 系统令牌已生成: {token}")
        print(f"[系统] 用于远程访问时识别管理员，存储在: {self.token_file}")
        return token
    
    @staticmethod
    def is_system_admin(request: Request) -> bool:
        """
        检查请求是否来自系统管理员
        
        识别顺序：
        1. 环境变量 SIQQIS_SYSTEM_ADMIN=true
        2. 显式允许的本地请求（`ALLOW_LOCAL_SYSTEM_ADMIN=true`）
        3. 系统令牌 X-System-Token 请求头
        
        Args:
            request: FastAPI request
            
        Returns:
            True if system admin, False otherwise
        """
        # 获取客户端 IP
        client_host = request.client.host if request.client else None
        is_local = client_host in SystemAdmin.LOCAL_HOSTS
        _log_debug(f"客户端 IP: {client_host}, 是否本地: {is_local}")
        
        # 方式1：环境变量 SIQQIS_SYSTEM_ADMIN=true（仅本地请求生效）
        # 安全考虑：远程请求不能通过环境变量获得管理员权限
        # 2026-04-20 夜间修：改用 _truthy_env · 宽容 "1"/"True"/" true "/"yes" 等
        # · 与 runtime-info `_truthy()` 口径一致 · 修复诊断绿灯但 403 的分裂事故
        if _truthy_env("SIQQIS_SYSTEM_ADMIN", "false"):
            if is_local:
                _log_debug("识别为系统管理员: 环境变量 SIQQIS_SYSTEM_ADMIN=true + 本地请求")
                return True
            else:
                _log_debug("SIQQIS_SYSTEM_ADMIN=true 但非本地请求，忽略")

        # 方式2：显式启用的本地系统管理员（兼容旧调试流程）
        disable_local = _truthy_env("DISABLE_LOCAL_ADMIN", "false")
        allow_local_admin = _truthy_env("ALLOW_LOCAL_SYSTEM_ADMIN", "false")
        if not disable_local and allow_local_admin and is_local:
            _log_debug(f"识别为系统管理员: ALLOW_LOCAL_SYSTEM_ADMIN=true ({client_host})")
            return True
        elif disable_local:
            _log_debug("本地管理员已禁用: DISABLE_LOCAL_ADMIN=true")
        
        # 方式3：检查系统令牌（生产环境推荐）
        system_token = request.headers.get("X-System-Token")
        if system_token:
            admin = SystemAdmin()
            if admin.system_token and system_token == admin.system_token:
                _log_debug("识别为系统管理员: 系统令牌验证通过")
                return True
            else:
                _log_debug("系统令牌验证失败")
        
        _log_debug("未识别为系统管理员")
        return False
    
    @staticmethod
    def get_system_admin_user() -> Dict:
        """
        获取系统管理员用户对象（虚拟用户）
        
        Returns:
            系统管理员用户字典
        """
        return {
            "user_id": SystemAdmin.SYSTEM_USER_ID,
            "username": SystemAdmin.SYSTEM_USERNAME,
            "email": "system@localhost",
            "role": "admin",
            "is_system": True,
            "created_at": "system"
        }
    
    @staticmethod
    def print_access_info():
        """打印系统管理员访问信息（服务器启动时调用）"""
        print("\n" + "=" * 60)
        print("  系统管理访问说明")
        print("=" * 60)
        print("  访问 http://localhost:8001/aisy 即可进入系统管理")
        print("  推荐：本地设置 SIQQIS_SYSTEM_ADMIN=true，或携带 X-System-Token")
        print("-" * 60)
        
        disable_local = _truthy_env("DISABLE_LOCAL_ADMIN", "false")
        allow_local_admin = _truthy_env("ALLOW_LOCAL_SYSTEM_ADMIN", "false")
        if disable_local:
            print("  [警告] 本地管理员已禁用 (DISABLE_LOCAL_ADMIN=true)")
        elif allow_local_admin:
            print("  [兼容模式] 本地管理员直通已开启 (ALLOW_LOCAL_SYSTEM_ADMIN=true)")
            admin = SystemAdmin()
            if admin.system_token:
                print(f"  请使用系统令牌访问: X-System-Token: {admin.system_token}")
        
        print("=" * 60 + "\n")
