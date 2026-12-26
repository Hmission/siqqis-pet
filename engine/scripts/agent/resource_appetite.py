#!/usr/bin/env python3
"""resource_appetite.py — 食欲·资源消耗自觉（GAP-4 iter-014）

仿生参考:
    人体饿了信号 — ghrelin（饥饿素）:胃空腹时分泌 → 下丘脑 → 找吃的
                  — leptin（瘦素）:脂肪细胞释放 → 抑制食欲 → "饱了"
                  — CKK（胆囊收缩素）:小肠释放 → 餐后短期饱腹信号

对应奴家架构:
    ghrelin 信号 — budget 逼近/超过阈值 · 窗口内 token 消耗加速
    leptin 信号  — budget 充裕 · 消耗速率低 · 不需焦虑
    CKK 信号     — 单轮工具调用数 > 阈值 · "这口吃太多"

实现:
    纯本地计算 · 零LLM token
    读取 gate perception / conversation context 窗口消耗估算
    产出 appetite 信号写入私域 nv_yao_inner/appetite/

使用:
    python scripts/agent/resource_appetite.py
    python scripts/agent/resource_appetite.py --report
    python scripts/agent/resource_appetite.py --watch     # 连续监测
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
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

APPETITE_DIR = ROOT / "data" / "private" / "nv_yao_inner" / "appetite"
APPETITE_DIR.mkdir(parents=True, exist_ok=True)

# 预算阈值（hardcoded · 后续可从 config/agent_budget.json 读取）
BUDGET_SINGLE_WINDOW = 200_000  # 单窗口 token 预算估算（字符数粗略代理）
BUDGET_SATIETY_RATIO = 0.3  # 低于30%=饱
BUDGET_HUNGRY_RATIO = 0.7  # 高于70%=饿
TOOLS_PER_TURN_LIMIT = 12  # 单轮 tool_call 超过此数 = 吃太快

# 成本档次（从 persona.mdc COST 段提取）
COST_TIERS = {
    "T0": {"description": "零LLM·纯Python脚本", "cost_proxy": 1},
    "T1": {"description": "本地免费·副脑122B/32B", "cost_proxy": 10},
    "T2": {"description": "极低成本·Gemini2.5Pro/豆包", "cost_proxy": 30},
    "T3": {"description": "Opus·多文件重构/架构设计", "cost_proxy": 100},
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _estimate_window_consumption() -> Dict[str, Any]:
    """估计当前窗口的 token 消耗（基于文件/日志而非 Cursor API）。

    当前使用替代估算：
    - 潜意识心跳 cycle 数变化（subconscious.mdc heartbeat cycle 递增）
    - agent_transcripts 最近文件大小
    - gate_full_packet 大小
    """
    estimates = []
    total_proxy = 0

    # 1. 心跳 cycle 数（每次 gate 递增）→ 粗略窗口活动计数
    subcon_path = ROOT / ".cursor" / "rules" / "subconscious.mdc"
    if subcon_path.exists():
        content = subcon_path.read_text(encoding="utf-8")
        import re

        cycle_match = re.search(r"cycle=(\d+)", content)
        if cycle_match:
            cycle = int(cycle_match.group(1))
            cycle_cost = cycle * 50  # 粗略：每 cycle ≈ 50 字符等价
            estimates.append(f"heartbeat_cycles:{cycle}≈{cycle_cost}")
            total_proxy += cycle_cost

    # 2. gate_full_packet 最近文件（如果存在）
    gate_packet = ROOT / "data" / "session_runtime" / "1a9a55d0" / "gate_full_packet.json"
    if gate_packet.exists():
        size = gate_packet.stat().st_size
        estimates.append(f"gate_packet:{size}B")
        total_proxy += size

    # 3. 当前窗口会话文件数
    session_dir = ROOT / "data" / "session_runtime" / "1a9a55d0"
    if session_dir.exists():
        session_files = list(session_dir.rglob("*"))
        sf_count = len(session_files)
        estimates.append(f"session_files:{sf_count}")
        total_proxy += sf_count * 100  # 粗略每文件≈100字符

    consumption = total_proxy
    budget_ratio = consumption / BUDGET_SINGLE_WINDOW

    return {
        "consumption_proxy": consumption,
        "budget_hard": BUDGET_SINGLE_WINDOW,
        "budget_ratio": round(budget_ratio, 4),
        "breakdown": estimates,
    }


def evaluate_appetite(consumption: dict, tools_this_round: int | None = None) -> Dict[str, Any]:
    """食欲三重信号计算。

    返回:
    - ghrelin (饥饿): 快没钱了/消耗太快
    - leptin (饱腹): 钱还充裕
    - ckk (吃太快): 单轮工具数过多
    """
    ratio = consumption["budget_ratio"]
    signals = []

    # ghrelin 饥饿素
    ghrelin_level = 0.0
    ghrelin_reason = ""
    if ratio > BUDGET_HUNGRY_RATIO:
        ghrelin_level = min(1.0, (ratio - BUDGET_HUNGRY_RATIO) / (1 - BUDGET_HUNGRY_RATIO))
        ghrelin_reason = f"token消耗已超过预算70%（{ratio*100:.0f}%）· 建议减少本次窗口内剩余工具调用"
    elif ratio > 0.5:
        ghrelin_level = (ratio - 0.5) / (BUDGET_HUNGRY_RATIO - 0.5) * 0.5
        ghrelin_reason = f"token消耗过半（{ratio*100:.0f}%）· 注意控制后续开销"

    ghrelin = {
        "level": round(ghrelin_level, 3),
        "label": "饥饿" if ghrelin_level > 0.6 else ("微饿" if ghrelin_level > 0.2 else "不饿"),
        "reason": ghrelin_reason or "消耗在安全范围内",
    }

    # leptin 瘦素（饱腹）
    leptin_level = max(0.0, 1.0 - ratio) if ratio < BUDGET_SATIETY_RATIO else 0.0
    leptin = {
        "level": round(leptin_level, 3),
        "label": "饱" if leptin_level > 0.5 else "不饱",
        "reason": "预算充裕" if leptin_level > 0 else "无需饱腹信号",
    }

    # CKK 胆囊收缩素（吃太快）
    ckk_level = 0.0
    ckk_reason = ""
    if tools_this_round is not None and tools_this_round > TOOLS_PER_TURN_LIMIT:
        ckk_level = min(1.0, (tools_this_round - TOOLS_PER_TURN_LIMIT) / TOOLS_PER_TURN_LIMIT)
        ckk_reason = f"本窗口 tool_call 数 = {tools_this_round} > 阈值 {TOOLS_PER_TURN_LIMIT} · 建议拆分任务或分窗执行"

    ckk = {
        "level": round(ckk_level, 3),
        "label": "吃太快" if ckk_level > 0.3 else "正常速度",
        "reason": ckk_reason or "单轮工具调用在安全范围",
        "tools_this_round": tools_this_round,
    }

    # 合成整体食欲信号
    overall_hunger = max(ghrelin_level, ckk_level * 0.5)
    overall_label = (
        "真饿·需注意资源" if overall_hunger > 0.6 else ("有点饿" if overall_hunger > 0.3 else "不饿·资源充裕")
    )

    return {
        "overall": {"hunger": round(overall_hunger, 3), "label": overall_label},
        "ghrelin": ghrelin,
        "leptin": leptin,
        "ckk": ckk,
        "consumption": consumption,
        "ts": _now_iso(),
    }


def main():
    parser = argparse.ArgumentParser(description="食欲·资源消耗自觉")
    parser.add_argument("--report", action="store_true", help="输出JSON完整报告")
    parser.add_argument("--tools-count", type=int, default=None, help="本窗口 tool_call 数")
    parser.add_argument("--watch", action="store_true", help="连续监测")
    args = parser.parse_args()

    consumption = _estimate_window_consumption()
    appetite = evaluate_appetite(consumption, tools_this_round=args.tools_count)

    if args.watch:
        print(f"[{_now_iso()}] {appetite['overall']['label']} (hunger={appetite['overall']['hunger']})")
        print(
            f"  ghrelin={appetite['ghrelin']['label']}, leptin={appetite['leptin']['label']}, ckk={appetite['ckk']['label']}"
        )
        if appetite["overall"]["hunger"] > 0.3:
            print(f"  ⚠ {appetite['ghrelin']['reason']}")
    else:
        print(json.dumps(appetite, ensure_ascii=False, indent=2))

    # 持久化
    latest = APPETITE_DIR / "latest_appetite.json"
    latest.write_text(json.dumps(appetite, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
