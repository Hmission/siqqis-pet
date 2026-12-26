"""
设置中心「系统管理」页面徽标聚合（同步、无 FastAPI）。

与 `GET /api/settings/badges` 同源逻辑，供 gate perception 与 proprioceptive_engine `s` 维使用。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Tuple

try:
    from utils.storage_paths import AGENT_INBOX_PENDING_DIR, GOVERNANCE_CHECK_FILE
except Exception:  # 极简回退（测试/独立导入）
    _ROOT = Path(__file__).resolve().parent.parent
    AGENT_INBOX_PENDING_DIR = _ROOT / "data" / "agent_inbox" / "pending"
    GOVERNANCE_CHECK_FILE = _ROOT / "data" / "governance" / "latest_check.json"

# 与 api/settings_router.py SETTINGS_NAV「系统管理」分组 item.id 一致
SYS_MGMT_PAGE_IDS: Tuple[str, ...] = (
    "events",
    "trace",
    "api",
    "governance",
    "plana-governance",
    "aigc-labeling",
    "data",
    "database",
    "notifications",
    "kg",
    "dna",
    "firewall",
    "firewall-correlation-feedback",
)


def build_settings_badges_dict(project_root: Path | None = None) -> Dict[str, Any]:
    """
    返回系统管理页徽标；值为 None | int | str（dot/warn/error）。
    与 `/api/settings/badges` 字段对齐并补全全部系统管理页键。
    """
    root = project_root or Path(__file__).resolve().parent.parent
    badges: Dict[str, Any] = {}

    inbox_dir = AGENT_INBOX_PENDING_DIR
    try:
        if inbox_dir.exists():
            pending = 0
            for _ in inbox_dir.glob("*.json"):
                pending += 1
                if pending >= 100:
                    break
            if pending > 0:
                badges["notifications"] = pending
    except OSError:
        pass

    gov_path = GOVERNANCE_CHECK_FILE
    try:
        if gov_path.exists():
            gov = json.loads(gov_path.read_text(encoding="utf-8"))
            score = gov.get("score", 100)
            try:
                score = float(score)
            except (TypeError, ValueError):
                score = 100.0
            if score < 60:
                badges["risks"] = "warn"
                badges["governance"] = "warn"
                badges["trace"] = "warn"
            elif score < 80:
                badges["governance"] = "dot"
    except (OSError, json.JSONDecodeError, TypeError):
        pass

    sys_state_path = root / "data" / "agent_inbox" / "system_state.json"
    try:
        if sys_state_path.exists():
            st = json.loads(sys_state_path.read_text(encoding="utf-8"))
            alerts = st.get("log_alerts") or []
            if alerts:
                badges["events"] = "warn"
            over = st.get("files_over_limit") or []
            blocks = [f for f in over if isinstance(f, dict) and f.get("level") == "block"]
            if blocks:
                badges["data"] = "warn"
    except (OSError, json.JSONDecodeError, TypeError):
        pass

    for pid in SYS_MGMT_PAGE_IDS:
        badges.setdefault(pid, None)

    return badges


def count_limb_warn_error(badges: Dict[str, Any]) -> Tuple[int, int]:
    """统计系统管理页范围内的 warn / error 粗粒度计数（供 pulse `s` 维）。"""
    warn = 0
    err = 0
    for pid in SYS_MGMT_PAGE_IDS:
        v = badges.get(pid)
        if v is None:
            continue
        if isinstance(v, int) and v > 0:
            warn += 1
        elif isinstance(v, str):
            lv = v.lower()
            if lv == "error":
                err += 1
            elif lv == "warn":
                warn += 1
            elif lv == "dot":
                pass
    return warn, err
