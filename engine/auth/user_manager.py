"""
User Manager.
Manages user accounts, authentication, and sessions.

修改前置条件:
- 登录接口若补充会话元信息，必须同步更新 `_load_sessions()` 的兼容读取，避免旧会话文件失效。

修改约束:
- `users.json` / `sessions.json` 仍是当前真相源；新增字段只能追加兼容，不能改写旧层级。
"""

import json
import secrets
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from datetime import datetime, timedelta
from uuid import uuid4
from enum import Enum
import logging

from auth.authorization import normalize_role
from auth.auth_backend_config import get_auth_backend
from auth.password import hash_password_plain, upgrade_hash_if_needed, verify_password
from utils.storage_roots import get_auth_data_root



# --- ADR-0230 Phase 1: 实现体 → user_manager_impl/_body.py ---
import sys, os
_PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJ not in sys.path:
    sys.path.insert(0, _PROJ)

from .user_manager_impl import *  # noqa: F403 — re-export 保持向后兼容
