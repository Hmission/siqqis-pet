"""W13 §REF 语法正负对照：引用只认 .mdc / 带扩展名路径，工具名与注解词不再是引用。

设计依据：docs/platform/KAL_W13_RULE_REF_GRAMMAR_2026_11_24.md
"""
from __future__ import annotations

from scripts.governance.cross_validator import _iter_ref_targets, check_rule_cross_references

FALSE_POSITIVE_NAMES = ("browser_evaluate.mdc", "DOM.mdc", "safe_resume_check.mdc", "X3P.mdc")


def test_rule_refs_with_suffix_and_annotations_are_kept():
    """正对照：带 .mdc 的规则引用与带扩展名的路径都必须被识别（注解不影响）。"""
    text = (
        "§REF: canvas-wiring-fix.mdc(语义名契约) | dev-norms.mdc（三级兜底）"
        " | docs/sop/BROWSER_MCP_LEASE_SOP.md §四 SOP 仪式"
    )
    targets, bare = _iter_ref_targets(text)
    assert "canvas-wiring-fix.mdc" in targets
    assert "dev-norms.mdc" in targets
    assert "docs/sop/BROWSER_MCP_LEASE_SOP.md" in targets
    assert bare == 0


def test_tool_names_and_annotation_words_are_not_refs():
    """负对照：工具名/注解里的英文词（browser_evaluate / DOM / take_snapshot）不得成为引用。"""
    text = (
        "§REF: browser-mcp-lease.mdc（浏览器槽位 lease）"
        " | take_snapshot（a11y 文本快照，简单页面安全 / 复杂页面须 compact:true）"
        " | browser_evaluate（精确 DOM 提取，最安全）"
        " | AGENTS.md §5.6（搜索与子Agent深度控制）"
    )
    targets, bare = _iter_ref_targets(text)
    assert targets == ["browser-mcp-lease.mdc", "AGENTS.md"], targets
    assert bare == 2  # take_snapshot / browser_evaluate


def test_block_form_key_value_and_paren_functions_are_handled():
    """§REF{} 块：key: value 取路径；括号内函数名不成为引用。"""
    block = (
        "§REF{\n"
        "  X3P 落地: docs/research/rayneo_x_wiki/X3P_EMBODIED_SOVEREIGN_FRAMEWORK_V0.md §1–§4\n"
        "  交互真源: X3P_INTERACTION_SPEC_V3\n"
        "  services/director_service.py (strict_dispatch_resume_input · safe_resume_check)\n"
        "}"
    )
    targets, _ = _iter_ref_targets(block)
    assert "docs/research/rayneo_x_wiki/X3P_EMBODIED_SOVEREIGN_FRAMEWORK_V0.md" in targets
    assert "services/director_service.py" in targets
    assert not any(t.endswith(".mdc") for t in targets), targets


def test_real_scan_reports_no_false_positive_rule_refs():
    """活体负对照：真实规则目录扫描不得再产出 W12 那四类假阳性。"""
    result = check_rule_cross_references()
    offenders = [b["ref"] for b in result.get("broken", []) if b["ref"] in FALSE_POSITIVE_NAMES]
    assert not offenders, offenders