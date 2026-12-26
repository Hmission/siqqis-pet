#!/usr/bin/env python3
"""eng-self-heal-medic · ledger.jsonl schema 预提交校验

SSOT: docs/platform/SIQQIS_SYSTEM_SELF_HEAL_DESIGN.md
SOP:  docs/sop/SELF_HEAL_MEDIC_SOP.md

校验 data/self_heal/ledger.jsonl 每行（或暂存区里的改动行）：
  必填 · ts / symptom / tier / outcome / source
  枚举 · tier ∈ {0, 1, "0", "1", "escalate"}
        outcome ∈ {"ok", "fail", "dry_run", "escalate", "escalate_tier1", "gate_missing", "tier0_plan"}

退出码：
  0 = 全合规（或空文件）
  1 = schema 违规（列出所有行号 + 问题）
  2 = 运行异常
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List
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

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "data" / "self_heal" / "ledger.jsonl"

REQUIRED = {"ts", "symptom", "tier", "outcome", "source"}
TIER_OK = {0, 1, "0", "1", "escalate"}
OUTCOME_OK = {"ok", "fail", "dry_run", "escalate", "escalate_tier1", "gate_missing", "tier0_plan"}


def _validate_line(lineno: int, line: str) -> List[str]:
    line = line.strip()
    if not line:
        return []
    try:
        d = json.loads(line)
    except json.JSONDecodeError as e:
        return [f"line {lineno}: JSON decode error · {e}"]
    probs: List[str] = []
    missing = REQUIRED - set(d.keys())
    if missing:
        probs.append(f"line {lineno}: 缺字段 {sorted(missing)}")
    if "tier" in d and d["tier"] not in TIER_OK:
        probs.append(f"line {lineno}: tier={d['tier']} 不在 {TIER_OK}")
    if "outcome" in d and d["outcome"] not in OUTCOME_OK:
        probs.append(f"line {lineno}: outcome={d['outcome']} 不在 {OUTCOME_OK}")
    return probs


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default=str(LEDGER))
    args = ap.parse_args(argv)
    p = Path(args.path)
    if not p.exists():
        print(f"[self_heal_ledger_schema] ✓ ledger 不存在（空）· {p}")
        return 0
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception as exc:
        print(f"[self_heal_ledger_schema] 读 ledger 异常 · {exc}", file=sys.stderr)
        return 2
    probs: List[str] = []
    for i, line in enumerate(lines, start=1):
        probs.extend(_validate_line(i, line))
    if probs:
        print("[self_heal_ledger_schema] ❌ schema 违规：")
        for m in probs:
            print(f"  · {m}")
        print(f"  共 {len(probs)} 处 · 扫 {len(lines)} 行")
        return 1
    print(f"[self_heal_ledger_schema] ✓ {len(lines)} 行全合规")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
