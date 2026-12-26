"""
dev_kickoff.py — 一键开发启动（零 Opus 多轮调用）

Opus 开新任务前的"环境侦察"通常需要 5-10 次 tool call。
本脚本一次性收集所有上下文，输出单个 JSON 供 Opus 直接消费。

流程:
  1. 读收件箱待处理消息
  2. 读取高风险 pitfall
  3. 读取最近 git 变更
  4. 读取效率瓶颈
  5. 读取治理健康快照
  6. 生成开发就绪摘要

用法:
  python scripts/governance/dev_kickoff.py
  python scripts/governance/dev_kickoff.py --brief   # 只输出摘要行

修改约束:
- 零 LLM，纯文件读取
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DATA_DIR = PROJECT_ROOT / "data"


def _looks_product_path(path: str) -> bool:
    p = (path or "").replace("\\", "/")
    product_prefixes = (
        "human_review/",
        "api/",
        "services/",
        "workflow_studio/",
        "frontend/",
        "web/",
    )
    return p.startswith(product_prefixes)


def _looks_governance_path(path: str) -> bool:
    p = (path or "").replace("\\", "/")
    governance_prefixes = (
        "docs/_cursor_session/",
        "data/_governance/",
        "data/firewall/",
        "data/archive/",
        "logs/",
        ".cursor/rules/",
        "scripts/governance/",
    )
    return p.startswith(governance_prefixes)


def _read_json(path: Path) -> dict | list | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _read_jsonl_tail(path: Path, n: int = 5) -> list[dict]:
    try:
        lines = path.read_text(encoding="utf-8").strip().splitlines()
        result = []
        for line in lines[-n:]:
            try:
                result.append(json.loads(line))
            except Exception:
                pass
        return result
    except Exception:
        return []


def collect_inbox() -> dict:
    inbox_dir = DATA_DIR / "agent_inbox" / "pending"
    if not inbox_dir.exists():
        return {"count": 0, "top": []}
    files = sorted(inbox_dir.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    top = []
    for f in files[:3]:
        data = _read_json(f)
        if data:
            top.append(
                {
                    "file": f.name,
                    "preview": str(data)[:200],
                }
            )
    return {"count": len(files), "top": top}


def collect_pitfalls() -> dict:
    pitfalls = _read_json(DATA_DIR / "agent_memory" / "pitfalls.json")
    if not pitfalls or not isinstance(pitfalls, list):
        return {"total": 0, "high": []}
    high = [p for p in pitfalls if p.get("severity") == "high"]
    return {
        "total": len(pitfalls),
        "high_count": len(high),
        "high_ids": [p.get("id", "?") for p in high[:5]],
    }


def collect_git_recent() -> dict:
    try:
        r = subprocess.run(
            ["git", "log", "--oneline", "-5"],
            capture_output=True,
            text=True,
            timeout=10,
            cwd=str(PROJECT_ROOT), encoding="utf-8", errors="replace",
        )
        commits = r.stdout.strip().splitlines()
    except Exception:
        commits = []
    try:
        r2 = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=10,
            cwd=str(PROJECT_ROOT), encoding="utf-8", errors="replace",
        )
        uncommitted = len([l for l in r2.stdout.strip().splitlines() if l.strip()])
    except Exception:
        uncommitted = -1
    try:
        r3 = subprocess.run(
            ["git", "branch", "--show-current"],
            capture_output=True,
            text=True,
            timeout=5,
            cwd=str(PROJECT_ROOT), encoding="utf-8", errors="replace",
        )
        branch = r3.stdout.strip()
    except Exception:
        branch = "unknown"
    return {"branch": branch, "uncommitted": uncommitted, "recent_commits": commits}


def collect_efficiency() -> dict:
    scorecard = _read_json(DATA_DIR / "governance" / "efficiency_scorecard.json")
    if not scorecard:
        return {"available": False}
    return {
        "available": True,
        "overall": scorecard.get("overall"),
        "bottleneck": scorecard.get("bottleneck"),
        "cost": scorecard.get("cost_index"),
    }


def collect_governance_health() -> dict:
    latest = _read_json(DATA_DIR / "governance" / "latest_check.json")
    if not latest:
        return {"available": False}
    return {
        "available": True,
        "score": latest.get("score") or latest.get("governance_score"),
        "failed": latest.get("failed_checks", []),
    }


def collect_product_mainline_candidates(limit: int = 2) -> dict:
    """
    从 latest_check 中提取“用户可见收益优先”的产品主线候选卡点。
    只作为开工导航，不替代人工判断。
    """
    latest = _read_json(DATA_DIR / "governance" / "latest_check.json")
    if not isinstance(latest, dict):
        return {"available": False, "candidates": []}

    candidates: list[dict] = []
    checks = latest.get("checks", [])
    if not isinstance(checks, list):
        checks = []

    for check in checks:
        if check.get("check") != "file_lines":
            continue
        violations = check.get("violations", [])
        if not isinstance(violations, list):
            continue
        for item in violations:
            path = str(item.get("path", ""))
            if not _looks_product_path(path):
                continue
            candidates.append(
                {
                    "path": path,
                    "signal": "file_lines",
                    "lines": int(item.get("lines", 0) or 0),
                    "impact_hint": "用户可见路径复杂度偏高，优先评估是否影响交付效率/可维护性",
                }
            )

    uniq: list[dict] = []
    seen = set()
    for item in sorted(candidates, key=lambda x: -x.get("lines", 0)):
        path = item.get("path")
        if not path or path in seen:
            continue
        seen.add(path)
        uniq.append(item)
        if len(uniq) >= limit:
            break

    return {
        "available": True,
        "candidates": uniq,
        "count": len(uniq),
    }


def collect_git_noise_isolation() -> dict:
    """
    将工作区改动分为 product_focus 与 governance_noise，避免主线被噪声拖拽。
    """
    try:
        r = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=10,
            cwd=str(PROJECT_ROOT), encoding="utf-8", errors="replace",
        )
        lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    except Exception:
        return {"available": False}

    product_paths: list[str] = []
    governance_paths: list[str] = []
    other_paths: list[str] = []
    for ln in lines:
        # porcelain: XY<space>path
        raw = ln[3:].strip() if len(ln) >= 4 else ln.strip()
        path = raw.split(" -> ")[-1].strip().replace("\\", "/")
        if _looks_product_path(path):
            product_paths.append(path)
        elif _looks_governance_path(path):
            governance_paths.append(path)
        else:
            other_paths.append(path)

    return {
        "available": True,
        "total_uncommitted": len(lines),
        "product_focus_count": len(product_paths),
        "governance_noise_count": len(governance_paths),
        "other_count": len(other_paths),
        "product_focus_examples": product_paths[:8],
        "governance_noise_examples": governance_paths[:8],
        "isolation_rule": "产品任务仅 stage 本轮相关路径，治理/运行态噪声单独收口",
    }


def collect_workspace_growth() -> dict:
    """读取工作区生长分型（优先实时扫描，失败时回落旧噪声分型）。"""
    try:
        from scripts.governance.workspace_growth_scanner import scan_workspace_growth

        growth = scan_workspace_growth(write_ledger=True)
        return {
            "available": True,
            **growth,
        }
    except Exception:
        legacy = collect_git_noise_isolation()
        if not legacy.get("available"):
            return {"available": False}
        return {
            "available": True,
            "total_changes": legacy.get("total_uncommitted", 0),
            "healthy_growth_count": legacy.get("product_focus_count", 0),
            "needs_owner_count": legacy.get("other_count", 0),
            "runtime_metabolism_count": legacy.get("governance_noise_count", 0),
            "contamination_count": 0,
            "oldest_unowned_hours": 0.0,
            "by_owner": {},
            "by_domain": {},
            "action_hint": "fallback from git_noise_isolation",
            "examples": {
                "healthy_growth": [{"path": p} for p in legacy.get("product_focus_examples", [])],
                "needs_owner": [],
                "runtime_metabolism": [{"path": p} for p in legacy.get("governance_noise_examples", [])],
                "contamination": [],
            },
        }


def build_north_star_check(data: dict) -> dict:
    """
    生成开工前一句话校准，防止陷入“分数更好看”而偏离主线。
    """
    growth = data.get("workspace_growth") or {}
    contamination = int(growth.get("contamination_count", 0) or 0)
    needs_owner = int(growth.get("needs_owner_count", 0) or 0)
    candidates = (data.get("product_mainline") or {}).get("candidates") or []
    if contamination > 0:
        sentence = "本轮先隔离污染变更：污染不清，不进入主线推进。"
        focus = "containment"
    elif needs_owner > 0:
        sentence = "本轮先补待归属生长，再推进主线任务提交。"
        focus = "ownership"
    elif candidates:
        top = candidates[0].get("path", "核心用户链路")
        sentence = f"本轮优先服务产品可用性：先解决 `{top}` 对交付/体验的主阻力。"
        focus = "product"
    else:
        sentence = "本轮先服务真实度与可持续演化：仅处理阻断型告警，不追逐观察型黄灯。"
        focus = "truth_and_evolution"
    return {
        "focus": focus,
        "sentence": sentence,
    }


def build_brief(data: dict) -> str:
    parts = []
    inbox = data.get("inbox", {})
    if inbox.get("count", 0) > 0:
        parts.append(f"收件箱{inbox['count']}条")
    pit = data.get("pitfalls", {})
    if pit.get("high_count", 0) > 0:
        parts.append(f"高危pitfall{pit['high_count']}个")
    git = data.get("git", {})
    parts.append(f"分支:{git.get('branch','?')}")
    wg = data.get("workspace_growth", {})
    if wg.get("available"):
        parts.append(
            "生长中{}/待归属{}/污染{}".format(
                wg.get("healthy_growth_count", 0),
                wg.get("needs_owner_count", 0),
                wg.get("contamination_count", 0),
            )
        )
    elif git.get("uncommitted", 0) > 0:
        parts.append(f"未提交{git['uncommitted']}")
    eff = data.get("efficiency", {})
    if eff.get("available"):
        parts.append(f"效率{eff.get('overall','?')}")
    pm = data.get("product_mainline", {})
    if pm.get("count", 0) > 0:
        parts.append(f"主线卡点{pm.get('count')}")
    return " | ".join(parts) if parts else "ready"


def main() -> int:
    parser = argparse.ArgumentParser(description="开发启动一键侦察")
    parser.add_argument("--brief", action="store_true", help="只输出摘要行")
    args = parser.parse_args()

    data = {
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "inbox": collect_inbox(),
        "pitfalls": collect_pitfalls(),
        "git": collect_git_recent(),
        "efficiency": collect_efficiency(),
        "governance": collect_governance_health(),
        "product_mainline": collect_product_mainline_candidates(),
        "workspace_growth": collect_workspace_growth(),
        "git_noise_isolation": collect_git_noise_isolation(),
    }
    data["north_star_check"] = build_north_star_check(data)
    data["brief"] = build_brief(data)

    if args.brief:
        print(data["brief"])
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
