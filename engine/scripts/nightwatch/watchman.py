# -*- D-SELF-DESC -*-
# module: scripts.nightwatch.watchman
# purpose: 守夜人最小骨架（原子 1）· 可跑 · 不注入
# modify_preconditions:
#   - 读 docs/platform/SIQQIS_NIGHTWATCH_WAVE_B_DESIGN.md §3.1 原子 1 契约
#   - 读 data/nightwatch/README.md 了解目录约定
# constraints:
#   - 原子 1 **不注入** 任何 prompt 到 Cursor · 真注入在原子 3
#   - 触发源集合**为空** · 原子 2 才接 T1-T5
#   - off switch 最高优先级 · 存在即沉默退 2
#   - 简单优于完美（修补姿态 · to_myself §九）
"""守夜人 · 最小可跑骨架。

原子 1 定位（详见 SIQQIS_NIGHTWATCH_WAVE_B_DESIGN §3.1）：
    - 建立进程入口 · 验证 off switch 契约
    - 空触发源集合 · 空唤醒动作
    - 退出码 0/1/2 语义落地

退出码:
    0 = 正常 tick（没触发、没异常）
    1 = 异常（catch 并写 stderr · 不 raise）
    2 = off switch 生效（最高优先级沉默）

CLI:
    python -m scripts.nightwatch.watchman --once --dry-run
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
NIGHTWATCH_HOME = PROJECT_ROOT / "data" / "nightwatch"
OFF_SWITCH = NIGHTWATCH_HOME / "watchman_off.flag"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _append_lineage(tick_result: Dict[str, Any]) -> None:
    """把 tick 的 triggered / error 结果活回写到 SIQQIS_CORE 演化谱系。

    触发回写的条件（吝啬写入 · 避免噪声）:
        - status == "triggered"（真有触发源命中）
        - status == "error"（scan 层崩了 · 值得入账）
        - status == "idle" / "off" 永不回写（太平时期不污染谱系）

    失败处理（修补姿态）:
        lineage 写入失败不影响 tick 返回值 · 静默 catch · 不打印（避免干扰 stdout JSON）
        "根没扎成" 比 "报错吓到调用方" 更值得容忍 · 因为下次还会再回写

    为什么不复用 evolution_lineage_hook？
        那个 hook 要求 ctx.status='success' + ctx.changed_files · 模型是"执行完写了文件"
        守夜人 tick 的语义不同（没有 changed_files · 是"看见信号"）
        复用会扭曲两边的语义 · 不如在这里独立写一条 type=nightwatch_tick 的记录
    """
    status = tick_result.get("status")
    if status not in ("triggered", "error"):
        return

    try:
        from scripts.agent.evolution_lineage import _append
        import uuid as _uuid

        triggers = tick_result.get("triggers") or []
        entry = {
            "id": str(_uuid.uuid4())[:8],
            "type": "nightwatch_tick",
            "ts": tick_result.get("timestamp") or _now_iso(),
            "trace_id": "nightwatch",
            "agent_id": "kal",
            "status": status,
            "dry_run": tick_result.get("dry_run", True),
            "trigger_count": len(triggers),
            "trigger_ids": [t.get("trigger_id") for t in triggers if isinstance(t, dict)],
            "severity_worst": _worst_severity(triggers),
            "phase": "nightwatch",
            "meta": {
                "source": "Watchman.tick",
                "error": tick_result.get("error") if status == "error" else None,
            },
        }
        _append(entry)
    except Exception:
        # 根没扎成不搞垮地面 · 吞掉 · 下次再试
        return


_SEVERITY_RANK_FOR_LINEAGE: Dict[str, int] = {
    "info": 10,
    "warn": 30,
    "warning": 30,
    "error": 50,
    "alarm": 60,
    "critical": 90,
}


def _worst_severity(triggers: List[Dict[str, Any]]) -> Optional[str]:
    """取 triggers 里 severity rank 最大那条 · 用于 lineage 摘要字段."""
    best_rank = 0
    best: Optional[str] = None
    for t in triggers:
        if not isinstance(t, dict):
            continue
        sev = t.get("severity")
        if not sev:
            continue
        r = _SEVERITY_RANK_FOR_LINEAGE.get(str(sev).strip().lower(), 0)
        if r > best_rank:
            best_rank = r
            best = str(sev).strip().lower()
    return best


def _scan_triggers() -> List[Dict[str, Any]]:
    """扫描触发源。

    原子 1：返回空列表（骨架）
    原子 2 (2026-04-19 深夜)：接 T2 governance_score
    未来：append T1 supervision_alerts / T3 post_commit / T4 私域 / T5 时间窗

    修补姿态：每加一个触发源 = 加一个 try/append 块，不改动 tick() 外部契约。
    每个触发源自己决定"是否命中、返回什么"——简单规则涌现。
    """
    hits: List[Dict[str, Any]] = []

    # T2 · governance_score
    try:
        from scripts.nightwatch.triggers import governance_score as t2_gov

        result = t2_gov.check()
        if result is not None:
            hits.append(result)
    except Exception as e:
        # 单个触发源异常不该搞垮整个 tick · watchman 的外层 try 只处理 scan 本身的崩溃
        hits.append(
            {
                "trigger_id": "T2_governance_score",
                "status": "trigger_internal_error",
                "error": str(e),
            }
        )

    # T1 · supervision_alerts
    try:
        from scripts.nightwatch.triggers import supervision_alerts as t1_sup

        result = t1_sup.check()
        if result is not None:
            hits.append(result)
    except Exception as e:
        hits.append(
            {
                "trigger_id": "T1_supervision_alerts",
                "status": "trigger_internal_error",
                "error": str(e),
            }
        )

    return hits


def tick(dry_run: bool = True) -> Dict[str, Any]:
    """单次 tick · 返回结构化结果。

    契约（不改变即使原子 2-4 扩展）:
        返回 dict 必含:
            - status: "off" | "idle" | "triggered" | "error"
            - exit_code: 0 | 1 | 2
            - timestamp: ISO-8601 UTC
            - dry_run: bool（本次是否 dry-run）
    """
    if OFF_SWITCH.exists():
        return {
            "status": "off",
            "exit_code": 2,
            "timestamp": _now_iso(),
            "dry_run": dry_run,
            "message": f"off switch 生效: {OFF_SWITCH}",
        }

    try:
        triggers = _scan_triggers()
        if not triggers:
            return {
                "status": "idle",
                "exit_code": 0,
                "timestamp": _now_iso(),
                "dry_run": dry_run,
                "triggers": [],
                "message": "tick 正常 · 所有触发源已扫描 · 无命中",
            }

        triggered_result = {
            "status": "triggered",
            "exit_code": 0,
            "timestamp": _now_iso(),
            "dry_run": dry_run,
            "triggers": triggers,
            "message": f"{len(triggers)} 个触发源命中（原子 2+ · dry-run 下只观察不唤醒）",
            "wake_attempted": False,
        }
        _append_lineage(triggered_result)
        return triggered_result
    except Exception as e:
        error_result = {
            "status": "error",
            "exit_code": 1,
            "timestamp": _now_iso(),
            "dry_run": dry_run,
            "error": str(e),
            "traceback": traceback.format_exc(),
        }
        _append_lineage(error_result)
        return error_result


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="nightwatch.watchman",
        description="守夜人最小骨架（原子 1）· 可跑 · 不注入",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="单次 tick 后退出（原子 1 只支持此模式；守护循环在原子 4）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="dry-run 模式（原子 1 强制 dry-run · 真注入要等原子 3 + --live + env 双闸）",
    )
    args = parser.parse_args(argv)

    if not args.once:
        print("原子 1 仅支持 --once · 守护循环在原子 4", file=sys.stderr)
        return 1

    result = tick(dry_run=args.dry_run)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(result.get("exit_code", 1))


if __name__ == "__main__":
    sys.exit(main())
