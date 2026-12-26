"""编剧小组 · 域内 return 硬闸（BLOCKING hook）· 2026-10-04 方案 v4。

锚：编剧链路重设计 v4（门禁主脑 + 检查点 C0-C4）·《十八线快穿》基线 _BASELINE_S01.md（B65 链路律）。

为什么是"域内"（对齐基线档「禁挂全局钩子」纪律）：
- 本钩子以「双条件命中」实现域内语义——只有 ①agent 属编剧链 且 ②本次变更含剧本域产物 才动作；
  其余专工 return 时立即 None 返回，零执行零影响。不改 pre-commit / agent_router gate / .qoder hooks。

行为（机检一票否决）：
- 剧本产物（docs/opc/scripts/*.md，非 _ 前缀）→ 逐份跑 `baseline_check.py --script`；
- 连续性包（_work/EPxx/continuity.md）→ 跑 `continuity_check.py --pack`（C0 账本对账机检）；
- 任何非 0 → has_errors → return 前台降级 failed（由 resolve_return_validation_status 消费
  hook_results["bianju_chain_gate"]）。
- 基线档定位顺序：env SIQQIS_BIANJU_BASELINE → 连仓默认 → 母仓默认；找不到 → skip（不误伤不空转）。
- 预算：≤3 份 × 4s 子进程超时（BLOCKING 总预算 15s 内）。
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_BASE = Path(__file__).resolve().parent.parent.parent

# 编剧链 agent 集（方案 v4：门禁主脑 + 5 生产位 + 3 审查位）
BIANJU_CHAIN_AGENTS = frozenset(
    {
        "bian-ju",
        "bian-ju-continuity",
        "bian-ju-plan",
        "bian-ju-frame",
        "bian-ju-write",
        "bian-ju-polish",
        "bian-ju-review-set",
        "bian-ju-review-story",
        "bian-ju-review-text",
    }
)

CHECKER_REL = "scripts/opc/ragout/baseline_check.py"
CONTINUITY_CHECKER_REL = "scripts/opc/ragout/continuity_check.py"
MUCCANG_BASELINE_REL = "docs/opc/scripts/_BASELINE_S01.md"
try:  # LIANCANG-DERIVE: 连仓基线由 registry 单源派生（ADR-0297 §2.5 第3条 不硬编码散落）
    from utils.repo_identity import load_registry, registry_paths

    _LIANCANG_ROOT = registry_paths(load_registry()).get("bugshangxue")
except Exception:  # noqa: BLE001
    _LIANCANG_ROOT = None
LIANCANG_BASELINE = Path(_LIANCANG_ROOT) / MUCCANG_BASELINE_REL if _LIANCANG_ROOT else None
MAX_FILES = 3
TIMEOUT_S = 4


def _norm(raw: str) -> str:
    return str(raw or "").replace("\\", "/").lower()


def _is_domain_script(raw: str) -> bool:
    """双条件之二·剧本产物：docs/opc/scripts/*.md（排除 _ 前缀的规格/档案件）。"""
    s = _norm(raw)
    if not s.endswith(".md"):
        return False
    if Path(s).name.startswith("_"):
        return False
    return "docs/opc/scripts/" in s


def _is_continuity_pack(raw: str) -> bool:
    """双条件之二·连续性包：docs/opc/scripts/_work/**/continuity.md。"""
    s = _norm(raw)
    return s.endswith("continuity.md") and "docs/opc/scripts/" in s


def _resolve_baseline() -> Path | None:
    env = str(os.environ.get("SIQQIS_BIANJU_BASELINE", "") or "").strip()
    candidates = ([Path(env)] if env else []) + [p for p in (LIANCANG_BASELINE, _BASE / MUCCANG_BASELINE_REL) if p is not None]
    for c in candidates:
        try:
            if c.exists():
                return c
        except OSError:
            continue
    return None


def _abs(raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (_BASE / raw)


def _run_checker(argv: list[str]) -> tuple[bool, dict]:
    """跑域内机检脚本；返回 (ok, fail_record)。

    子进程强制 UTF-8 输出（PYTHONIOENCODING）：否则 Windows 管道下子进程中文按 GBK 落盘，
    父进程解码拿不到 FAIL 明细 tail（同 GBK 管道坑教训）。
    """
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    try:
        proc = subprocess.run(
            [sys.executable, *argv],
            cwd=str(_BASE),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_S,
            creationflags=_NO_WINDOW,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return False, {"error": f"timeout_{TIMEOUT_S}s"}
    except Exception as exc:  # noqa: BLE001 — 异常不抛，记 fail 明细
        return False, {"error": f"{type(exc).__name__}: {exc}"[:160]}
    if proc.returncode != 0:
        tail = [ln for ln in (proc.stdout or "").strip().splitlines() if ln.strip()][-3:]
        return False, {"rc": proc.returncode, "tail": tail}
    return True, {}


def bianju_chain_gate_hook(ctx: dict) -> dict | None:
    """域内双条件命中才动作；其余一律 None（非全局·零影响）。"""
    if ctx.get("source") == "governance":
        return None
    if str(ctx.get("agent_id") or "") not in BIANJU_CHAIN_AGENTS:
        return None

    changed = [str(f) for f in (ctx.get("changed_files") or [])]
    script_targets = [f for f in changed if _is_domain_script(f)]
    pack_targets = [f for f in changed if _is_continuity_pack(f)]
    if not script_targets and not pack_targets:
        return None

    checked: list[str] = []
    fails: list[dict] = []

    if script_targets:
        checker = _BASE / CHECKER_REL
        if not checker.exists():
            return {"skipped": True, "reason": "checker_not_found"}
        baseline = _resolve_baseline()
        if baseline is None:
            return {"skipped": True, "reason": "baseline_not_found"}
        for raw in script_targets[:MAX_FILES]:
            target = _abs(raw)
            if not target.exists():
                continue
            checked.append(raw)
            ok, rec = _run_checker(
                [str(checker), "--baseline", str(baseline), "--script", str(target)]
            )
            if not ok:
                fails.append({"file": raw, "kind": "baseline_check", **rec})

    if pack_targets:
        checker = _BASE / CONTINUITY_CHECKER_REL
        if checker.exists():
            for raw in pack_targets[:MAX_FILES]:
                target = _abs(raw)
                if not target.exists():
                    continue
                checked.append(raw)
                ok, rec = _run_checker([str(checker), "--pack", str(target)])
                if not ok:
                    fails.append({"file": raw, "kind": "continuity_check", **rec})
        else:
            fails.append({"file": pack_targets[0], "kind": "continuity_check", "error": "checker_not_found"})

    if not checked:
        return {
            "skipped": True,
            "reason": "targets_not_on_disk",
            "candidates": (script_targets + pack_targets)[:MAX_FILES],
        }

    result: dict = {
        "checked": checked,
        "total_errors": len(fails),
        "has_errors": bool(fails),
        "fails": fails,
        "note": "编剧链域内硬闸（非全局·双条件命中）·机检一票否决",
    }
    if fails:
        logger.warning("[bianju_chain_gate] 剧本域机检未过: %s", [f.get("file") for f in fails])
    return result