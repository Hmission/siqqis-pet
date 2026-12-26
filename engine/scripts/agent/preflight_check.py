"""Browser-MCP-aware preflight checks.

W5 of `docs/sop/BROWSER_MCP_LEASE_SOP.md` · ADR-0052.

Adds a `browser_lease_health` check item that asserts every layer of the
multi-window Chrome MCP lease hardening is in place:

  L1 — 触发词薄规则 (.cursor/rules/browser-mcp-lease.mdc · alwaysApply: false +
        关键词触发；W7 修订后不再硬要求 alwaysApply: true，避免 token 反模式)
  L2 — preToolUse hook (.qoder/hooks/browser-lease-guard.py +
                         .cursor/hooks.json registered with `.*` matcher)
  L3 — sync 脚本输出 (.cursor/mcp.json `description` field for every
                       chrome-devtools-session-* entry)
  L4 — user-level 自描述 (mcps/user-chrome-devtools-session-*/SERVER_METADATA.json
                          containing requires_lease=true on all 8 slots)
  L5 — pool 配置 (config/browser_session_pool.json declares 8 slots on
                  ports 9223-9230 with non-overlapping mcp_server names)

Run as CLI:
  python scripts/agent/preflight_check.py            # default: browser_lease_health
  python scripts/agent/preflight_check.py --json     # raw JSON output
  python scripts/agent/preflight_check.py --quiet    # exit-code only

Exit codes:
  0 — all checks green
  2 — at least one check is red (anything missing)
  3 — at least one check is yellow (warnings only, e.g. user-level mcps not
       found because Cursor desktop is not installed on this host)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SOP_DOC = "docs/sop/BROWSER_MCP_LEASE_SOP.md"
ADR_DOC = "docs/adr/ADR-0052-browser-mcp-lease-hardening.md"

EXIT_OK = 0
EXIT_RED = 2
EXIT_YELLOW = 3

POOL_CONFIG_PATH = REPO_ROOT / "config" / "browser_session_pool.json"
ALWAYSAPPLY_RULE_PATH = REPO_ROOT / ".cursor" / "rules" / "browser-mcp-lease.mdc"
HOOK_SCRIPT_PATH = REPO_ROOT / ".cursor" / "hooks" / "browser-mcp-lease-guard.py"
HOOKS_JSON_PATH = REPO_ROOT / ".cursor" / "hooks.json"
MCP_JSON_PATH = REPO_ROOT / ".cursor" / "mcp.json"


def _level_max(*levels: str) -> str:
    order = {"green": 0, "yellow": 1, "red": 2}
    return max(levels, key=lambda lvl: order.get(lvl, 0)) if levels else "green"


def _check_lease_rule() -> Dict[str, Any]:
    """W7 修订：不再硬要求 alwaysApply: true。

    薄规则的真正职责是"在 LLM 关注 chrome-devtools / 浏览器调试时被关键词触发并漏斗到详细 SOP"。
    始终装载（alwaysApply: true）属于 token 反模式 —— 调用前提示由 W4 serverUseInstructions
    + W3 preToolUse hook + W2 gate.browser_lease 三层覆盖，规则层只需保证：

      1. 文件存在
      2. description 含 lease/chrome-devtools/浏览器 任一触发词（证明能被关键词唤醒）
      3. 文件正文仍提到 lease/owner_session/orchestrator（证明确是这条治理规则）
    """
    name = "lease_rule"
    if not ALWAYSAPPLY_RULE_PATH.exists():
        return {
            "name": name,
            "level": "red",
            "detail": f"missing: {ALWAYSAPPLY_RULE_PATH.as_posix()}",
        }
    text = ALWAYSAPPLY_RULE_PATH.read_text(encoding="utf-8", errors="replace")
    parts = text.split("---", 2)
    description_block = parts[1] if len(parts) >= 2 else ""
    body_block = parts[2] if len(parts) >= 3 else text
    description_lower = description_block.lower()
    body_lower = body_block.lower()
    description_keywords = ("lease", "chrome-devtools", "浏览器", "browser")
    if not any(kw in description_lower for kw in description_keywords):
        return {
            "name": name,
            "level": "red",
            "detail": "rule frontmatter description lacks trigger keyword (lease/chrome-devtools/浏览器/browser)",
        }
    body_keywords = ("lease", "owner_session", "orchestrator", "browser_session")
    if not any(kw in body_lower for kw in body_keywords):
        return {
            "name": name,
            "level": "yellow",
            "detail": "rule body no longer mentions lease/owner_session/orchestrator",
        }
    return {"name": name, "level": "green"}


def _check_pretool_hook(home_override: Optional[Path] = None) -> Dict[str, Any]:
    if not HOOK_SCRIPT_PATH.exists():
        return {
            "name": "pretool_hook",
            "level": "red",
            "detail": f"missing: {HOOK_SCRIPT_PATH.as_posix()}",
        }
    if not HOOKS_JSON_PATH.exists():
        return {
            "name": "pretool_hook",
            "level": "red",
            "detail": f"missing: {HOOKS_JSON_PATH.as_posix()}",
        }
    try:
        config = json.loads(HOOKS_JSON_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {
            "name": "pretool_hook",
            "level": "red",
            "detail": f"hooks.json invalid JSON: {exc}",
        }
    pretool_entries = (config.get("hooks") or {}).get("preToolUse") or []
    registered = any("browser-mcp-lease-guard" in str(entry.get("command") or "") for entry in pretool_entries)
    if not registered:
        return {
            "name": "pretool_hook",
            "level": "red",
            "detail": "browser-mcp-lease-guard not registered in preToolUse hooks",
        }
    return {"name": "pretool_hook", "level": "green"}


def _check_pool_config() -> Dict[str, Any]:
    if not POOL_CONFIG_PATH.exists():
        return {
            "name": "pool_config",
            "level": "red",
            "detail": f"missing: {POOL_CONFIG_PATH.as_posix()}",
        }
    try:
        cfg = json.loads(POOL_CONFIG_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {"name": "pool_config", "level": "red", "detail": f"invalid JSON: {exc}"}
    slots = cfg.get("slots") or []
    if len(slots) != 8:
        return {
            "name": "pool_config",
            "level": "red",
            "detail": f"expected 8 slots, got {len(slots)}",
        }
    expected_ports = set(range(9223, 9231))
    actual_ports = {int(s.get("port", 0)) for s in slots}
    if actual_ports != expected_ports:
        return {
            "name": "pool_config",
            "level": "red",
            "detail": f"ports mismatch: missing {sorted(expected_ports - actual_ports)}",
        }
    mcp_servers = {s.get("mcp_server") for s in slots}
    if len(mcp_servers) != 8:
        return {
            "name": "pool_config",
            "level": "red",
            "detail": "duplicate mcp_server names in slots",
        }
    return {"name": "pool_config", "level": "green"}


def _check_mcp_json_descriptions() -> Dict[str, Any]:
    if not MCP_JSON_PATH.exists():
        return {
            "name": "mcp_json_description",
            "level": "red",
            "detail": f"missing: {MCP_JSON_PATH.as_posix()}",
        }
    try:
        cfg = json.loads(MCP_JSON_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {
            "name": "mcp_json_description",
            "level": "red",
            "detail": f"invalid JSON: {exc}",
        }
    servers = cfg.get("mcpServers") or {}
    missing: List[str] = []
    no_lease_keyword: List[str] = []
    expected = [f"chrome-devtools-session-{ch}" for ch in "abcdefgh"]
    for name in expected:
        entry = servers.get(name)
        if not entry:
            missing.append(name)
            continue
        desc = entry.get("description") or ""
        if not desc.strip():
            missing.append(name)
        elif "lease" not in desc.lower():
            no_lease_keyword.append(name)
    if missing:
        return {
            "name": "mcp_json_description",
            "level": "red",
            "detail": f"missing description on: {', '.join(missing)}",
        }
    if no_lease_keyword:
        return {
            "name": "mcp_json_description",
            "level": "yellow",
            "detail": f"description without 'lease' keyword on: {', '.join(no_lease_keyword)}",
        }
    return {"name": "mcp_json_description", "level": "green"}


def _resolve_user_mcps_root(
    *, home_override: Optional[Path] = None, workspace_root: Optional[Path] = None
) -> Optional[Path]:
    """Mirror sync_browser_mcp_pool._resolve_user_cursor_mcps_root."""
    home = home_override or Path.home()
    workspace = workspace_root or REPO_ROOT
    projects_root = home / ".cursor" / "projects"
    if not projects_root.exists():
        return None
    parts = list(workspace.parts)
    drive = parts[0].replace(":", "").replace("\\", "")
    slug_letter = (drive[:1] or "x").lower()
    tail = "-".join(p for p in parts[1:] if p)
    candidate_slugs = [
        f"{slug_letter}-{tail.replace(os.sep, '-')}".replace("\\", "-").replace("/", "-"),
        workspace.name,
    ]
    for slug in candidate_slugs:
        candidate = projects_root / slug / "mcps"
        if candidate.exists():
            return candidate
    return None


def _check_user_descriptors(home_override: Optional[Path] = None) -> Dict[str, Any]:
    mcps_root = _resolve_user_mcps_root(home_override=home_override)
    if mcps_root is None:
        return {
            "name": "user_server_metadata",
            "level": "yellow",
            "detail": "user-level mcps root not found (Cursor desktop not installed?)",
        }
    expected = [f"user-chrome-devtools-session-{ch}" for ch in "abcdefgh"]
    missing_dir: List[str] = []
    missing_required_field: List[str] = []
    for name in expected:
        descriptor_dir = mcps_root / name
        metadata_path = descriptor_dir / "SERVER_METADATA.json"
        if not metadata_path.exists():
            missing_dir.append(name)
            continue
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            missing_required_field.append(f"{name} (invalid json)")
            continue
        if metadata.get("requires_lease") is not True:
            missing_required_field.append(f"{name} (requires_lease!=true)")
    if missing_dir:
        return {
            "name": "user_server_metadata",
            "level": "red",
            "detail": f"missing SERVER_METADATA.json on: {', '.join(missing_dir)}",
        }
    if missing_required_field:
        return {
            "name": "user_server_metadata",
            "level": "red",
            "detail": f"requires_lease missing/false on: {', '.join(missing_required_field)}",
        }
    return {"name": "user_server_metadata", "level": "green"}


def check_browser_lease_health(
    *,
    home_override: Optional[Path] = None,
    workspace_root: Optional[Path] = None,
) -> Dict[str, Any]:
    items = [
        _check_lease_rule(),
        _check_pretool_hook(home_override=home_override),
        _check_pool_config(),
        _check_mcp_json_descriptions(),
        _check_user_descriptors(home_override=home_override),
    ]
    overall = _level_max(*[item["level"] for item in items])
    return {
        "check": "browser_lease_health",
        "overall": overall,
        "items": items,
        "sop_doc": SOP_DOC,
        "adr_doc": ADR_DOC,
        "remediation": (
            "Re-run `python scripts/browser/sync_browser_mcp_pool.py` to refresh "
            ".cursor/mcp.json + mcps/<>/INSTRUCTIONS.md + SERVER_METADATA.json. "
            "Verify alwaysApply rule and preToolUse hook registration if red."
        ),
    }


def _exit_code_for(overall: str) -> int:
    if overall == "green":
        return EXIT_OK
    if overall == "yellow":
        return EXIT_YELLOW
    return EXIT_RED


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Preflight checks for the SIQQIS_CORE agent surface.")
    parser.add_argument("--json", action="store_true", help="emit raw JSON only")
    parser.add_argument("--quiet", action="store_true", help="suppress stdout, exit-code only")
    parser.add_argument(
        "--check",
        default="browser_lease_health",
        choices=["browser_lease_health"],
        help="which preflight check to run (default: browser_lease_health)",
    )
    args = parser.parse_args(argv)

    if args.check == "browser_lease_health":
        report = check_browser_lease_health()
    else:
        report = {"check": args.check, "overall": "red", "items": [], "remediation": "unknown check"}

    if not args.quiet:
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(json.dumps(report, ensure_ascii=False, indent=2))

    return _exit_code_for(report.get("overall", "red"))


if __name__ == "__main__":
    raise SystemExit(main())
