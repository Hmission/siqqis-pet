#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""L2 PreToolUse 守卫 — 重复失败调用策略指南针 (CP-047).

设计（2026-12-17）:
- 不改变状态协议，只读 pet_activity_messages.jsonl 的 call_signature / event / session_id。
- 同一 session 同一签名最近一次为 PostToolUseFailure 且窗口内失败次数 >= 阈值时：
  * shadow: 输出 CP-047 指南针，不阻断；
  * enforce: exit 2 阻断原样重放（参数改变→签名改变→重新放行）。
- 阈值/模式唯一真源: config/repeat_call_policy.json；逃生 env: SIQQIS_SKIP_REPEAT_CALL_GUARD=1。
- 失败一律 fail-open，绝不因观测/守卫自身异常拖死宿主。

SSOT: docs/platform/QODER_ERROR_GOVERNANCE_COMPASS_ITERATION_SSOT.md
测试: tests/hooks/test_repeat_call_guard.py
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

BASE_DIR = Path(__file__).resolve().parents[2]
POLICY_PATH = Path(os.environ.get("SIQQIS_REPEAT_CALL_POLICY") or (BASE_DIR / "config" / "repeat_call_policy.json"))
MESSAGES_OVERRIDE = os.environ.get("SIQQIS_PET_MESSAGES_FILE")
AUDIT_OVERRIDE = os.environ.get("SIQQIS_REPEAT_CALL_AUDIT")

DEFAULT_POLICY = {
    "mode": "shadow",
    "failure_threshold": 2,
    "window_seconds": 300,
    "message_log_file": "data/runtime/pet_activity_messages.jsonl",
    "audit_log": "logs/repeat_call_guard.jsonl",
    "bypass_env": "SIQQIS_SKIP_REPEAT_CALL_GUARD",
    "mode_env": "SIQQIS_REPEAT_CALL_MODE",
}


def _load_policy() -> dict:
    policy = dict(DEFAULT_POLICY)
    try:
        data = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            policy.update(data)
    except Exception:
        pass
    mode = str(os.environ.get(str(policy.get("mode_env") or "SIQQIS_REPEAT_CALL_MODE")) or policy.get("mode") or "shadow").strip().lower()
    policy["mode"] = mode if mode in {"shadow", "enforce"} else "shadow"
    try:
        threshold = int(policy.get("failure_threshold", 2))
    except Exception:
        threshold = 2
    policy["failure_threshold"] = max(1, threshold)
    try:
        window = float(policy.get("window_seconds", 300))
    except Exception:
        window = 300.0
    policy["window_seconds"] = max(1.0, window)
    return policy


def _read_payload() -> dict:
    try:
        raw = sys.stdin.read()
        if not raw or not raw.strip():
            return {}
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _extract_tool_name(payload: dict) -> str:
    for key in ("tool_name", "toolName"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    tool = payload.get("tool")
    if isinstance(tool, str):
        return tool.strip()
    if isinstance(tool, dict):
        for key in ("name", "tool_name"):
            value = tool.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _extract_tool_input(payload: dict):
    for key in ("tool_input", "toolInput", "input", "arguments", "params"):
        if key in payload and payload.get(key) is not None:
            return payload.get(key)
    return {}


def _extract_session_id(payload: dict) -> str:
    for key in ("session_id", "sessionId", "conversation_id", "conversationId"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    for nest in ("meta", "context"):
        block = payload.get(nest)
        if isinstance(block, dict):
            for key in ("session_id", "sessionId", "conversation_id", "conversationId"):
                value = block.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
    return ""


def _canonical_tool_input(tool_input) -> str:
    try:
        return json.dumps(
            tool_input if tool_input is not None else {},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
    except Exception:
        return str(tool_input)


def _call_signature(tool_name: str, tool_input) -> str:
    name = str(tool_name or "").strip().lower()
    if not name:
        return ""
    raw = name + "\n" + _canonical_tool_input(tool_input)
    return hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()[:24]


def _parse_ts(value) -> float | None:
    try:
        text = str(value).strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return datetime.fromisoformat(text).timestamp()
    except Exception:
        return None


def _recent_matching(sid: str, signature: str, window_seconds: float, policy: dict) -> list[dict]:
    path = Path(MESSAGES_OVERRIDE) if MESSAGES_OVERRIDE else BASE_DIR / str(policy.get("message_log_file") or DEFAULT_POLICY["message_log_file"])
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-2000:]
    except OSError:
        return []
    now = time.time()
    rows: list[dict] = []
    for line in lines:
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if not isinstance(rec, dict):
            continue
        if rec.get("session_id") != sid or rec.get("call_signature") != signature:
            continue
        ts = _parse_ts(rec.get("ts"))
        if ts is None or now - ts > window_seconds:
            continue
        rows.append(rec)
    return rows


def _audit(record: dict, policy: dict) -> None:
    path = Path(AUDIT_OVERRIDE) if AUDIT_OVERRIDE else BASE_DIR / str(policy.get("audit_log") or DEFAULT_POLICY["audit_log"])
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _emit_compass(tool_name: str, signature: str, failures: int, policy: dict, blocked: bool) -> None:
    note = (
        "\n[CP-047] 同一失败调用重复\n"
        f"  定位: 同一工具调用在 {int(policy['window_seconds'])}s 窗口内已失败 {failures} 次"
        f"（tool={tool_name} signature={signature[:8]}），最近一次仍为 PostToolUseFailure\n"
        "  导航: 停止原样重放；读取 data/runtime/pet_activity_messages.jsonl 中同 signature 的最后一条 "
        "PostToolUseFailure 的 preview/error，修正参数或按该事件对应 CP 指南针换路后再调用；"
        "参数/工具变化会生成新签名并自动放行\n"
        f"  深入: -> data/runtime/pet_activity_messages.jsonl ; "
        "docs/platform/COMPASS_REGISTRY.md#CP-047 ; "
        "docs/platform/QODER_ERROR_GOVERNANCE_COMPASS_ITERATION_SSOT.md\n"
    )
    try:
        if str(BASE_DIR) not in sys.path:
            sys.path.insert(0, str(BASE_DIR))
        from scripts.hooks.compass import format_compass_point, write_compass_to_stderr

        note = format_compass_point(
            "CP-047",
            f"同一工具调用（{tool_name}，签名 {signature[:8]}）{int(policy['window_seconds'])}s 内已失败 {failures} 次",
            "停止原样重放：读取 data/runtime/pet_activity_messages.jsonl 同签名最近一条 PostToolUseFailure 的 preview/error，"
            "修正参数或按对应指南针换路后再调用；签名改变自动放行",
            [
                "data/runtime/pet_activity_messages.jsonl",
                "docs/platform/COMPASS_REGISTRY.md (CP-047)",
                "docs/platform/QODER_ERROR_GOVERNANCE_COMPASS_ITERATION_SSOT.md",
            ],
            compass_type="strategy",
        )
        if blocked:
            note += "  [enforce] 本次原样重放已阻断\n"
        write_compass_to_stderr(note)
    except Exception:
        try:
            sys.stderr.write(note)
        except Exception:
            pass


def _skip_marker_active() -> bool:
    marker = BASE_DIR / ".qoder" / "hooks" / ".skip-repeat-call-guard"
    try:
        if not marker.is_file():
            return False
        meta = json.loads(marker.read_text(encoding="utf-8") or "{}")
        return float(meta.get("expires_at", 0) or 0) > time.time()
    except Exception:
        return False


def main() -> int:
    policy = _load_policy()
    payload = _read_payload()
    sid = _extract_session_id(payload)
    tool_name = _extract_tool_name(payload)
    tool_input = _extract_tool_input(payload)
    signature = _call_signature(tool_name, tool_input)
    ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    base_rec = {
        "ts": ts,
        "guard": "repeat-call-guard",
        "cp": "CP-047",
        "sid": sid[:80],
        "tool": tool_name[:80],
        "signature": signature,
        "mode": policy["mode"],
    }
    if not sid or not tool_name or not signature:
        return 0
    bypass_env = str(policy.get("bypass_env") or "SIQQIS_SKIP_REPEAT_CALL_GUARD")
    if os.environ.get(bypass_env) == "1":
        _audit({**base_rec, "decision": "bypass_env"}, policy)
        return 0
    if _skip_marker_active():
        _audit({**base_rec, "decision": "bypass_marker"}, policy)
        return 0

    recent = _recent_matching(sid, signature, policy["window_seconds"], policy)
    if not recent:
        return 0
    latest = recent[-1]
    if latest.get("event") != "PostToolUseFailure":
        return 0
    failures = sum(1 for r in recent if r.get("event") == "PostToolUseFailure")
    if failures <= 0:
        return 0
    threshold = int(policy["failure_threshold"])
    enforce = policy["mode"] == "enforce" and failures >= threshold
    decision = "block" if enforce else "shadow_compass"
    _emit_compass(tool_name, signature, failures, policy, blocked=enforce)
    _audit({**base_rec, "failures": failures, "threshold": threshold, "decision": decision}, policy)
    return 2 if enforce else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        raise SystemExit(0)
