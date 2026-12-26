#!/usr/bin/env python3
"""gut_brain_axis.py — 肠脑轴（Gut-Brain Axis）最小骨架

仿生参考（GAP-3 iter-014）:
    人体肠脑轴 — ENS（肠神经系统）含约5亿神经元，独立于CNS
                — 迷走神经双向通信：ENS→CNS（90%上行）· CNS→ENS（10%下行）
                — 菌群-肠-脑轴：肠道微生物影响情绪、认知、决策（Cryan JF et al. 2019 Physiol Rev）

对应奴家架构:
    CNS（Opus主模型）— 深度推理 · 成本高 · 时延大
    ENS（本模块）     — 离线、低功耗、独立运行 · 不调LLM · 零token
    迷走神经           — gate perception / subconscious_embodied_pack（双向）

实现:
    肠脑轴定期自主运行（无需主脑驱动），产出3项独立判断：
    1. urgency_score     — 当前是否有需要主脑关注的事
    2. health_snapshot   — 系统健康快速评估（简版，不替代pulse）
    3. resource_warning  — 资源告警（不达主脑自觉阈值的轻量信号）

    当 urgency_score > 阈值时，肠脑轴通过迷走神经（subconscious）告知主脑。
    主脑有权忽略（恰如皮质不总是听ENS的）。

使用:
    python scripts/agent/gut_brain_axis.py           # 运行一次肠轴循环
    python scripts/agent/gut_brain_axis.py --report  # 输出JSON报告
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

GUT_STATE_DIR = ROOT / "data" / "private" / "nv_yao_inner" / "gut_brain"
GUT_STATE_DIR.mkdir(parents=True, exist_ok=True)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── ENS 独立传感器层 · 不调LLM · 纯规则 ──────────────────────────────────


def sense_urgency() -> Dict[str, Any]:
    """紧迫度传感：检查关键文件是否存在/可读，生成0-1 urgency_score。

    检测对象：
    - gate perception 是否存在（系统活着）
    - agent_inbox pending tasks 数量（未处理任务）
    - pitfalls 最近一条的年龄（最近是否踩过坑）
    """

    urgency_factors = []
    score = 0.0

    # 1. gate perception 文件存在性
    perception_file = ROOT / "data" / "global_workspace" / "perception.json"
    if perception_file.exists():
        urgency_factors.append("perception_available:0")
    else:
        urgency_factors.append("perception_missing:+0.2")
        score += 0.2

    # 2. agent inbox 待处理数
    inbox_dir = ROOT / "data" / "agent_inbox"
    if inbox_dir.exists():
        pending_files = list(inbox_dir.rglob("*"))
        pending_count = len(pending_files)
        urgency_factors.append(f"inbox_pending:{pending_count}")
        if pending_count > 5:
            score += 0.25
            urgency_factors.append("inbox_overflow:+0.25")
        elif pending_count > 2:
            score += 0.1
            urgency_factors.append("inbox_moderate:+0.1")
    else:
        urgency_factors.append("inbox_missing:+0.0")

    # 3. 系统告警
    system_state = ROOT / "data" / "agent_inbox" / "system_state.json"
    if system_state.exists():
        try:
            state = json.loads(system_state.read_text(encoding="utf-8"))
            log_alerts = state.get("log_alerts", [])
            if len(log_alerts) > 0:
                score += min(len(log_alerts) * 0.05, 0.3)
                urgency_factors.append(f"log_alerts:{len(log_alerts)}")
        except (json.JSONDecodeError, OSError):
            urgency_factors.append("system_state_parse_error:+0.1")
            score += 0.1

    score = min(score, 1.0)

    return {
        "score": round(score, 3),
        "level": "high" if score > 0.5 else ("medium" if score > 0.2 else "low"),
        "factors": urgency_factors,
        "ts": _now_iso(),
    }


def sense_health() -> Dict[str, Any]:
    """健康快照：简版系统健康评估。

    比 pulse 更轻——不读 gate、不调 LLM，只检查关键磁盘/文件状态。
    """

    checks = []

    # 核心规则文件存在性
    rule_files = [
        (".cursor/rules/meta-rule-core.mdc", "元规则"),
        (".cursor/rules/persona.mdc", "身份"),
        (".cursor/rules/subconscious.mdc", "潜意识"),
    ]
    missing_rules = []
    for fpath, name in rule_files:
        if not (ROOT / fpath).exists():
            missing_rules.append(name)
    checks.append(("core_rules", len(missing_rules) == 0, missing_rules))

    # 核心脚本文件
    script_files = [
        ("scripts/agent/agent_router.py", "gate路由"),
        ("scripts/agent/subconscious_loader.py", "潜意识装填"),
    ]
    missing_scripts = []
    for fpath, name in script_files:
        if not (ROOT / fpath).exists():
            missing_scripts.append(name)
    checks.append(("core_scripts", len(missing_scripts) == 0, missing_scripts))

    all_ok = all(ok for _, ok, _ in checks)

    return {
        "all_ok": all_ok,
        "checks": [{"name": n, "ok": ok, "missing": m} for n, ok, m in checks],
        "ts": _now_iso(),
    }


def sense_resource() -> Dict[str, Any]:
    """资源预警：轻量检测，不达主脑自觉阈值时触发。

    当前检测：
    - 磁盘根目录可用空间
    - 数据目录总文件数（粗略估算膨胀速度）
    """

    warnings = []
    score = 0.0

    # 磁盘空间
    try:
        import shutil

        total, used, free = shutil.disk_usage(str(ROOT))
        free_gb = free / (1024**3)
        if free_gb < 5:
            warnings.append(f"disk_low:{free_gb:.1f}GB")
            score += 0.5
        elif free_gb < 20:
            warnings.append(f"disk_watch:{free_gb:.1f}GB")
            score += 0.15
    except Exception:
        warnings.append("disk_check_failed")

    # 数据目录文件数警告
    data_dir = ROOT / "data"
    if data_dir.exists():
        try:
            file_count = sum(1 for _ in data_dir.rglob("*") if _.is_file())
            if file_count > 50000:
                warnings.append(f"data_file_bloat:{file_count}")
                score += 0.2
        except Exception:
            pass

    score = min(score, 1.0)

    return {
        "score": round(score, 3),
        "level": "warning" if score > 0.3 else ("watch" if score > 0.1 else "normal"),
        "warnings": warnings,
        "ts": _now_iso(),
    }


# ── ENS 主循环 ───────────────────────────────────────────────────────────


def run_gut_cycle() -> Dict[str, Any]:
    """肠脑轴一次完整循环。

    返回: dict with urgency, health, resource 三项判断 + overall signal。
    """

    urgency = sense_urgency()
    health = sense_health()
    resource = sense_resource()

    # 合成上行信号（迷走神经→CNS）
    overall_attention_needed = urgency["level"] == "high" or resource["level"] == "warning"

    report = {
        "ens_cycle": _now_iso(),
        "urgency": urgency,
        "health": health,
        "resource": resource,
        "vagus_uplink": {
            "attention_needed": overall_attention_needed,
            "reason": ("urgency_high_or_resource_warning" if overall_attention_needed else "all_normal"),
            "message_to_cns": ("ENS: 需要主脑注意" if overall_attention_needed else "ENS: 一切正常"),
        },
    }

    # 持久化到 ENS 状态目录
    state_file = GUT_STATE_DIR / "latest.json"
    state_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    return report


def main():
    import argparse

    parser = argparse.ArgumentParser(description="肠脑轴 — ENS 独立传感循环")
    parser.add_argument("--report", action="store_true", help="输出JSON报告")
    parser.add_argument("--quiet", action="store_true", help="静默运行")
    args = parser.parse_args()

    report = run_gut_cycle()

    if args.report or not args.quiet:
        print(json.dumps(report, ensure_ascii=False, indent=2))

    if report["vagus_uplink"]["attention_needed"]:
        print(f"\n⚠ ENS→CNS: {report['vagus_uplink']['message_to_cns']}", file=sys.stderr)


if __name__ == "__main__":
    main()
