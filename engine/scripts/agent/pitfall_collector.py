"""
SIQQIS_CORE-MANIFEST-3: pitfall 知识库初始化与自动捕获。
扫描审计日志和 session 记忆，提取已知踩坑记录，按模块归类。

Usage:
    python scripts/agent/pitfall_collector.py             # 扫描并输出建议
    python scripts/agent/pitfall_collector.py --apply      # 扫描并写入 manifest.py
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List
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

# ── 初始种子 pitfalls ──────────────────────────────────────────────
SEED_PITFALLS: Dict[str, List[str]] = {
    "api": [
        "API 路由注册顺序影响匹配优先级",
    ],
    "core": [
        "BaseAgent 子类必须调用 super().__init__",
    ],
    "utils": [
        "storage_paths 返回相对路径，需用 Path.resolve() 获取绝对路径",
    ],
    "agents": [
        "agent_registry.register_agent() 重复注册会静默覆盖",
    ],
    "pipeline": [
        "ClusterOrchestrator 并发执行时共享状态需加锁",
    ],
    "services": [
        "dispatch_state_manager 状态文件 JSON 损坏会导致调度停滞",
    ],
    "quality_control": [
        "QualityControlAgent 依赖外部 VLM 模型，超时需设 fallback",
    ],
    "database": [
        "StorageBridge 切换后端时需迁移数据格式",
    ],
    # ADR-0052 / BROWSER_MCP_LEASE_SOP 蒸馏的"多窗争抢 chrome-devtools MCP"血案。
    # SSOT: docs/sop/BROWSER_MCP_LEASE_SOP.md · 触发词: chrome-devtools / 浏览器抢占
    "mcp_governance": [
        "多 Cursor 窗口共用 chrome-devtools MCP 进程会互相抢页面：必须每窗 DWS_SESSION + browser_session_orchestrator.py begin lease 后才能调 mcp_chrome-devtools-session-*",
        "禁止 hard-code session-a/b/c... 字面量：每次都从 begin/ensure 返回的 mcp_server 字段取，否则跨 owner_session 复用 lease 会被 pool 硬拒（slot_not_idle）",
        "调用前未持 lease → preToolUse hook (.qoder/hooks/browser-lease-guard.py) 协议层 deny；strict/warn/off 三档由 BROWSER_MCP_LEASE_GUARD_MODE 控制",
        "8 槽位 9223-9230 端口隔离 + lease TTL 300s + heartbeat 保活：长任务 >4min 必须 heartbeat，收尾必须 cleanup-plan + end --release-slot",
        "preflight_check.py browser_lease_health 任一维 red 即治理失效：先 sync_browser_mcp_pool.py 重跑、再核对 alwaysApply 规则与 hooks.json 注册",
    ],
}

# ── 已知模块 ID ────────────────────────────────────────────────────
KNOWN_MODULES = set(SEED_PITFALLS.keys())

# agent_id -> 主模块映射（feedback 事件归类用）
_AGENT_MODULE_MAP: Dict[str, str] = {
    "hei-xiong-jing": "api",
    "qing-she-ya-tou": "pipeline",
    "hu-mei-ren": "services",
    "hong-yan": "core",
    "nv-yao": "core",
    "lao-gui": "quality_control",
    "di-ting": "quality_control",
    "ye-xiao": "utils",
    "zhuo-mu-niao": "database",
}


def _scan_feedback_events() -> Dict[str, List[str]]:
    """Wave 42.6: 从 feedback_events 读取 severity=critical 的反馈，转为 pitfall。"""
    results: Dict[str, List[str]] = {m: [] for m in KNOWN_MODULES}
    seen_trace_ids: set[str] = set()

    try:
        from utils.env_bootstrap import bootstrap

        bootstrap()
        from siqqis_core.data_service import SiqqisCoreDataService

        svc = SiqqisCoreDataService()
        events = svc.get_feedback(severity="critical", hours=168, limit=200)  # 7 天
    except Exception as e:
        print(f"[INFO] Feedback events unavailable: {e}")
        return results

    for ev in events:
        trace_id = ev.get("trace_id") or ""
        if trace_id in seen_trace_ids:
            continue
        seen_trace_ids.add(trace_id)

        agent_id = ev.get("agent_id", "unknown")
        data = ev.get("data") or {}
        feedback_type = ev.get("feedback_type", "")

        # 构建 pitfall 文本
        summary_parts = []
        if data.get("findings"):
            summary_parts.extend(data["findings"][:3])
        if data.get("errors"):
            summary_parts.extend(str(e)[:80] for e in data["errors"][:2])
        if data.get("results"):
            summary_parts.append(f"results: {data['results']}")
        if not summary_parts:
            summary_parts.append(feedback_type or "critical feedback")

        pitfall_text = f"[feedback {trace_id}] {'; '.join(summary_parts)[:120]}"

        # 按 agent 映射到模块
        module = _AGENT_MODULE_MAP.get(agent_id, "quality_control")
        if module not in results:
            results[module] = []
        if pitfall_text not in results[module]:
            results[module].append(pitfall_text)

    return results


def _scan_audit_logs() -> Dict[str, List[str]]:
    """Scan logs/audit_agents.jsonl for status=failed entries."""
    results: Dict[str, List[str]] = {m: [] for m in KNOWN_MODULES}
    audit_file = PROJECT_ROOT / "logs" / "audit_agents.jsonl"
    if not audit_file.exists():
        print(f"[INFO] Audit log not found: {audit_file}")
        return results

    for line_num, line in enumerate(audit_file.read_text(encoding="utf-8").strip().split("\n"), 1):
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue

        status = entry.get("status", "")
        if status != "failed":
            continue

        # Try to classify by module
        module = entry.get("module", "")
        agent_id = entry.get("agent_id", "")
        error_msg = entry.get("error", entry.get("message", ""))
        trace = entry.get("trace", "")

        # Heuristic module detection
        detected_module = None
        for mod in KNOWN_MODULES:
            if mod in module or mod in str(trace) or mod in str(error_msg):
                detected_module = mod
                break

        if detected_module and error_msg:
            pitfall_text = f"[audit L{line_num}] {error_msg[:120]}"
            if pitfall_text not in results[detected_module]:
                results[detected_module].append(pitfall_text)

    return results


def _scan_session_logs() -> Dict[str, List[str]]:
    """Scan docs/_cursor_session/*.md for entries containing ⚠️."""
    results: Dict[str, List[str]] = {m: [] for m in KNOWN_MODULES}
    session_dir = PROJECT_ROOT / "docs" / "_cursor_session"
    if not session_dir.exists():
        print(f"[INFO] Session dir not found: {session_dir}")
        return results

    for md_file in sorted(session_dir.glob("*.md")):
        try:
            content = md_file.read_text(encoding="utf-8")
        except Exception:
            continue

        for line_num, line in enumerate(content.split("\n"), 1):
            if "⚠️" not in line and "⚠" not in line:
                continue

            # Try to classify
            detected_module = None
            line_lower = line.lower()
            for mod in KNOWN_MODULES:
                if mod in line_lower:
                    detected_module = mod
                    break

            if detected_module:
                # Clean up the line
                clean = line.strip().lstrip("|").strip()
                if len(clean) > 10:
                    pitfall_text = f"[session {md_file.name}] {clean[:120]}"
                    if pitfall_text not in results[detected_module]:
                        results[detected_module].append(pitfall_text)

    return results


def _merge_pitfalls(*sources: Dict[str, List[str]]) -> Dict[str, List[str]]:
    """Merge pitfalls from multiple sources, deduplicating."""
    merged: Dict[str, List[str]] = {m: list(SEED_PITFALLS.get(m, [])) for m in KNOWN_MODULES}
    for source in sources:
        for mod, pitfalls in source.items():
            if mod not in merged:
                merged[mod] = []
            for p in pitfalls:
                if p not in merged[mod]:
                    merged[mod].append(p)
    return merged


def _apply_to_manifests(all_pitfalls: Dict[str, List[str]]) -> int:
    """Write pitfalls into each module's manifest.py governance.known_pitfalls."""
    updated = 0
    for mod, pitfalls in all_pitfalls.items():
        if not pitfalls:
            continue

        manifest_path = PROJECT_ROOT / mod / "manifest.py"
        if not manifest_path.exists():
            print(f"[WARN] No manifest.py for module: {mod}")
            continue

        content = manifest_path.read_text(encoding="utf-8")

        # Find and replace known_pitfalls: []
        # We look for the pattern "known_pitfalls": [...]
        pattern = r'("known_pitfalls"\s*:\s*)\[.*?\]'
        pitfall_list = json.dumps(pitfalls, ensure_ascii=False, indent=12)
        # Adjust formatting for Python source
        replacement = f"\\1{pitfall_list}"
        new_content, count = re.subn(pattern, replacement, content, count=1, flags=re.DOTALL)

        if count > 0:
            manifest_path.write_text(new_content, encoding="utf-8")
            print(f"[OK] Updated {manifest_path} with {len(pitfalls)} pitfalls")
            updated += 1
        else:
            print(f"[WARN] Could not find known_pitfalls in {manifest_path}")

    return updated


def main():
    parser = argparse.ArgumentParser(description="Pitfall knowledge base collector")
    parser.add_argument("--apply", action="store_true", help="Write pitfalls into manifest.py files")
    args = parser.parse_args()

    print("=" * 60)
    print("SIQQIS_CORE-MANIFEST-3: Pitfall Knowledge Base Collector")
    print("=" * 60)

    # Scan sources
    print("\n[1/4] Scanning audit logs...")
    audit_pitfalls = _scan_audit_logs()

    print("[2/4] Scanning session memory...")
    session_pitfalls = _scan_session_logs()

    print("[3/4] Scanning feedback_events (critical)...")
    feedback_pitfalls = _scan_feedback_events()

    print("[4/4] Merging with seed pitfalls...")
    all_pitfalls = _merge_pitfalls(audit_pitfalls, session_pitfalls, feedback_pitfalls)

    # Report
    print("\n" + "-" * 60)
    print("PITFALL SUMMARY BY MODULE:")
    print("-" * 60)
    total = 0
    for mod in sorted(all_pitfalls.keys()):
        pitfalls = all_pitfalls[mod]
        total += len(pitfalls)
        print(f"\n  [{mod}] ({len(pitfalls)} pitfalls)")
        for p in pitfalls:
            print(f"    - {p}")

    print(f"\n  TOTAL: {total} pitfalls across {len(all_pitfalls)} modules")

    if args.apply:
        print("\n" + "=" * 60)
        print("APPLYING to manifest.py files...")
        updated = _apply_to_manifests(all_pitfalls)
        print(f"\nUpdated {updated} manifest files.")
    else:
        print("\n[TIP] Run with --apply to write into manifest.py files")

    return 0


if __name__ == "__main__":
    sys.exit(main())
