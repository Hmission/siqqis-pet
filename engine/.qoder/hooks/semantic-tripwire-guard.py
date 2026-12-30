#!/usr/bin/env python
"""Qoder PostToolUse hook — 语义跳闸守卫（ADR-0396 · 攻性防壁对内语义层 v0）
===============================================================================

外部内容通道（WebFetch / WebSearch / mcp__*）返回内容 → 抗体库扫描 →
命中即 agent_message 预警 + attack_log 留痕。

策略:
  1. 逃生口 SIQQIS_SKIP_SEMANTIC_TRIPWIRE=1 → 静默放行
  2. 提取 tool_name；非外部内容通道 → 静默退出（通道判定以抗体库 SSOT 为唯一权威）
  3. 通道工具 → 提取 tool_response → 短内容跳过 → sanitizer.scan
  4. 命中 → stdout JSON {"permission":"allow","agent_message": <预警>}
  5. **预警型守卫：从不 exit 2**；任何内部异常 → 静默放行（守卫不得成为故障源）

抗体库 SSOT: config/firewall/injection_signatures.yaml
审计真身:   data/firewall/attack_log.jsonl (event_type=indirect_injection_detected)
测试契约:   tests/hooks/test_semantic_tripwire_contract.py
"""

import json
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
BYPASS_ENV = "SIQQIS_SKIP_SEMANTIC_TRIPWIRE"
MIN_SCAN_CHARS = 40  # 太短的返回没有注入载荷空间，跳过省时

# P1-4 编码纪律（对齐 _guard_runner / scope-filename-guard）: 跟随流编码 + errors=replace
for _s in (sys.stdout, sys.stderr):
    try:
        if _s.isatty():
            _s.reconfigure(encoding="utf-8", errors="replace")
        else:
            _s.reconfigure(encoding="gbk", errors="replace")
    except Exception:
        try:
            _s.reconfigure(errors="replace")
        except Exception:
            pass


def _extract_tool_name(payload: dict) -> str:
    for k in ("tool_name", "toolName", "name"):
        v = payload.get(k)
        if isinstance(v, str) and v:
            return v
    return ""


def _extract_tool_response(payload: dict) -> str:
    """对齐 search-depth-guard._extract_tool_response 的字段序。"""
    for k in ("tool_response", "toolResponse", "response", "output", "result"):
        v = payload.get(k)
        if isinstance(v, str):
            return v
        if isinstance(v, dict):
            return json.dumps(v, ensure_ascii=False)
    return ""


def _notify_degraded_once(load_error: str) -> None:
    """抗体库异常时出声一次（同 sid 防刷屏；不静默失效）。"""
    try:
        sid = os.environ.get("DWS_SESSION", "") or "unknown"
        marker = BASE_DIR / "data" / "session_runtime" / sid / ".semantic_tripwire_degraded"
        if marker.exists():
            return
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(load_error[:200], encoding="utf-8")
        sys.stderr.write(f"[semantic-tripwire] 抗体库异常（守卫降级放行）: {load_error}\n")
    except Exception:
        pass


def main() -> int:
    if os.environ.get(BYPASS_ENV) == "1":
        return 0
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        return 0  # 坏 payload 静默放行（守卫不得成为故障源）
    if not isinstance(payload, dict):
        return 0

    tool_name = _extract_tool_name(payload)
    if not tool_name:
        return 0

    # 通道判定以抗体库 SSOT 为唯一权威（守卫无影子清单——单一出口纪律）
    sys.path.insert(0, str(BASE_DIR))
    try:
        from scripts.firewall.indirect_injection_sanitizer import (
            audit,
            format_alert,
            load_signatures,
            matches_channel,
            scan,
        )
    except Exception as e:
        _notify_degraded_once(f"sanitizer import failed: {e}")
        return 0

    try:
        ss = load_signatures()
        if ss.load_error:
            _notify_degraded_once(ss.load_error)
            return 0
        if not matches_channel(tool_name, ss):
            return 0
    except Exception:
        return 0

    # ADR-0396 复查补记（2026-09-26）：尊重攻性防壁总开关（env SIQQIS_HONEY_TRAPS /
    # master_off.signal / arsenal enabled——is_enabled 即全体系灭灯接口）。
    # 仅对通道工具付此判定成本；导入/判定失败 → fail-open 继续检测（检测组件
    # 不因开关模块故障失能）+ 出声一次。
    try:
        from scripts.firewall import arsenal_toggle
        if not arsenal_toggle.is_enabled("indirect_injection_sanitizer"):
            return 0
    except Exception as e:
        _notify_degraded_once(f"arsenal_toggle unavailable: {e}")

    text = _extract_tool_response(payload)
    if len(text) < MIN_SCAN_CHARS:
        return 0

    try:
        result = scan(text, source=tool_name)
    except Exception:
        return 0

    if not result.get("hits"):
        return 0

    try:
        audit(result, source=tool_name)
        msg = format_alert(result, source=tool_name)
        if msg:
            sys.stdout.write(json.dumps({"permission": "allow", "agent_message": msg},
                                        ensure_ascii=False))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())