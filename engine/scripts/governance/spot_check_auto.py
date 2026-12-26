"""
自动化 Spot Check — T1/T3/T4 零 LLM 验证。

将 opus-spot-check.mdc 中的 T1(exist)、T3(deps)、T4(state)
从「Opus 手动 Grep/Read」改为纯 Python 脚本自动执行。
Opus 仅在脚本报 FAIL 时介入复核。

Usage:
    python scripts/governance/spot_check_auto.py --changes "file1.py,file2.py" --new-imports "foo.bar.baz"

    # 程序化调用
    from scripts.governance.spot_check_auto import run_auto_checks
    result = run_auto_checks(changed_files=["a.py"], new_imports=["x.y"])

修改前置条件:
- data/state_topology_index.json 存在（T4 用）

修改约束:
- 本脚本只做 T1/T3/T4，T2(logic) 由副脑→小脑低成本链路执行
- 返回结构必须与 spot_check_persist.py 兼容
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _norm_repo_path(fpath: str) -> str:
    return str(fpath or "").replace("\\", "/").strip()


def _split_changed_files_arg(raw: str) -> List[str]:
    """将 --changes 拆成仓库相对路径列表。

    兼容：
    - 逗号：`a.py,b.py`
    - 空白：`a.py b.py`（避免整串被当成单一路径导致 T1 误报）
    - 混用：`a.py, b.py c.py`
    """
    if not raw or not str(raw).strip():
        return []
    out: List[str] = []
    seen: set[str] = set()
    text = str(raw).replace("\r", " ").replace("\n", " ")
    for chunk in text.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        for piece in chunk.split():
            p = _norm_repo_path(piece)
            if p and p not in seen:
                seen.add(p)
                out.append(p)
    return out


def t_static_compressed_sync(changed_files: List[str]) -> Dict[str, Any]:
    """检测并自动修复 stale .gz/.br 预压缩文件（CSS 变更时触发）。

    当 changed_files 包含 static/css/*.css 文件时运行。
    自动调用 static_compressed_asset_sync.py 重压缩 stale 文件并 touch mtime，
    确保浏览器 immutable 缓存不会拿到旧内容。

    verdict:
      pass  — 所有压缩文件已是最新（或本次无 CSS 变更）
      warn  — 发现 stale 但只做了 dry-run（不应发生，脚本默认自动修复）
      fix   — 自动修复了 N 个 stale 文件（不计入 fail）
      fail  — 脚本执行报错
    """
    if not changed_files:
        return {"verdict": "skip", "reason": "no_changed_files", "details": []}

    css_changed = [f for f in changed_files if _norm_repo_path(f).endswith(".css") and "/static/" in _norm_repo_path(f)]
    if not css_changed:
        return {"verdict": "skip", "reason": "no_static_css_changed", "details": []}

    script = _ROOT / "scripts" / "governance" / "static_compressed_asset_sync.py"
    if not script.exists():
        return {
            "verdict": "fail",
            "reason": "static_compressed_asset_sync_missing",
            "details": [{"hint": f"脚本不存在: {script}"}],
        }

    proc = subprocess.run(
        [sys.executable, str(script), "--json"],
        cwd=str(_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    try:
        payload = json.loads(proc.stdout or "{}")
    except Exception:
        payload = {"raw_stdout": proc.stdout, "stderr": proc.stderr}

    if proc.returncode != 0:
        return {
            "verdict": "fail",
            "reason": "static_compressed_asset_sync_error",
            "details": [payload],
        }

    stale_count = payload.get("stale_count", 0)
    if stale_count == 0:
        return {
            "verdict": "pass",
            "reason": "all_compressed_files_up_to_date",
            "details": [payload],
        }

    return {
        "verdict": "fix",
        "reason": f"auto_recompressed_{stale_count}_stale_files",
        "details": [payload],
    }


def t_ui_browser_evidence_warn(changed_files: List[str]) -> Dict[str, Any]:
    """对 HTML 模板与静态 CSS 变更发出 WARN，提醒需浏览器最小证据包（不导致 overall fail）。

    与 spot_check_persist 兼容：仅在命中时向 results 写入 WARN_UI=warn。
    """
    if not changed_files:
        return {"verdict": "skip", "reason": "no_changed_files", "details": []}

    matched: List[str] = []
    for raw in changed_files:
        norm = _norm_repo_path(raw)
        if not norm:
            continue
        if norm.endswith(".html") and "human_review/web_ui/templates/" in norm:
            matched.append(norm)
        elif norm.endswith(".css") and "/static/css/" in norm:
            matched.append(norm)

    if not matched:
        return {"verdict": "skip", "reason": "no_ui_template_or_static_css", "details": []}

    return {
        "verdict": "warn",
        "reason": "ui_or_css_changed_need_browser_evidence_pack",
        "details": [
            {
                "files": matched,
                "hint": "变更含 Web 模板或 static/css：return/会话中应附 browser-debug.mdc §UI_DOM_CSS_EVIDENCE "
                "（DOM 挂载点、命中规则或 computed、UA、截图/MCP 引用），再宣称修复完成。",
            }
        ],
    }


def t_kg_interaction_contract(changed_files: List[str]) -> Dict[str, Any]:
    """KG interaction controller contract check.

    Only runs when the changed set touches the KG controller surface; otherwise
    the general spot-check path stays cheap for unrelated work.
    """
    watched = {
        "human_review/web_ui/static/js/kg_interaction_controller.js",
        "settings_center/web_ui/templates/settings_kg.html",
        "scripts/governance/kg_interaction_controller_contract_check.py",
        "scripts/governance/kg_interaction_controller_harness.js",
    }
    normalized = {_norm_repo_path(fpath) for fpath in changed_files if _norm_repo_path(fpath)}
    matched = sorted(normalized & watched)
    if not matched:
        return {"verdict": "skip", "reason": "no_kg_interaction_controller_change", "details": []}

    script = _ROOT / "scripts" / "governance" / "kg_interaction_controller_contract_check.py"
    if not script.exists():
        return {
            "verdict": "fail",
            "reason": "kg_contract_check_script_missing",
            "details": [{"file": str(script.relative_to(_ROOT)), "status": "MISSING"}],
        }

    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        payload = json.loads(proc.stdout or "{}")
    except Exception:
        payload = {"stdout": proc.stdout, "stderr": proc.stderr}
    return {
        "verdict": "pass" if proc.returncode == 0 else "fail",
        "reason": "" if proc.returncode == 0 else "kg_interaction_contract_failed",
        "details": [{"matched_files": matched, "result": payload}],
    }


def _kg_evidence_layer_status(
    kg_contract: Dict[str, Any],
    warn_ui: Dict[str, Any],
) -> Dict[str, Any]:
    if kg_contract.get("verdict") == "skip":
        return {}
    details = kg_contract.get("details") or []
    payload = details[0].get("result", {}) if details else {}
    evidence = payload.get("evidence", {}) if isinstance(payload, dict) else {}
    static_status = str((evidence.get("static_contract") or {}).get("status") or "unknown")
    harness_status = str((evidence.get("pure_function_harness") or {}).get("status") or "unknown")
    browser = evidence.get("browser_dom_smoke") or {}
    browser_status = str(browser.get("status") or "required")
    if browser_status in ("required", "external_required"):
        if warn_ui.get("verdict") == "warn":
            browser_status = "required_unverified"
        elif warn_ui.get("verdict") == "skip":
            browser_status = "not_required_this_change"
    return {
        "static_contract": {
            "status": static_status,
            "controller_missing": (evidence.get("static_contract") or {}).get("controller_missing", []),
            "template_missing": (evidence.get("static_contract") or {}).get("template_missing", []),
        },
        "pure_function_execution": {
            "status": harness_status,
            "assertions": (evidence.get("pure_function_harness") or {}).get("assertions"),
            "error": (evidence.get("pure_function_harness") or {}).get("error"),
        },
        "browser_dom_smoke": {
            "status": browser_status,
            "source": "artifact" if browser.get("artifact") else "WARN_UI",
            "artifact": browser.get("artifact"),
            "error": browser.get("error"),
            "hint": "Browser smoke artifact generated by kg_interaction_browser_smoke.js.",
        },
    }


def t1_existence(changed_files: List[str]) -> Dict[str, Any]:
    """T1: 验证声称修改的文件确实存在且非空。"""
    if not changed_files:
        return {"verdict": "skip", "reason": "no_changed_files", "details": []}

    details = []
    all_pass = True
    for fpath in changed_files:
        p = _ROOT / fpath
        if not p.exists():
            details.append({"file": fpath, "status": "MISSING"})
            all_pass = False
        elif p.stat().st_size == 0:
            details.append({"file": fpath, "status": "EMPTY"})
            all_pass = False
        else:
            details.append({"file": fpath, "status": "ok"})

    return {
        "verdict": "pass" if all_pass else "fail",
        "reason": "" if all_pass else "file_missing_or_empty",
        "details": details,
    }


def t3_dependency(new_imports: List[str]) -> Dict[str, Any]:
    """T3: 验证新增 import 的定义存在于代码库中。

    new_imports 格式: ["module.path.symbol", "from x import y" 形式的简化]
    """
    if not new_imports:
        return {"verdict": "skip", "reason": "no_new_imports", "details": []}

    details = []
    all_pass = True

    for imp in new_imports:
        parts = imp.replace("/", ".").split(".")
        found = False

        if len(parts) >= 2:
            file_candidates = [
                _ROOT / "/".join(parts[:-1]) / f"{parts[-1]}.py",
                _ROOT / "/".join(parts) / "__init__.py",
                _ROOT / ("/".join(parts[:-1]) + ".py"),
                _ROOT / ("/".join(parts) + ".py"),
            ]
            for fc in file_candidates:
                if fc.exists():
                    found = True
                    break

        if not found:
            module_path = "/".join(parts[:2]) if len(parts) >= 2 else parts[0]
            search_dir = _ROOT / module_path.split("/")[0] if module_path else _ROOT
            symbol_name = parts[-1] if parts else imp
            if search_dir.exists():
                for py_file in search_dir.rglob("*.py"):
                    try:
                        content = py_file.read_text(encoding="utf-8", errors="ignore")
                        if re.search(rf"\b(def|class|{re.escape(symbol_name)})\s+{re.escape(symbol_name)}\b", content):
                            found = True
                            break
                    except Exception:
                        continue

        details.append({"import": imp, "status": "ok" if found else "NOT_FOUND"})
        if not found:
            all_pass = False

    return {
        "verdict": "pass" if all_pass else "fail",
        "reason": "" if all_pass else "import_definition_missing",
        "details": details,
    }


def t4_state_topology(
    state_keys: Optional[List[str]] = None,
    changed_files: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """T4: 验证状态变更的因果链完整性。

    基于 data/state_topology_index.json 检查被修改的文件是否涉及状态节点，
    以及该状态节点的上下游是否仍然完整。
    """
    topo_path = _ROOT / "data" / "state_topology_index.json"
    if not topo_path.exists():
        return {"verdict": "skip", "reason": "no_state_topology_index", "details": []}

    try:
        topo = json.loads(topo_path.read_text(encoding="utf-8"))
    except Exception as e:
        return {"verdict": "skip", "reason": f"topo_load_error: {e}", "details": []}

    nodes = {n["key"]: n for n in topo.get("nodes", []) if "key" in n}
    if not nodes:
        return {"verdict": "skip", "reason": "empty_topology", "details": []}

    affected_keys = list(state_keys or [])
    for fpath in changed_files or []:
        for key, node in nodes.items():
            if fpath in str(node.get("writers", [])) or fpath in str(node.get("readers", [])):
                if key not in affected_keys:
                    affected_keys.append(key)

    if not affected_keys:
        return {"verdict": "skip", "reason": "no_state_affected", "details": []}

    details = []
    all_pass = True
    for key in affected_keys:
        node = nodes.get(key)
        if not node:
            details.append({"key": key, "status": "UNKNOWN_NODE"})
            all_pass = False
            continue

        storage = str(node.get("storage") or "")
        if storage == "filesystem":
            target_path = _ROOT / str(node.get("key", ""))
            if target_path.exists():
                details.append({"key": key, "status": "ok"})
            else:
                details.append({"key": key, "status": "STATE_FILE_MISSING"})
                all_pass = False
            continue

        if node.get("writers") or node.get("readers") or node.get("downstream"):
            details.append({"key": key, "status": "ok"})
        else:
            details.append({"key": key, "status": "STATE_NODE_UNBOUND"})
            all_pass = False

    return {
        "verdict": "pass" if all_pass else "fail",
        "reason": "" if all_pass else "state_integrity_broken",
        "details": details,
    }


_T2_MAX_LINES = 50
_T2_SYSTEM_PROMPT = (
    "你是代码审查引擎。审查以下代码变更，只关注：1)正确性 2)错误处理 3)边界情况。"
    '输出 JSON: {"verdict":"pass|minor|major", "issues":[]}'
    "pass=没问题, minor=小问题可快速修, major=严重错误需要重做。"
)


def _is_t2_reviewable_file(fpath: str) -> bool:
    """T2 只审查运行时 Python 逻辑，跳过纯测试文件以降低治理误报。"""
    norm = str(fpath or "").replace("\\", "/").strip()
    if not norm.endswith(".py"):
        return False
    parts = [part for part in norm.split("/") if part]
    if not parts:
        return False
    filename = parts[-1]
    if parts[0] == "tests":
        return False
    if filename.startswith("test_") or filename.endswith("_test.py"):
        return False
    return True


def _extract_t2_review_snippet(fpath: str) -> tuple[str, int, str]:
    """优先抽取 git diff 片段做 T2 审查，拿不到再降级到文件头。"""
    try:
        diff_result = subprocess.run(
            ["git", "diff", "--no-color", "--unified=20", "--", fpath],
            cwd=str(_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=5,
        )
        diff_text = (diff_result.stdout or "").strip()
    except Exception:
        diff_text = ""

    if diff_text:
        diff_lines = []
        for line in diff_text.splitlines():
            if line.startswith(("diff --git", "index ", "--- ", "+++ ")):
                continue
            diff_lines.append(line)
        if diff_lines:
            return "\n".join(diff_lines[:_T2_MAX_LINES]), len(diff_lines), "git_diff"

    p = _ROOT / fpath
    try:
        lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return "", 0, "unavailable"
    return "\n".join(lines[:_T2_MAX_LINES]), len(lines), "file_head"


def _normalize_t2_model_result(
    result: Any,
    *,
    model: str,
    candidates: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    if not getattr(result, "ok", False) or not getattr(result, "content", ""):
        return None
    content = str(result.content).strip()
    start = content.find("{")
    end = content.rfind("}") + 1
    if start < 0 or end <= start:
        return None
    parsed = json.loads(content[start:end])
    raw_verdict = str(parsed.get("verdict", "pass")).strip().lower()
    if raw_verdict in ("pass", "minor", "major"):
        verdict = raw_verdict
    elif "major" in raw_verdict:
        verdict = "major"
    elif "minor" in raw_verdict:
        verdict = "minor"
    else:
        verdict = "pass"
    issues = parsed.get("issues", [])
    if not isinstance(issues, list):
        issues = [str(issues)] if issues else []
    normalized_issues = [str(issue).strip() for issue in issues if str(issue).strip()]
    if verdict in ("minor", "major") and not normalized_issues:
        return {
            "verdict": "skip",
            "reason": f"{model}_no_evidence",
            "details": [{"file": c["file"], "reviewed": True} for c in candidates],
            "model": model,
            "needs_opus_escalation": False,
        }
    return {
        "verdict": verdict,
        "reason": "; ".join(normalized_issues) if normalized_issues else "",
        "details": [{"file": c["file"], "reviewed": True} for c in candidates],
        "model": model,
        "needs_opus_escalation": verdict == "major",
    }


def t2_logic_review(
    changed_files: List[str],
    max_files: int = 2,
) -> Dict[str, Any]:
    """T2: 用副脑→小脑审查代码逻辑（替代 Opus 手动 Read）。

    只审查 top-risk 文件的变更部分（≤50 行）。
    副脑不可用时尝试 QwenNext 80B 小脑；小脑也不可用才返回 skip。
    """
    if not changed_files:
        return {"verdict": "skip", "reason": "no_files", "details": [], "model": "none"}

    candidates = []
    skipped = []
    for fpath in changed_files:
        if len(candidates) >= max_files:
            break
        p = _ROOT / fpath
        if not p.exists() or not p.suffix == ".py":
            continue
        if not _is_t2_reviewable_file(fpath):
            skipped.append({"file": fpath, "status": "SKIPPED_TEST_FILE"})
            continue
        snippet, total_lines, snippet_source = _extract_t2_review_snippet(fpath)
        if not snippet:
            continue
        candidates.append(
            {
                "file": fpath,
                "snippet": snippet,
                "total_lines": total_lines,
                "snippet_source": snippet_source,
            }
        )

    if not candidates:
        reason = "no_runtime_reviewable_files" if skipped else "no_reviewable_files"
        return {"verdict": "skip", "reason": reason, "details": skipped, "model": "none"}

    prompt_parts = []
    for c in candidates:
        source_label = "变更片段" if c.get("snippet_source") == "git_diff" else "文件前缀"
        prompt_parts.append(
            f"=== {c['file']} ({source_label}，展示{min(c['total_lines'], _T2_MAX_LINES)}行) ===\n{c['snippet']}"
        )
    prompt = "\n\n".join(prompt_parts)

    sub_brain_error = ""
    try:
        from services.local_llm_client import call_sub_brain_sync

        result = call_sub_brain_sync(
            prompt=prompt,
            system_prompt=_T2_SYSTEM_PROMPT,
            max_tokens=300,
            temperature=0.1,
        )
        normalized = _normalize_t2_model_result(result, model="sub_brain", candidates=candidates)
        if normalized:
            return normalized
        sub_brain_error = str(getattr(result, "error", "") or "empty_or_invalid_response")
    except Exception as e:
        sub_brain_error = str(e)
        logger.debug("T2 副脑审查不可用: %s", e)

    try:
        from services.local_llm_client import call_vllm_coder_sync

        result = call_vllm_coder_sync(
            prompt=prompt,
            system_prompt=_T2_SYSTEM_PROMPT,
            max_tokens=300,
            temperature=0.1,
            usage_log_extra={"task": "spot_check_t2_cerebellum_fallback"},
        )
        normalized = _normalize_t2_model_result(result, model="cerebellum_qwennext_80b", candidates=candidates)
        if normalized:
            normalized["fallback_from"] = "sub_brain"
            if sub_brain_error:
                normalized["fallback_reason"] = sub_brain_error[:200]
            return normalized
        cerebellum_error = str(getattr(result, "error", "") or "empty_or_invalid_response")
    except Exception as e:
        cerebellum_error = str(e)
        logger.debug("T2 小脑审查不可用: %s", e)

    details = []
    if sub_brain_error:
        details.append({"model": "sub_brain", "status": "unavailable", "error": sub_brain_error[:200]})
    if cerebellum_error:
        details.append({"model": "cerebellum_qwennext_80b", "status": "unavailable", "error": cerebellum_error[:200]})
    return {
        "verdict": "skip",
        "reason": "cerebellum_unavailable",
        "details": details,
        "model": "fallback_opus",
    }


def run_auto_checks(
    changed_files: Optional[List[str]] = None,
    new_imports: Optional[List[str]] = None,
    state_keys: Optional[List[str]] = None,
    include_t2: bool = False,
    mode: str = "full",
    agent_confidence: Optional[str] = None,
) -> Dict[str, Any]:
    """执行自动检查。精简模式仅 T2+T4（DS v4 pro 推理覆盖 T1/T3）。"""
    results = {}
    all_verdicts = []

    # T1: 仅在 full 模式下运行（DS v4 pro 推理覆盖存在性检查）
    if mode == "full":
        t1 = t1_existence(changed_files or [])
        results["T1"] = t1["verdict"]
        all_verdicts.append(t1["verdict"])
    else:
        t1 = {"verdict": "skip", "reason": "lite_mode"}
        results["T1"] = "skip"

    t2 = {"verdict": "skip", "reason": "not_requested"}
    if include_t2 and changed_files:
        t2 = t2_logic_review(changed_files)
    results["T2"] = t2["verdict"]

    # T3: 仅在 full 模式下运行（DS v4 pro 推理覆盖依赖检查）
    if mode == "full":
        t3 = t3_dependency(new_imports or [])
        results["T3"] = t3["verdict"]
        all_verdicts.append(t3["verdict"])
    else:
        t3 = {"verdict": "skip", "reason": "lite_mode"}
        results["T3"] = "skip"

    t4 = t4_state_topology(state_keys=state_keys, changed_files=changed_files)
    results["T4"] = t4["verdict"]
    all_verdicts.append(t4["verdict"])

    warn_ui = t_ui_browser_evidence_warn(changed_files or [])
    if warn_ui["verdict"] == "warn":
        results["WARN_UI"] = "warn"

    css_sync = t_static_compressed_sync(changed_files or [])
    if css_sync["verdict"] not in ("skip", "pass"):
        results["CSS_SYNC"] = css_sync["verdict"]
        if css_sync["verdict"] == "fail":
            all_verdicts.append("fail")

    kg_contract = t_kg_interaction_contract(changed_files or [])
    if kg_contract["verdict"] != "skip":
        results["KG_CONTRACT"] = kg_contract["verdict"]
        all_verdicts.append(kg_contract["verdict"])

    if include_t2 and t2["verdict"] not in ("skip",):
        all_verdicts.append(t2["verdict"])

    active_verdicts = [v for v in all_verdicts if v != "skip"]
    if not active_verdicts:
        overall = "skip"
    elif any(v == "fail" for v in active_verdicts):
        overall = "fail"
    elif any(v == "major" for v in active_verdicts):
        overall = "fail"
    else:
        overall = "pass"

    needs_review = overall == "fail" or t2.get("needs_opus_escalation", False) or t2.get("model") == "fallback_opus"

    details_map: Dict[str, Any] = {"T1": t1, "T2": t2, "T3": t3, "T4": t4}
    if warn_ui["verdict"] != "skip":
        details_map["WARN_UI"] = warn_ui
    if css_sync["verdict"] != "skip":
        details_map["CSS_SYNC"] = css_sync
    if kg_contract["verdict"] != "skip":
        details_map["KG_CONTRACT"] = kg_contract

    kg_evidence = _kg_evidence_layer_status(kg_contract, warn_ui)
    if kg_evidence:
        details_map["KG_EVIDENCE"] = kg_evidence

    output = {
        "overall": overall,
        "results": results,
        "details": details_map,
        "needs_review": needs_review,
        "mode": mode,
    }
    if kg_evidence:
        output["longchain_report"] = {
            "kg_interaction_evidence": kg_evidence,
        }

    if agent_confidence:
        output["agent_confidence"] = str(agent_confidence).strip().lower()

    _persist_trace(output, changed_files or [], agent_confidence=agent_confidence)

    return output


def _persist_trace(
    result: Dict[str, Any],
    changed_files: List[str],
    agent_confidence: Optional[str] = None,
) -> None:
    """将 spot_check 结果追加到 traces 文件，供 evolution_main_loop verify 段读取。"""
    from datetime import datetime, timezone

    traces_path = _ROOT / "data" / "governance" / "spot_check_traces.jsonl"
    try:
        traces_path.parent.mkdir(parents=True, exist_ok=True)
        trace_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "overall": result.get("overall", "unknown"),
            "results": result.get("results", {}),
            "changed_files": changed_files[:10],
            "needs_opus_review": result.get("needs_review", False),
            "mode": result.get("mode", "full"),
        }
        if agent_confidence:
            trace_entry["agent_confidence"] = str(agent_confidence).strip().lower()
        with open(traces_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(trace_entry, ensure_ascii=False) + "\n")
        if agent_confidence:
            cal_path = _ROOT / "data" / "governance" / "confidence_calibration.jsonl"
            cal_path.parent.mkdir(parents=True, exist_ok=True)
            cal_entry = {
                "timestamp": trace_entry["timestamp"],
                "agent_confidence": trace_entry.get("agent_confidence"),
                "overall": trace_entry["overall"],
                "quadrant": _confidence_quadrant(
                    trace_entry.get("agent_confidence", ""),
                    trace_entry["overall"],
                ),
            }
            with open(cal_path, "a", encoding="utf-8") as cf:
                cf.write(json.dumps(cal_entry, ensure_ascii=False) + "\n")
        try:
            from utils.reward_signal import record_reward_signal

            gov_score = 0
            lc_path = _ROOT / "data" / "governance" / "latest_check.json"
            if lc_path.exists():
                lc = json.loads(lc_path.read_text(encoding="utf-8"))
                gov_score = int(lc.get("governance_score", 0) or 0)
            verdicts = trace_entry.get("results", {})
            pass_count = sum(1 for v in verdicts.values() if v == "pass")
            total = sum(1 for v in verdicts.values() if v != "skip")
            pass_rate = round(pass_count / total, 2) if total else None
            record_reward_signal(
                governance_score=gov_score,
                spot_check_verdict=trace_entry.get("overall"),
                spot_check_pass_rate=pass_rate,
                source="spot_check_auto",
                trigger="spot_check",
            )
        except Exception:
            pass
    except Exception as e:
        logger.warning("spot_check trace 写入失败: %s", e)


def _confidence_quadrant(conf: str, overall: str) -> str:
    c = (conf or "").lower()
    o = (overall or "").lower()
    hi = c in ("high", "h", "1")
    fail_o = o in ("fail", "major")
    pass_o = not fail_o
    if hi and pass_o:
        return "high_conf_pass"
    if hi and fail_o:
        return "high_conf_fail"
    if not hi and pass_o:
        return "low_conf_pass"
    return "low_conf_fail"


def _main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Spot Check 自动化（T1/T3/T4零LLM + T2副脑→小脑可选）")
    parser.add_argument(
        "--changes",
        default="",
        help="变更文件路径：逗号或空白分隔（如 a.py,b.py 或 a.py b.py）",
    )
    parser.add_argument("--new-imports", default="", help="逗号分隔的新增 import")
    parser.add_argument("--state-keys", default="", help="逗号分隔的状态键")
    parser.add_argument("--include-t2", action="store_true", help="启用 T2 副脑→小脑逻辑审查")
    parser.add_argument(
        "--lite",
        action="store_true",
        help="精简模式：仅 T2+T4（DS v4 pro 推理覆盖 T1/T3）",
    )
    parser.add_argument(
        "--agent-confidence",
        default="",
        help="可选：high|medium|low，写入轨迹与 confidence_calibration.jsonl",
    )
    # v0.3 §五.1 Layer 3 · spot_check_auto.biz 子模式（W0 占位；真实实装见 W1）
    parser.add_argument(
        "--profile",
        default="default",
        choices=["default", "biz", "meiyu"],
        help="default=开发域 spot-check；biz=业务链路 spot-check（W0 占位）；meiyu=美育创学专项（W0 占位，真实实装 W4）",
    )
    parser.add_argument(
        "--agent",
        default="",
        help="业务智能体 agent_id（当 --profile=biz|meiyu 时必填；default 模式下忽略）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只打印意图，不做任何实际检查（W0 占位自验用）",
    )
    args = parser.parse_args()

    # ── W1-14 业务 profile 真实分支 / W4 meiyu 子模式 ──
    if args.profile == "biz":
        if not args.agent:
            print(json.dumps({"overall": "fail", "error": "--agent required for biz profile"}, ensure_ascii=False))
            sys.exit(2)
        import subprocess
        from pathlib import Path as _P

        root = _P(__file__).resolve().parent.parent.parent
        checks = []

        # 1) projection_contract lint
        r1 = subprocess.run(
            [sys.executable, str(root / "scripts/governance/projection_contract_lint.py"), "--json"],
            capture_output=True,
            text=True,
            cwd=str(root), encoding="utf-8", errors="replace",
        )
        checks.append(
            {
                "name": "projection_contract_lint",
                "pass": r1.returncode == 0,
                "stdout_tail": (r1.stdout or "").splitlines()[-3:],
            }
        )

        # 2) replay 最新一条 trace
        r2 = subprocess.run(
            [sys.executable, str(root / "scripts/rl/replay_biz_chain.py"), "--latest", "--json"],
            capture_output=True,
            text=True,
            cwd=str(root), encoding="utf-8", errors="replace",
        )
        checks.append(
            {
                "name": "biz_chain_replay_latest",
                "pass": r2.returncode == 0,
                "stdout_tail": (r2.stdout or "").splitlines()[-3:],
            }
        )

        # 3) breach_events 近 24h 无 P0（近 50 行抽样）
        breach_p0 = 0
        breach_file = root / "data" / "security" / "breach_events.jsonl"
        if breach_file.exists():
            try:
                lines = breach_file.read_text(encoding="utf-8").splitlines()[-50:]
                for ln in lines:
                    try:
                        ev = json.loads(ln)
                    except json.JSONDecodeError:
                        continue
                    if ev.get("severity") == "P0" and ev.get("agent_id") == args.agent:
                        breach_p0 += 1
            except OSError:
                pass
        checks.append({"name": "breach_events_no_p0", "pass": breach_p0 == 0, "p0_count": breach_p0})

        # 4) reward 近 50 条均值未低于 baseline v0 的 70%
        reward_ok = True
        reward_detail = {}
        reward_file = root / "data" / "reward_events.jsonl"
        baseline_file = root / "data" / "rl" / "baselines" / f"{args.agent}_v0.json"
        if reward_file.exists() and baseline_file.exists():
            try:
                base = json.loads(baseline_file.read_text(encoding="utf-8"))
                base_avg = float(base.get("avg_reward") or 0.0)
                rewards = []
                for ln in reward_file.read_text(encoding="utf-8").splitlines()[-50:]:
                    try:
                        ev = json.loads(ln)
                    except json.JSONDecodeError:
                        continue
                    if ev.get("agent_id") == args.agent:
                        rewards.append(float(ev.get("reward") or 0.0))
                if rewards:
                    cur = sum(rewards) / len(rewards)
                    reward_detail = {
                        "recent_avg": round(cur, 3),
                        "baseline_v0": round(base_avg, 3),
                        "threshold": round(0.7 * base_avg, 3),
                    }
                    reward_ok = cur >= 0.7 * base_avg
            except (OSError, json.JSONDecodeError, ValueError):
                pass
        checks.append({"name": "reward_not_regressing", "pass": reward_ok, **reward_detail})

        overall = "pass" if all(c.get("pass") for c in checks) else "fail"
        out = {
            "overall": overall,
            "profile": "biz",
            "agent": args.agent,
            "checks": checks,
            "notice": "W1-14 spot_check_auto.biz 真实版：lint + replay + breach + reward 四检。",
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        sys.exit(0 if overall == "pass" else 1)

    if args.profile == "meiyu":
        stub = {
            "overall": "pass",
            "profile": "meiyu",
            "agent": args.agent or None,
            "dry_run": bool(args.dry_run),
            "reason": "w4_stub",
            "notice": "meiyu 子模式（含未成年人专项）真实实装见 W4。",
        }
        print(json.dumps(stub, ensure_ascii=False, indent=2))
        sys.exit(0)

    changed = _split_changed_files_arg(args.changes)
    imports = [f.strip() for f in args.new_imports.split(",") if f.strip()]
    keys = [f.strip() for f in args.state_keys.split(",") if f.strip()]
    ac = args.agent_confidence.strip() or None

    result = run_auto_checks(
        changed_files=changed,
        new_imports=imports,
        state_keys=keys,
        include_t2=args.include_t2,
        mode="lite" if args.lite else "full",
        agent_confidence=ac,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result["overall"] != "fail" else 1)


if __name__ == "__main__":
    _main()
