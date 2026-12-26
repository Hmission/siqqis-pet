"""硅炁演化闭环 API — 待审批/接受/拒绝 + 闭环状态仪表盘。

C1 + C3: 前端消费演化谱系 + 闭环九段健康。
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from datetime import datetime, timezone

from fastapi import APIRouter

from utils.storage_roots import PROJECT_ROOT

logger = logging.getLogger(__name__)

evolution_router = APIRouter(prefix="/api/siqqis", tags=["evolution"])

BASE_DIR = PROJECT_ROOT
LINEAGE_SCRIPT = BASE_DIR / "scripts" / "agent" / "evolution_lineage.py"
LOOP_SCRIPT = BASE_DIR / "scripts" / "agent" / "evolution_main_loop.py"


def _run_lineage_cmd(*args: str) -> dict:
    """调用 evolution_lineage.py CLI 并解析 JSON 输出。"""
    cmd = [sys.executable, str(LINEAGE_SCRIPT), *args]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=15,
            encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            return {"ok": False, "error": result.stderr.strip() or f"exit {result.returncode}"}
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return {"ok": False, "error": "JSON 解析失败", "raw": result.stdout[:500]}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@evolution_router.get("/evolution/pending")
async def evolution_pending():
    """获取待审批的演化建议列表。"""
    return _run_lineage_cmd("--list-pending")


@evolution_router.post("/evolution/accept/{suggestion_id}")
async def evolution_accept(suggestion_id: str):
    """接受演化建议。"""
    return _run_lineage_cmd("--accept", suggestion_id)


@evolution_router.post("/evolution/reject/{suggestion_id}")
async def evolution_reject(suggestion_id: str):
    """拒绝演化建议。"""
    return _run_lineage_cmd("--reject", suggestion_id)


@evolution_router.get("/evolution/stats")
async def evolution_stats():
    """演化谱系统计摘要。"""
    return _run_lineage_cmd("--stats")


@evolution_router.get("/evolution/loop-status")
async def evolution_loop_status():
    """演化主闭环九段健康状态。"""
    from utils.storage_roots import get_data_root as _gdr

    loop_health_path = _gdr() / "governance" / "evolution_loop_health.json"
    try:
        if loop_health_path.exists():
            data = json.loads(loop_health_path.read_text(encoding="utf-8"))
            return data
    except Exception:
        pass

    try:
        cmd = [sys.executable, str(LOOP_SCRIPT), "--status"]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=15,
            encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0:
            return json.loads(result.stdout)
    except Exception:
        pass

    return {
        "ok": False,
        "error": "无法获取演化闭环状态",
        "loop_health": {"overall": "unknown", "completeness_pct": 0},
    }
