"""Audit product core manifest + pet workbench surface.

单发行包产品面 = 桌宠工作台 + 内嵌 siqqis-core。
校验：
1. docs/design/organ_manifest.json 的 core_routes 与 core 运行时路由严格双向一致；
2. 桌宠工作台关键交互/接线在真实发布文件中存在（停止/分页/模式权限/交接/记忆候选/审批/写闸门）。
只读、零副作用；不再审已退役的旧 ui/body.js / ui/chat.js。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ENGINE / "siqqis_core" / "src"))
sys.path.insert(0, str(ENGINE))

WORKBENCH_CHECKS = (
    ("apps/pet/public/index.html", (
        'id="chat-workbench-toggle"', 'id="chat-session-list"', 'id="chat-load-older"',
        'id="chat-session-mode"', 'id="chat-session-permission"', 'id="chat-handoff-summary"',
        'id="chat-memory-candidates"', 'id="dws-chat-stop"', 'id="chat-global-usage"',
    )),
    ("apps/pet/public/chat_client.js", (
        "/api/pet/chat/sessions", "/api/pet/chat/stream", "/api/pet/memory/add",
        "loadOlderMessages", "handoffExportMd", "handoffExportJson", "saveMemoryCandidate",
        "stopSending", "_decideApproval", "_onSessionSettingChange",
    )),
    ("apps/pet/main.js", (
        "proxyChatSessionApi", "stop))?)?$", "passLocalWriteGate",
    )),
)


def main() -> int:
    from siqqis_core.api.serve import create_standalone_app

    manifest = json.loads((ROOT / "docs" / "design" / "organ_manifest.json").read_text(encoding="utf-8"))
    declared_core = set(manifest.get("core_routes") or [])
    app = create_standalone_app(profile="siqqis-core")
    runtime = {str(getattr(route, "path", "")) for route in app.routes}
    missing_in_runtime = sorted(declared_core - runtime)
    unlisted_in_manifest = sorted(runtime - declared_core)

    workbench = {}
    for rel, needles in WORKBENCH_CHECKS:
        path = ROOT / rel
        text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
        missing = [needle for needle in needles if needle not in text]
        workbench[rel] = {"exists": path.exists(), "missing_needles": missing}

    workbench_ok = all(entry["exists"] and not entry["missing_needles"] for entry in workbench.values())
    ok = not missing_in_runtime and not unlisted_in_manifest and workbench_ok
    print(json.dumps({
        "schema": "siqqis.audit_release.v2",
        "ok": ok,
        "core_runtime_routes": len(runtime),
        "core_manifest_routes": len(declared_core),
        "missing_in_runtime": missing_in_runtime,
        "unlisted_in_manifest": unlisted_in_manifest,
        "workbench_ok": workbench_ok,
        "workbench": workbench,
    }, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
