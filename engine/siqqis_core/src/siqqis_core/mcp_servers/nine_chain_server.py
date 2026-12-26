"""
SIQQIS_CORE Nine-Chain Governance MCP Server (九链治理引擎)

9条主链健康评分/跨链桥巡检/Git治理能力暴露

启动: python -m siqqis_core.mcp_servers.nine_chain_server
"""
from __future__ import annotations

import json
import sys
import subprocess
from pathlib import Path
from datetime import datetime, timezone

from mcp.server.fastmcp import FastMCP

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

mcp = FastMCP(
    "SIQQIS_CORE Nine-Chain Governance",
    instructions="SIQQIS_CORE 九链治理引擎 - 9主链健康/跨链桥/Git治理/巡检",
)

HEALTH_SCRIPT = PROJECT_ROOT / "scripts" / "governance" / "governance_health_check.py"
SAFE_COMMIT = PROJECT_ROOT / "scripts" / "governance" / "safe_commit.py"
AUTO_GIT = PROJECT_ROOT / "scripts" / "utils" / "auto_git_commit.py"

CHAINS = {
    "intelligence": {"name": "智能链", "desc": "AI模型调用/降级/成本"},
    "trust": {"name": "信任链", "desc": "权限/认证/审计"},
    "cognitive": {"name": "认知链", "desc": "记忆/KG/思维框架"},
    "governance": {"name": "治理链", "desc": "门禁/路由/成熟度"},
    "evolution": {"name": "演化链", "desc": "写轮眼/蒸馏/传承"},
    "observable": {"name": "可观测链", "desc": "星图/态势/告警"},
    "dev": {"name": "开发链", "desc": "代码质量/测试/CI"},
    "infra": {"name": "基础设施链", "desc": "部署/守护/网络"},
    "business": {"name": "业务链", "desc": "OneTake业务"},
}


def _read_json(path: Path, default=None):
    if not path.exists():
        return default or {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


GOVERNANCE_POLICY = PROJECT_ROOT / "config" / "governance_policy.json"


def _genome_scores() -> tuple[dict, dict, str | None]:
    """九链 + 六桥分数的**唯一**来源：genome 的 SSOT 聚合函数。

    2026-09-06 评分体检（ADR-0376 L14）改这的理由：旧版本工具读
    `data/governance/recent_chain_nine_chain_audit.json`（实测不存在且仓内无生产者），
    并对取不到的链**一律兜底 75 分**（还 maturity=L2 / alert=False）；
    `nine_chain_bridge_health()` 更把六桥分数整块硬编码成字面量（75/80/50/85/90/65），
    且用的是不在 CANONICAL_UI_BRIDGE_FOCUS 里的旧桥名，与真算完全无关。
    对外接口发假分比不发分严重。现只投影真源，不另建公式；拿不到就回 null + 指名原因。
    """
    try:
        from siqqis_core.services.kernel_orrery_service import (
            build_capability_genome,
            compute_chain_scores_ssot,
            compute_ui_bridge_scores,
        )

        genome = build_capability_genome()
        return compute_chain_scores_ssot(genome), compute_ui_bridge_scores(genome), None
    except Exception as e:  # genome 不可用 → 向上开诚布公，不编数字
        return {}, {}, f"{type(e).__name__}: {e}"[:200]


def _run_git(*args: str) -> dict:
    try:
        result = subprocess.run(
            ["git"] + list(args),
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, cwd=str(PROJECT_ROOT),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return {"ok": result.returncode == 0, "output": result.stdout[:2000]}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@mcp.tool()
async def nine_chain_status() -> str:
    """返回所有9条链的当前健康评分 (0-100) 及成熟度

    score=null 表示「不具代表性」（器官全不在形或数据断供），**不是 75 也不是 0**；
    同时给出覆盖度，防止“高分低覆盖”被误读成健康。
    """
    chains_scores, _bridges, err = _genome_scores()
    warn_threshold = (
        _read_json(GOVERNANCE_POLICY, {}).get("rules", {}).get("nine_chain_scores", {}).get("warn_threshold", 60)
    )

    chains_status: dict = {}
    for chain_id, info in CHAINS.items():
        row = chains_scores.get(chain_id) or {}
        score = row.get("score")
        chains_status[chain_id] = {
            "name": info["name"],
            "desc": info["desc"],
            "score": score,
            "maturity": ("L2" if score > 70 else "L1") if isinstance(score, (int, float)) else "unknown",
            "alert": (score < warn_threshold) if isinstance(score, (int, float)) else True,
            "blind": bool(row.get("blind")),
            "coverage": row.get("coverage"),
            "n_scored": row.get("n_scored"),
            "n_in_scope": row.get("n_in_scope"),
            "chain_alert": row.get("alert"),
        }

    scored = [c["score"] for c in chains_status.values() if isinstance(c["score"], (int, float))]
    return json.dumps(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data_source": "kernel_orrery_service.compute_chain_scores_ssot(build_capability_genome())",
            "average_score": round(sum(scored) / len(scored), 1) if scored else None,
            "scored_chains": len(scored),
            "unscored_chains": [k for k, v in chains_status.items() if v["score"] is None],
            "warn_threshold": warn_threshold,
            "genome_error": err,
            "chains": chains_status,
        },
        ensure_ascii=False, indent=2,
    )


@mcp.tool()
async def nine_chain_bridge_health() -> str:
    """跨链桥健康检查 - 6类规范桥的焦点分数和弱桥告警

    分数来自 `compute_ui_bridge_scores`（与治理巡检 `cross_chain_bridge` 同一公式），
    旧版本里的硬编码字面量已全部删除（ADR-0376 L14）。
    """
    _chains, bridges_scores, err = _genome_scores()
    threshold = (
        _read_json(GOVERNANCE_POLICY, {}).get("rules", {}).get("cross_chain_bridge", {}).get("warn_threshold", 44)
    )
    out_bridges: dict = {}
    weak: list = []
    skipped: list = []
    for btype, row in bridges_scores.items():
        score = row.get("score")
        out_bridges[btype] = {
            "score": score,
            "status": ("weak" if isinstance(score, (int, float)) and score < threshold else "ok")
            if score is not None else "skipped",
            "connects": row.get("label") or "",
            "focus_link_id": row.get("focus_link_id"),
            "reason": row.get("reason"),
        }
        if score is None:
            skipped.append(btype)
        elif score < threshold:
            weak.append(btype)
    return json.dumps(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data_source": "kernel_orrery_service.compute_ui_bridge_scores(build_capability_genome())",
            "threshold": threshold,
            "genome_error": err,
            "bridges": out_bridges,
            "weak_bridges": weak,
            "skipped_bridges": skipped,
        },
        ensure_ascii=False, indent=2,
    )


@mcp.tool()
async def git_safe_commit(message: str = "") -> str:
    """SIQQIS_CORE Git 安全提交

    Args:
        message: 提交信息（可选，若为空则返回当前状态）
    """
    status = _run_git("status", "--short")
    diff = _run_git("diff", "--stat")

    if not message:
        return json.dumps(
            {
                "action": "preview",
                "git_status": status.get("output", ""),
                "git_diff_stat": diff.get("output", ""),
                "hint": "提供 message 参数执行提交",
            },
            ensure_ascii=False, indent=2,
        )

    # 安全检查
    staged = _run_git("diff", "--cached", "--name-only")
    staged_files = staged.get("output", "").strip().split("\n") if staged["ok"] else []

    if "opencode.json" in staged_files and "SIQQIS_source" in str(PROJECT_ROOT):
        # 不提交 gitignored 文件
        pass

    return json.dumps(
        {
            "action": "ready_to_commit",
            "message": message,
            "files_count": len([f for f in staged_files if f]),
            "files": staged_files[:20],
            "instruction": "执行: git commit -m \"...\"  # 需大王确认",
        },
        ensure_ascii=False, indent=2,
    )


@mcp.tool()
async def git_status_check() -> str:
    """检查当前仓库 Git 状态"""
    status = _run_git("status", "--short")
    branch = _run_git("branch", "--show-current")
    log = _run_git("log", "--oneline", "-5")
    tags = _run_git("tag", "-l")

    return json.dumps(
        {
            "branch": branch.get("output", "").strip(),
            "status": status.get("output", "").strip(),
            "recent_commits": log.get("output", "").strip(),
            "tags": tags.get("output", "").strip(),
        },
        ensure_ascii=False, indent=2,
    )


def main():
    import asyncio
    asyncio.run(mcp.run_stdio_async())


if __name__ == "__main__":
    main()
