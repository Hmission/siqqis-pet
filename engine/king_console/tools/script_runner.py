"""
治理脚本执行器 — 白名单枚举 + subprocess + 超时 + 输出截断。

铁律：只运行预定义的治理脚本，绝不接受任意命令。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # OneTakeMVP/

# ── 白名单（唯一真相源） ─────────────────────────────────
ALLOWED_SCRIPTS: Dict[str, Dict[str, Any]] = {
    "governance_health_check": {
        "path": "scripts/governance_health_check.py",
        "description": "治理健康检查（评分 + 检查项）",
        "modes": {
            "quick": ["--quick", "--json"],
            "full": ["--full", "--json"],
        },
    },
    "check_code_norms": {
        "path": "scripts/check_code_norms.py",
        "description": "代码规范检查（文件行数、重复函数等）",
        "modes": {
            "quick": ["--quick", "--json"],
            "full": ["--json"],
        },
    },
    "check_doc_code_consistency": {
        "path": "scripts/check_doc_code_consistency.py",
        "description": "文档与代码一致性检查",
        "modes": {
            "quick": ["--quick"],
            "full": [],
        },
    },
    "run_governance_pipeline": {
        "path": "scripts/run_governance_pipeline.py",
        "description": "治理流水线（组合多项检查）",
        "modes": {
            "quick": ["--quick"],
            "full": ["--full"],
        },
    },
    "collect_governance_metrics": {
        "path": "scripts/collect_governance_metrics.py",
        "description": "收集治理指标统计",
        "modes": {
            "quick": [],
            "full": [],
        },
    },
}

# ── 安全常量 ─────────────────────────────────────────────
MAX_STDOUT = 4000   # stdout 最大字符数
MAX_STDERR = 1000   # stderr 最大字符数
TIMEOUT_SECONDS = 60  # 执行超时


def run_script(script: str, mode: str = "quick") -> Dict[str, Any]:
    """执行白名单中的治理脚本。

    Args:
        script: 脚本名称（必须在 ALLOWED_SCRIPTS 中）
        mode: "quick" 或 "full"

    Returns:
        {"ok": True, "script": ..., "stdout": ..., "returncode": ...} 或
        {"ok": False, "error": ...}
    """
    if script not in ALLOWED_SCRIPTS:
        valid = ", ".join(ALLOWED_SCRIPTS.keys())
        return {"ok": False, "error": f"不允许的脚本: {script}。可用: {valid}"}

    cfg = ALLOWED_SCRIPTS[script]
    script_path = BASE_DIR / cfg["path"]

    if not script_path.exists():
        return {"ok": False, "error": f"脚本文件不存在: {cfg['path']}"}

    # 选择模式参数
    if mode not in ("quick", "full"):
        mode = "quick"
    args_list = cfg["modes"].get(mode, cfg["modes"].get("quick", []))

    cmd = [sys.executable, str(script_path)] + args_list

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            cwd=str(BASE_DIR),
            env=None, encoding="utf-8", errors="replace",  # 继承当前环境
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

        stdout = result.stdout
        stderr = result.stderr

        # 截断输出
        stdout_truncated = len(stdout) > MAX_STDOUT
        stderr_truncated = len(stderr) > MAX_STDERR
        if stdout_truncated:
            stdout = stdout[:MAX_STDOUT] + f"\n... [输出已截断，原始长度: {len(result.stdout)} 字符]"
        if stderr_truncated:
            stderr = stderr[:MAX_STDERR] + f"\n... [错误输出已截断]"

        return {
            "ok": result.returncode == 0,
            "script": script,
            "mode": mode,
            "description": cfg["description"],
            "returncode": result.returncode,
            "stdout": stdout,
            "stderr": stderr if stderr.strip() else "",
        }

    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "error": f"脚本执行超时（>{TIMEOUT_SECONDS}秒）: {script}",
            "script": script,
        }
    except Exception as e:
        return {
            "ok": False,
            "error": f"执行失败: {e}",
            "script": script,
        }


def list_available_scripts() -> Dict[str, str]:
    """返回所有可用脚本及其描述。"""
    return {k: v["description"] for k, v in ALLOWED_SCRIPTS.items()}
