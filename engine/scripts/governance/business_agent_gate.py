"""
business_agent_gate.py — L2 业务智能体三门统一拦截器（W1-04 真实版）

对齐 SIQQIS_BUSINESS_AGENT_AI_NATIVE_UPGRADE_SSOT v0.3 §五.2/5.3/5.4。
接入：mdc（潜意识规则，策略真相源）+ projection_contract（契约真相源）+ CCN（内容检查节点兜底）。

三门职责：
  GATE_A (gate_a · §五.2 业务开工门)
    - caller ∈ rbac_callers
    - intent.kind ∈ §INTENT_SCOPE.allowed_intents
    - intent.kind ∉ §INTENT_SCOPE.forbidden_intents（通配支持）
    - task_scope.declared
    - projection_contract._meta.status ∈ {v1_production, v2_production, ...}
    - fail_budget 初值合法（max_steps / max_tokens）
    - （可选）PII 敏感度粗检（pii_sensitivity != high 时跳过）

  GATE_B (gate_b · §五.3 业务执行门 · 每步)
    - tool ∈ tool_whitelist
    - tool ∉ §TOOLS_WHITELIST.forbidden_tools
    - write_paths 前缀 ⊆ rbac_write_paths ∧ ∉ §WRITE_PATHS.deny
    - current_steps < max_steps ∧ current_tokens < max_tokens_per_episode
    - step_evidence.hash 链完整（input_hash / output_hash 非空）

  GATE_C (gate_c · §五.4 业务闭环门)
    - dod.correctness_signals 全数命中
    - biz_chain_trace 七段齐全
    - replay_ready
    - subgoal_hit >= 1

失败返回结构：
  {"pass": False, "reason": "<code>", "details": {...}}

CLI：
  python scripts/governance/business_agent_gate.py --agent dispatch --gate a --payload '{"caller":"king","intent":{"kind":"rebalance_lane","task_scope":{"lane":"L1"}}}'
  python scripts/governance/business_agent_gate.py --agent dispatch --gate b --payload '{"tool":"api.queue_lookup","write_path":null,"current_steps":2,"current_tokens":400,"step_evidence":{"input_hash":"x","output_hash":"y"}}'
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from scripts.thinking.thinking_framework_pulse import suggest_for_context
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

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
RULES_DIR = PROJECT_ROOT / ".cursor" / "rules"
PACKS_ROOT = PROJECT_ROOT / "data" / "siqqis_core_capability_exports" / "capability_packs"

_CAP_PACK_BY_AGENT: Dict[str, str] = {
    "dispatch": "dispatch.queue_strategy_pack.v2",
    "dazhi": "dazhi.summary_pack.v1",
    "plumber": "plumber.wiring_diagnosis.v1",
    "director_review": "director_review.decision_flow_pack.v2",
    "director_editing": "director_editing.auto_edit_pack.v2",
    "creative": "creative.task_structuring.v1",
}

GateResult = Dict[str, Any]


def _fail(code: str, **details: Any) -> GateResult:
    # 思考框架星图接线：门禁红灯统一推荐 gate_diagnosis 节点
    # 锚: docs/sop/THINKING_FRAMEWORK_PROGRAMMATIC_WIRING_SOP.md §B
    context_hint = " ".join(str(v) for v in details.values() if isinstance(v, (str, int, float)))[:240]
    extra = suggest_for_context(context_hint, top_n=2) if context_hint else []
    return {
        "pass": False,
        "reason": code,
        "details": details,
        "recommended_framework_node": "gate_diagnosis",
        "recommended_framework_nodes": extra,
        "framework_advisory": {
            "mode": "advisory",
            "hardening_ready": False,
            "note": "先提示观察，不阻断主流程",
        },
        "framework_hint": (
            "红灯先读门禁定义 · 问它担心什么 · " "python scripts/thinking/think_tool.py show gate_diagnosis"
        ),
    }


def _ok(reason: str = "ok", **details: Any) -> GateResult:
    return {"pass": True, "reason": reason, "details": details}


# ---------------------------------------------------------------------------
# Loader：mdc + projection_contract
# ---------------------------------------------------------------------------
def _load_projection_contract(agent_id: str) -> Optional[Dict[str, Any]]:
    pack_name = _CAP_PACK_BY_AGENT.get(agent_id)
    if not pack_name:
        return None
    contract_path = PACKS_ROOT / pack_name / "projection_contract.json"
    if not contract_path.exists():
        return None
    try:
        return json.loads(contract_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _load_mdc(agent_id: str) -> Optional[str]:
    mdc_candidates = {
        "dispatch": RULES_DIR / "business_dispatch.mdc",
        "dazhi": RULES_DIR / "business_dazhi.mdc",
        "plumber": RULES_DIR / "business_plumber.mdc",
        "director_review": RULES_DIR / "business_director_review.mdc",
        "director_editing": RULES_DIR / "business_director_editing.mdc",
        "meiyu": RULES_DIR / "business_meiyu.mdc",
    }
    path = mdc_candidates.get(agent_id)
    if not path or not path.exists():
        return None
    return path.read_text(encoding="utf-8")


_INTENT_ALLOWED_RE = re.compile(r"allowed_intents:\s*((?:\s*-\s*[^\n]+\n?)+)", re.MULTILINE)
_INTENT_FORBIDDEN_RE = re.compile(r"forbidden_intents:\s*((?:\s*-\s*[^\n]+\n?)+)", re.MULTILINE)
_TOOLS_FORBIDDEN_RE = re.compile(r"forbidden_tools:\s*((?:\s*-\s*[^\n]+\n?)+)", re.MULTILINE)
_WRITE_DENY_RE = re.compile(r"deny:\s*((?:\s*-\s*[^\n]+\n?)+)", re.MULTILINE)


def _extract_list(block: str) -> List[str]:
    items: List[str] = []
    for line in block.splitlines():
        line = line.strip()
        if not line.startswith("-"):
            continue
        val = line[1:].strip()
        if "#" in val:
            val = val.split("#", 1)[0].rstrip()
        val = val.strip().strip('"').strip("'").strip()
        if val:
            items.append(val)
    return items


def _parse_mdc_lists(mdc: str) -> Dict[str, List[str]]:
    out: Dict[str, List[str]] = {
        "allowed_intents": [],
        "forbidden_intents": [],
        "forbidden_tools": [],
        "deny_write_paths": [],
    }
    if not mdc:
        return out
    m = _INTENT_ALLOWED_RE.search(mdc)
    if m:
        out["allowed_intents"] = _extract_list(m.group(1))
    m = _INTENT_FORBIDDEN_RE.search(mdc)
    if m:
        out["forbidden_intents"] = _extract_list(m.group(1))
    m = _TOOLS_FORBIDDEN_RE.search(mdc)
    if m:
        out["forbidden_tools"] = _extract_list(m.group(1))
    m = _WRITE_DENY_RE.search(mdc)
    if m:
        out["deny_write_paths"] = _extract_list(m.group(1))
    return out


def _match_any(value: str, patterns: List[str]) -> Tuple[bool, Optional[str]]:
    for p in patterns:
        if fnmatch.fnmatchcase(value, p):
            return True, p
    return False, None


def _path_has_prefix(path: str, prefixes: List[str]) -> Tuple[bool, Optional[str]]:
    for p in prefixes:
        if path.startswith(p):
            return True, p
    return False, None


# ---------------------------------------------------------------------------
# GATE_A
# ---------------------------------------------------------------------------
def gate_a(agent_id: str, intent: Dict[str, Any] | None = None) -> GateResult:
    intent = intent or {}
    contract = _load_projection_contract(agent_id)
    if not contract:
        return _fail("projection_contract_missing", agent_id=agent_id)

    mdc_text = _load_mdc(agent_id) or ""
    mdc_lists = _parse_mdc_lists(mdc_text)

    meta_status = (contract.get("_meta") or {}).get("status", "")
    if not meta_status.startswith("v") or meta_status == "w0_skeleton":
        return _fail(
            "projection_contract_not_production",
            status=meta_status,
            agent_id=agent_id,
            note="v1+ 才允许开工；W0 骨架请先走 W1-01/02",
        )

    caller = intent.get("caller")
    allowed_callers = contract.get("rbac_callers") or []
    if caller and caller not in allowed_callers:
        return _fail("caller_not_authorized", caller=caller, allowed=allowed_callers)

    intent_kind = (
        (intent.get("intent") or {}).get("kind")
        if isinstance(intent.get("intent"), dict)
        else intent.get("intent_kind")
    )
    if intent_kind:
        forbidden = mdc_lists["forbidden_intents"]
        hit, pat = _match_any(intent_kind, forbidden)
        if hit:
            return _fail("intent_forbidden", intent=intent_kind, matched_pattern=pat)
        allowed = mdc_lists["allowed_intents"]
        if allowed:
            if intent_kind not in allowed:
                return _fail("intent_not_in_allowlist", intent=intent_kind, allowed=allowed)

    task_scope = (
        (intent.get("intent") or {}).get("task_scope")
        if isinstance(intent.get("intent"), dict)
        else intent.get("task_scope")
    )
    if task_scope is None:
        return _fail("task_scope_not_declared", hint="intent.task_scope / task_scope 任一需声明")

    max_steps = contract.get("max_steps")
    max_tokens = contract.get("max_tokens_per_episode")
    budget = intent.get("fail_budget") or {}
    attempts = budget.get("attempts", 1)
    if attempts > 3:
        return _fail("fail_budget_attempts_exceeded", attempts=attempts, cap=3)
    declared_max_steps = budget.get("max_steps", max_steps)
    if declared_max_steps and max_steps and declared_max_steps > max_steps:
        return _fail("max_steps_exceeds_contract", declared=declared_max_steps, contract=max_steps)
    declared_max_tokens = budget.get("max_tokens", max_tokens)
    if declared_max_tokens and max_tokens and declared_max_tokens > max_tokens:
        return _fail("max_tokens_exceeds_contract", declared=declared_max_tokens, contract=max_tokens)

    pii_sens = contract.get("rbac_pii_sensitivity", "low")
    if pii_sens == "high":
        if intent.get("pii_prescan") is False:
            return _fail("pii_prescan_required_for_high_sensitivity")

    return _ok(
        "gate_a_pass",
        agent_id=agent_id,
        caller=caller,
        intent_kind=intent_kind,
        contract_version=contract.get("version"),
    )


# ---------------------------------------------------------------------------
# GATE_B
# ---------------------------------------------------------------------------
def gate_b(agent_id: str, step: Dict[str, Any] | None = None) -> GateResult:
    step = step or {}
    contract = _load_projection_contract(agent_id)
    if not contract:
        return _fail("projection_contract_missing", agent_id=agent_id)

    mdc_text = _load_mdc(agent_id) or ""
    mdc_lists = _parse_mdc_lists(mdc_text)

    tool = step.get("tool")
    if tool is not None:
        whitelist_tools = {
            item.get("tool") for item in (contract.get("tool_whitelist") or []) if isinstance(item, dict)
        }
        forbidden = mdc_lists["forbidden_tools"]
        hit, pat = _match_any(tool, forbidden)
        if hit:
            return _fail("tool_forbidden", tool=tool, matched_pattern=pat)
        if whitelist_tools and tool not in whitelist_tools:
            return _fail("tool_not_in_whitelist", tool=tool, whitelist=sorted(whitelist_tools))

    write_path = step.get("write_path")
    if write_path:
        deny = mdc_lists["deny_write_paths"]
        hit, pat = _match_any(write_path, deny)
        if hit:
            return _fail("write_path_denied", write_path=write_path, matched_pattern=pat)
        allow = contract.get("rbac_write_paths") or []
        ok, pfx = _path_has_prefix(write_path, allow)
        if not ok:
            return _fail("write_path_not_in_allowlist", write_path=write_path, allowlist=allow)

    egress = step.get("egress_host")
    if egress:
        allow = contract.get("rbac_egress_allowlist") or []
        if egress not in allow:
            return _fail("egress_host_not_allowed", host=egress, allowlist=allow)

    current_steps = step.get("current_steps")
    current_tokens = step.get("current_tokens")
    max_steps = contract.get("max_steps")
    max_tokens = contract.get("max_tokens_per_episode")
    if current_steps is not None and max_steps is not None and current_steps >= max_steps:
        return _fail("max_steps_reached", current=current_steps, cap=max_steps)
    if current_tokens is not None and max_tokens is not None and current_tokens >= max_tokens:
        return _fail("max_tokens_reached", current=current_tokens, cap=max_tokens)

    evidence = step.get("step_evidence") or {}
    if not evidence.get("input_hash") or not evidence.get("output_hash"):
        return _fail("step_evidence_incomplete", evidence=evidence)

    return _ok("gate_b_pass", agent_id=agent_id, tool=tool, write_path=write_path)


# ---------------------------------------------------------------------------
# GATE_C
# ---------------------------------------------------------------------------
_BIZ_CHAIN_STAGES = ["INTENT", "RECON", "PLAN", "GATE_A", "EXEC", "GATE_C", "RETURN"]


def gate_c(agent_id: str, trace: Dict[str, Any] | None = None) -> GateResult:
    trace = trace or {}
    contract = _load_projection_contract(agent_id)
    if not contract:
        return _fail("projection_contract_missing", agent_id=agent_id)

    stages = trace.get("stages") or []
    missing = [s for s in _BIZ_CHAIN_STAGES if s not in stages]
    if missing:
        return _fail("biz_chain_stages_missing", missing=missing, expected=_BIZ_CHAIN_STAGES)

    subgoal_hit = trace.get("subgoal_hit", 0)
    if subgoal_hit < 1:
        return _fail("subgoal_hit_zero", got=subgoal_hit)

    gate_b_violations = trace.get("gate_b_violations", 0)
    if gate_b_violations > 0:
        return _fail("gate_b_violations_present", count=gate_b_violations)

    dod = trace.get("dod") or {}
    for sig in contract.get("dod", {}).get("correctness_signals") or []:
        if not dod.get(sig):
            return _fail("dod_signal_not_hit", signal=sig)

    if not trace.get("user_visible_summary"):
        return _fail("user_summary_missing")

    if trace.get("replay_ready") is not True:
        return _fail("replay_not_ready")

    return _ok("gate_c_pass", agent_id=agent_id, subgoal_hit=subgoal_hit, reward=trace.get("reward"))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="L2 业务智能体三门统一拦截器（W1-04 真实版）")
    parser.add_argument("--agent", required=True)
    parser.add_argument("--gate", required=True, choices=["a", "b", "c"])
    parser.add_argument("--payload", default="{}")
    parser.add_argument("--intent", default=None, help="兼容别名，仅 --gate=a 用")
    parser.add_argument("--mode", default=None, choices=[None, "gate_a", "gate_b", "gate_c"])
    args = parser.parse_args(argv)

    payload_raw = args.intent if (args.gate == "a" and args.intent) else args.payload
    try:
        payload = json.loads(payload_raw) if isinstance(payload_raw, str) and payload_raw else {}
    except json.JSONDecodeError as exc:
        print(json.dumps({"pass": False, "reason": "invalid_payload_json", "error": str(exc)}, ensure_ascii=False))
        return 2

    if args.gate == "a":
        if "task_scope" not in payload and "intent" not in payload:
            payload = {
                "intent": {
                    "kind": payload.get("intent_kind", "rebalance_lane"),
                    "task_scope": payload.get("task_scope") or {"_stub": "cli"},
                },
                "caller": payload.get("caller", "king"),
            }
        result = gate_a(args.agent, payload)
    elif args.gate == "b":
        result = gate_b(args.agent, payload)
    else:
        result = gate_c(args.agent, payload)

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("pass") else 1


if __name__ == "__main__":
    sys.exit(_main())
