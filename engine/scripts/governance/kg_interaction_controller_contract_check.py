"""Static contract check for the /settings/kg interaction controller."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTROLLER = ROOT / "human_review" / "web_ui" / "static" / "js" / "kg_interaction_controller.js"
TEMPLATE = ROOT / "human_review" / "web_ui" / "templates" / "settings_kg.html"
TEMPLATE_PARTIAL = ROOT / "human_review" / "web_ui" / "templates" / "_partial_kg_workbench.html"
PAGE_JS = ROOT / "human_review" / "web_ui" / "static" / "js" / "settings_kg_page.js"
HARNESS = ROOT / "scripts" / "governance" / "kg_interaction_controller_harness.js"
BROWSER_SMOKE = ROOT / "scripts" / "governance" / "kg_interaction_browser_smoke.js"
BROWSER_SMOKE_ARTIFACT = ROOT / "reports" / "kg_interaction_browser_smoke_frontend_latest_run.json"


CONTROLLER_CONTRACTS = {
    "mapPointerMoveAction": "function mapPointerMoveAction(options)",
    "move.drag_node": "if (state.dragging) return { action: 'drag_node' }",
    "move.update_box": "if (state.boxSelecting) return { action: 'update_box' }",
    "move.pan_navigation": "if (state.panningKind === 'navigation') return { action: 'pan_navigation' }",
    "move.pan_map": "if (state.panningKind === 'map') return { action: 'pan_map' }",
    "blankPointerMoved": "function blankPointerMoved(blankPointer, clientX, clientY, threshold)",
    "mapPointerUpSummary": "function mapPointerUpSummary(options)",
    "up.select_box": "shouldSelectBox: !!(state.boxSelecting && state.boxComplete)",
    "up.clear_selection": "shouldClearSelection: shouldClearSelectionAfterBlankPointer(state)",
    # ADR-0081 · 左键框选+右键拖动
    "mapMouseDownAction": "function mapMouseDownAction(options)",
    "left.box_select_replace": "return { action: 'box_select', mode: 'replace' }",
    "right.pan": "return { action: 'pan' }",
    "beginBoxSelectState.selectionMode": "selectionMode: mode || 'replace'",
    "shouldClearSelectionAfterBlankPointer.boxSelecting": "state.boxSelecting",
    "export.move": "mapPointerMoveAction: mapPointerMoveAction",
    "export.blank_moved": "blankPointerMoved: blankPointerMoved",
    "export.up_summary": "mapPointerUpSummary: mapPointerUpSummary",
    # P62-P65 · KG 画布地图化（ADR-0048）
    "cubePointerHitTest": "function cubePointerHitTest(options)",
    "directionPeelAction": "function directionPeelAction(options)",
    "sliceIdFromAction": "function sliceIdFromAction(action)",
    "export.cube_hit": "cubePointerHitTest: cubePointerHitTest",
    "export.direction_peel": "directionPeelAction: directionPeelAction",
    "export.slice_id": "sliceIdFromAction: sliceIdFromAction",
}

TEMPLATE_CONTRACTS = {
    "template.move_action": "window.KgInteractionController.mapPointerMoveAction",
    "template.blank_moved": "window.KgInteractionController.blankPointerMoved",
    "template.up_summary": "window.KgInteractionController.mapPointerUpSummary",
    "template.clear_selection": "if (upSummary.shouldClearSelection)",
    "template.render_after_gesture": "if (upSummary.hadMapGesture && !peeledByDirection && !_skipRebuild) renderKgMap(false)",
    "template.map_onion_mode": "setKgOnionMode('mapOnion'",
    "template.slice_docked_steering_contract": "function shouldDockKgSteeringWheel()",
    "template.latest_cube_docked_state": "var docked = shouldDockKgSteeringWheel()",
    "template.slice_renders_latest_cube": "renderKgPanoramaCube();",
    "template.semantic_chain_projection_reader": "kgSemanticChainProjection = kgMapData.semantic_chain_projection",
    "template.active_orbit_graph": "function activeKgOrbitGraphData()",
    "template.slice_mode_no_semantic_cards": "if (kgCurrentSlice || kgOrbitFocusId) return false",
}

TEMPLATE_FORBIDDEN = {
    "template.no_legacy_mini_nav_host": 'id="kg-mini-cube-nav"',
    "template.no_legacy_mini_cube_css": "kg-mini-cube",
    "template.no_legacy_mini_nav_renderer": "renderKgMiniCubeNav",
}


def _missing(text: str, contracts: dict[str, str]) -> list[str]:
    return [name for name, needle in contracts.items() if needle not in text]


def _present(text: str, contracts: dict[str, str]) -> list[str]:
    return [name for name, needle in contracts.items() if needle in text]


def _settings_kg_contract_text() -> str:
    parts = [TEMPLATE.read_text(encoding="utf-8")]
    if TEMPLATE_PARTIAL.exists():
        parts.append(TEMPLATE_PARTIAL.read_text(encoding="utf-8"))
    if PAGE_JS.exists():
        parts.append(PAGE_JS.read_text(encoding="utf-8"))
    return "\n".join(parts)


def _run_harness() -> dict[str, object]:
    if not HARNESS.exists():
        return {
            "ok": False,
            "error": "harness_missing",
            "harness": str(HARNESS.relative_to(ROOT)),
        }
    proc = subprocess.run(
        ["node", str(HARNESS)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        payload = json.loads((proc.stdout or proc.stderr or "{}").strip())
    except Exception:
        payload = {"stdout": proc.stdout, "stderr": proc.stderr}
    payload["ok"] = proc.returncode == 0 and bool(payload.get("ok"))
    payload["harness"] = str(HARNESS.relative_to(ROOT))
    return payload


def _build_evidence_summary(
    missing: dict[str, list[str]],
    harness: dict[str, object],
    browser_smoke: dict[str, object],
) -> dict[str, object]:
    static_ok = not missing["controller"] and not missing["template"]
    harness_ok = bool(harness.get("ok"))
    return {
        "static_contract": {
            "status": "pass" if static_ok else "fail",
            "controller_missing": missing["controller"],
            "template_missing": missing["template"],
            "checked_files": [
                str(CONTROLLER.relative_to(ROOT)),
                str(TEMPLATE.relative_to(ROOT)),
                str(TEMPLATE_PARTIAL.relative_to(ROOT)),
                str(PAGE_JS.relative_to(ROOT)),
            ],
        },
        "pure_function_harness": {
            "status": "pass" if harness_ok else "fail",
            "assertions": harness.get("assertions"),
            "harness": harness.get("harness"),
            "error": harness.get("error"),
        },
        "browser_dom_smoke": {
            "status": browser_smoke.get("status", "unavailable"),
            "ok": browser_smoke.get("ok"),
            "artifact": browser_smoke.get("artifact"),
            "error": browser_smoke.get("error"),
            "checks": browser_smoke.get("checks", {}),
            "url": browser_smoke.get("url"),
        },
    }


def _run_browser_dom_smoke() -> dict[str, object]:
    if not BROWSER_SMOKE.exists():
        return {
            "ok": False,
            "status": "unavailable",
            "error": "browser_smoke_script_missing",
            "artifact": str(BROWSER_SMOKE_ARTIFACT.relative_to(ROOT)),
        }
    proc = subprocess.run(
        ["node", str(BROWSER_SMOKE), str(BROWSER_SMOKE_ARTIFACT)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    payload: dict[str, object]
    try:
        payload = json.loads((proc.stdout or proc.stderr or "{}").strip())
    except Exception:
        payload = {"stdout": proc.stdout, "stderr": proc.stderr}
    payload["ok"] = proc.returncode == 0 and bool(payload.get("ok"))
    payload["status"] = payload.get("status") or ("pass" if payload["ok"] else "fail")
    payload["artifact"] = str(BROWSER_SMOKE_ARTIFACT.relative_to(ROOT))
    return payload


def main() -> int:
    controller = CONTROLLER.read_text(encoding="utf-8")
    template = _settings_kg_contract_text()
    missing = {
        "controller": _missing(controller, CONTROLLER_CONTRACTS),
        "template": _missing(template, TEMPLATE_CONTRACTS),
    }
    forbidden = {
        "template": _present(template, TEMPLATE_FORBIDDEN),
    }
    harness = _run_harness()
    browser_smoke = _run_browser_dom_smoke()
    evidence = _build_evidence_summary(missing, harness, browser_smoke)
    evidence["static_contract"]["template_forbidden_present"] = forbidden["template"]
    ok = (
        not missing["controller"]
        and not missing["template"]
        and not forbidden["template"]
        and bool(harness.get("ok"))
        and bool(browser_smoke.get("ok"))
    )
    print(
        json.dumps(
            {
                "ok": ok,
                "controller": str(CONTROLLER.relative_to(ROOT)),
                "template": str(TEMPLATE.relative_to(ROOT)),
                "missing": missing,
                "forbidden": forbidden,
                "harness": harness,
                "browser_smoke": browser_smoke,
                "evidence": evidence,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
